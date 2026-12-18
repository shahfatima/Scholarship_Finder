"""Automated unit and integration tests for Scholarship Finder AI."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path
from unittest.mock import patch

from config import (
    BASE_DIR,
    DEFAULT_GROQ_MODELS,
    DEFAULT_OPENROUTER_MODELS,
    get_groq_api_key,
    get_groq_models,
    get_openrouter_api_key,
    get_openrouter_model,
    get_openrouter_models,
    get_serper_api_key,
)
from llm_client import AllLLMProvidersFailedError, DAILY_LIMIT_USER_MSG, LLMProviderError, generate_completion
from pakistan_scholarships import PAKISTAN_PORTAL_URLS, get_pakistan_scholarships
from scholarship_schema import (
    MISSING_INFO_TEXT,
    UNCONFIRMED_DEADLINE_TEXT,
    VERIFICATION_NOTE,
    clean_scholarship_name,
    filter_active_scholarships,
    infer_deadline_iso,
    normalize_scholarship,
    sort_scholarships_by_deadline,
)
from search_agent import (
    NO_VERIFIED_OFFICIAL_RESULTS_MSG,
    ScholarshipSearchQuery,
    SerperQuotaExceededError,
    _extract_json_payload,
    _gather_web_results,
    _is_official_domain,
    _is_pakistan_excluded,
    _load_cached_results,
    _make_cache_key,
    _save_cached_results,
    broaden_field_of_study,
    build_search_queries,
    country_to_gl,
    fetch_page_content,
    fetch_pages_batch,
    fetch_web_results,
    find_scholarships,
    get_official_country_program,
    is_official_scholarship_url,
)


class TestConfigAndEnv(unittest.TestCase):
    def test_env_keys_and_gitignore(self) -> None:
        self.assertTrue(get_groq_api_key(required=True))
        self.assertTrue(get_openrouter_api_key(required=False))
        self.assertTrue(get_serper_api_key(required=False))
        gitignore = (BASE_DIR / ".gitignore").read_text(encoding="utf-8")
        self.assertIn(".env", gitignore.splitlines())
        self.assertIn(".cache/", gitignore.splitlines())


class TestLLMFallback(unittest.TestCase):
    def test_groq_fallback_chain_moves_to_next_model_on_429(self) -> None:
        self.assertEqual(
            DEFAULT_GROQ_MODELS,
            ("openai/gpt-oss-20b", "openai/gpt-oss-120b", "llama-3.1-8b-instant"),
        )
        self.assertEqual(get_groq_models()[:3], list(DEFAULT_GROQ_MODELS))

        attempted: list[tuple[str, str]] = []

        def fake_call(provider, messages, *, temperature, max_tokens, timeout):
            attempted.append((provider.name, provider.model))
            if provider.model in {"openai/gpt-oss-20b", "openai/gpt-oss-120b"}:
                raise LLMProviderError(f"{provider.model} HTTP 429", status_code=429, retry_after="45s")
            return '{"scholarships": []}'

        with patch("llm_client._call_chat_completion", side_effect=fake_call):
            result = generate_completion([{"role": "user", "content": "hi"}])

        self.assertEqual(
            attempted,
            [
                ("groq", "openai/gpt-oss-20b"),
                ("groq", "openai/gpt-oss-120b"),
                ("groq", "llama-3.1-8b-instant"),
            ],
        )
        self.assertEqual(result.provider, "groq")
        self.assertEqual(result.model, "llama-3.1-8b-instant")
        self.assertTrue(result.fallback_used)

    def test_groq_error_falls_back_to_openrouter_specific_free_model_with_empty_retry(self) -> None:
        self.assertNotEqual(get_openrouter_model(), "openrouter/free")
        self.assertTrue(all(m.endswith(":free") for m in DEFAULT_OPENROUTER_MODELS))
        self.assertTrue(all(m.endswith(":free") for m in get_openrouter_models()))

        calls: list[tuple[str, str]] = []
        or_empty_once = {"done": False}

        def fake_call(provider, messages, *, temperature, max_tokens, timeout):
            calls.append((provider.name, provider.model))
            if provider.name == "groq":
                raise LLMProviderError("groq HTTP 429: rate limit exceeded", status_code=429)
            if not or_empty_once["done"]:
                or_empty_once["done"] = True
                raise LLMProviderError("openrouter returned empty content.", is_empty=True)
            return '{"scholarships": []}'

        with patch("llm_client._call_chat_completion", side_effect=fake_call):
            result = generate_completion([{"role": "user", "content": "hi"}])

        first_or = get_openrouter_models()[0]
        self.assertEqual(calls[:3], [("groq", m) for m in get_groq_models()[:3]])
        self.assertEqual(calls[-2:], [("openrouter", first_or), ("openrouter", first_or)])
        self.assertEqual(result.provider, "openrouter")
        self.assertEqual(result.model, first_or)
        self.assertTrue(result.fallback_used)

    def test_all_providers_fail_raises_clean_daily_limit_message_and_retry_after(self) -> None:
        def all_fail(provider, messages, *, temperature, max_tokens, timeout):
            if provider.name == "groq":
                raise LLMProviderError("HTTP 429: daily limit", status_code=429, retry_after="12m")
            raise LLMProviderError("HTTP 429: rate limited", status_code=429, retry_after="2m 30s")

        with (
            patch("llm_client._call_chat_completion", side_effect=all_fail),
            self.assertRaises(AllLLMProvidersFailedError) as ctx,
        ):
            generate_completion([{"role": "user", "content": "hi"}])

        self.assertIn(DAILY_LIMIT_USER_MSG, ctx.exception.user_message)
        self.assertEqual(ctx.exception.retry_after, "2m 30s")
        self.assertIn("Retry after: 2m 30s", str(ctx.exception))


class TestDeadlineAndOutdatedRules(unittest.TestCase):
    def test_badges_expired_removal_and_outdated_warning(self) -> None:
        ref = date(2026, 11, 25)
        self.assertEqual(infer_deadline_iso("December 31, 2026", today=ref), "2026-12-31")
        self.assertIsNone(infer_deadline_iso("Annual: 31st December", today=ref))

        urgent = normalize_scholarship(
            {"name": "Urgent", "deadline": "2026-11-30", "deadline_iso": "2026-11-30", "last_verified": "2026-11-25"},
            today=ref,
        )
        closing_soon = normalize_scholarship(
            {"name": "Soon", "deadline": "2026-12-15", "deadline_iso": "2026-12-15", "last_verified": "2026-11-25"},
            today=ref,
        )
        later = normalize_scholarship(
            {"name": "Later", "deadline": "2027-03-01", "deadline_iso": "2027-03-01", "last_verified": "2026-10-01"},
            today=ref,
        )
        unconfirmed = normalize_scholarship(
            {"name": "Unconfirmed", "deadline": UNCONFIRMED_DEADLINE_TEXT, "last_verified": "2026-11-25"},
            today=ref,
        )
        expired = normalize_scholarship(
            {"name": "Expired", "deadline": "2026-10-01", "deadline_iso": "2026-10-01"},
            today=ref,
        )

        # <= 7 days -> urgent red badge, not closing_soon
        self.assertEqual(urgent["days_remaining"], 5)
        self.assertTrue(urgent["is_urgent"])
        self.assertFalse(urgent["is_closing_soon"])
        self.assertEqual(urgent["urgency_status"], "urgent")

        # 8..30 days -> Closing Soon
        self.assertEqual(closing_soon["days_remaining"], 20)
        self.assertFalse(closing_soon["is_urgent"])
        self.assertTrue(closing_soon["is_closing_soon"])
        self.assertEqual(closing_soon["urgency_status"], "closing_soon")

        # > 30 days & outdated verification (> 30 days old)
        self.assertFalse(later["is_urgent"])
        self.assertFalse(later["is_closing_soon"])
        self.assertTrue(later["is_outdated"])

        # Unconfirmed deadline -> NO countdown and NO badge
        self.assertIsNone(unconfirmed["deadline_iso"])
        self.assertIsNone(unconfirmed["days_remaining"])
        self.assertFalse(unconfirmed["is_urgent"])
        self.assertFalse(unconfirmed["is_closing_soon"])
        self.assertIsNone(unconfirmed["urgency_status"])

        # Expired removed from active results
        active = filter_active_scholarships([expired, unconfirmed, later, closing_soon, urgent])
        sorted_cards = sort_scholarships_by_deadline(active)
        self.assertEqual(
            [c["name"] for c in sorted_cards],
            ["Urgent", "Soon", "Later", "Unconfirmed"],
        )

    def test_approx_tilde_deadline_sanitized(self) -> None:
        ref = date(2026, 11, 25)
        # Approx tilde sanitized and missing fields never filled with generic templates
        approx = normalize_scholarship(
            {"name": "Approx", "deadline": "Annual Cycle (~2027-05-14)", "deadline_iso": "2027-05-14"},
            today=ref,
        )
        self.assertEqual(approx["deadline"], UNCONFIRMED_DEADLINE_TEXT)
        self.assertIsNone(approx["deadline_iso"])
        self.assertIsNone(approx["days_remaining"])
        self.assertIsNone(approx["last_verified"])
        self.assertEqual(approx["eligibility"], MISSING_INFO_TEXT)
        self.assertEqual(approx["required_documents"], [MISSING_INFO_TEXT])

    def test_clean_scholarship_name_strips_suffixes_and_generic_titles(self) -> None:
        self.assertEqual(
            clean_scholarship_name("Scholarships Home", "https://www.hec.gov.pk/english/scholarshipsgrants/Pages/default.aspx"),
            "HEC Scholarships",
        )
        self.assertEqual(
            clean_scholarship_name("Pakistan (Chevening Scholarship) | Chevening", "https://www.chevening.org/scholarship/pakistan/"),
            "Chevening Scholarship",
        )
        self.assertEqual(
            clean_scholarship_name("DAAD Scholarships - An Overview - DAAD", "https://www.daad.de/en/studying-in-germany/scholarships/daad-scholarships/"),
            "DAAD Scholarships",
        )
        self.assertEqual(
            clean_scholarship_name("USEFP - Fulbright Degree", "https://www.usefp.org/scholarships/fulbright-degree.cfm"),
            "Fulbright Scholarship (USEFP)",
        )
        self.assertEqual(
            clean_scholarship_name("Commonwealth Master’s Scholarships", "https://cscuk.fcdo.gov.uk/scholarships/commonwealth-masters-scholarships/"),
            "Commonwealth Scholarships",
        )
        self.assertEqual(
            clean_scholarship_name("Erasmus Mundus Joint Masters (students) - Erasmus+", "https://erasmus-plus.ec.europa.eu/opportunities/opportunities-for-individuals/students/erasmus-mundus-joint-masters"),
            "Erasmus Mundus Joint Masters",
        )


class TestPakistanPrograms(unittest.TestCase):
    def test_pakistan_scholarships_extracted_from_fetched_pages_only(self) -> None:
        ref = date(2026, 12, 17)
        fake_pages = [
            {
                "url": url,
                "title": f"Official Page {idx}",
                "h1": f"Official Programme {idx}",
                "text": "Open to Pakistani citizens.",
                "last_verified": ref.isoformat(),
            }
            for idx, url in enumerate(PAKISTAN_PORTAL_URLS, start=1)
        ]
        llm_cards = [
            {
                "name": name,
                "provider": provider,
                "country": country,
                "degree_levels": "MS / PhD",
                "funding_type": "Fully Funded",
                "eligibility": "Pakistani citizens.",
                "required_documents": ["See the official page for details"],
                "deadline": UNCONFIRMED_DEADLINE_TEXT,
                "deadline_iso": None,
                "last_verified": ref.isoformat(),
                "official_url": url,
            }
            for name, provider, country, url in zip(
                (
                    "HEC Scholarships",
                    "Fulbright Scholarship",
                    "Chevening Scholarships",
                    "DAAD Scholarships",
                    "Commonwealth Scholarships",
                    "Erasmus Mundus Joint Masters",
                ),
                ("HEC", "USEFP", "FCDO", "DAAD", "CSC", "Erasmus+"),
                ("Pakistan", "United States", "United Kingdom", "Germany", "United Kingdom", "Europe"),
                PAKISTAN_PORTAL_URLS,
            )
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            cache_file = Path(tmpdir) / "pk_cache.json"
            with (
                patch("pakistan_scholarships.fetch_pages_batch", return_value=fake_pages),
                patch("pakistan_scholarships._extract_cards_from_pages") as mock_extract,
            ):
                mock_extract.side_effect = [
                    [normalize_scholarship(c, today=ref) for c in llm_cards[:3]],
                    [normalize_scholarship(c, today=ref) for c in llm_cards[3:]],
                ]
                programs = get_pakistan_scholarships(today=ref, cache_path=cache_file)

        self.assertEqual(len(programs), 6)
        joined_names = " | ".join(p["name"] for p in programs)
        for keyword in ("HEC", "Fulbright", "Chevening", "DAAD", "Commonwealth", "Erasmus Mundus"):
            self.assertIn(keyword, joined_names)

        for domain in (
            "hec.gov.pk",
            "usefp.org",
            "chevening.org",
            "daad.de",
            "cscuk.fcdo.gov.uk",
            "erasmus-plus.ec.europa.eu",
        ):
            self.assertTrue(any(domain in p["official_url"] for p in programs))

        for p in programs:
            self.assertTrue(p["official_url"].startswith("https://"))
            self.assertNotIn("~", p["deadline"])
            self.assertEqual(p["last_verified"], ref.isoformat())
            self.assertEqual(p["verification_note"], VERIFICATION_NOTE)

    def test_pakistan_scholarships_returns_all_six_when_official_pages_fail(self) -> None:
        ref = date(2026, 12, 18)
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_file = Path(tmpdir) / "pk_cache.json"
            with patch("pakistan_scholarships.fetch_pages_batch", return_value=[]):
                programs = get_pakistan_scholarships(today=ref, cache_path=cache_file, use_cache=False)

        self.assertEqual(len(programs), 6)
        names = {p["name"] for p in programs}
        self.assertEqual(
            names,
            {
                "HEC Scholarships",
                "Fulbright Scholarship (USEFP)",
                "Chevening Scholarship",
                "DAAD Scholarships",
                "Commonwealth Scholarships",
                "Erasmus Mundus Joint Masters",
            },
        )
        for p in programs:
            self.assertTrue(p["official_url"].startswith("https://"))
            self.assertEqual(p["deadline"], UNCONFIRMED_DEADLINE_TEXT)
            self.assertEqual(p["eligibility"], MISSING_INFO_TEXT)
            self.assertEqual(p["required_documents"], [MISSING_INFO_TEXT])
            self.assertIsNone(p["last_verified"])

    def test_pakistan_scholarships_24h_cached_even_with_partial_fetch_and_no_llm_on_reload(self) -> None:
        ref = date(2026, 12, 18)
        partial_pages = [
            {
                "url": url,
                "title": f"Portal {idx}",
                "h1": f"Portal {idx}",
                "text": "Open to Pakistani applicants.",
                "last_verified": ref.isoformat(),
            }
            for idx, url in enumerate(PAKISTAN_PORTAL_URLS[1:], start=2)
        ]
        extracted = [
            normalize_scholarship(
                {
                    "name": name,
                    "provider": "Official",
                    "country": "UK",
                    "funding_type": "Fully Funded",
                    "eligibility": "Pakistani applicants.",
                    "required_documents": [MISSING_INFO_TEXT],
                    "deadline": UNCONFIRMED_DEADLINE_TEXT,
                    "deadline_iso": None,
                    "last_verified": ref.isoformat(),
                    "official_url": url,
                },
                today=ref,
            )
            for name, url in zip(
                (
                    "Fulbright Scholarship (USEFP)",
                    "Chevening Scholarship",
                    "DAAD Scholarships",
                    "Commonwealth Scholarships",
                    "Erasmus Mundus Joint Masters",
                ),
                PAKISTAN_PORTAL_URLS[1:],
            )
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_file = Path(tmpdir) / "pk_cache.json"
            with (
                patch("pakistan_scholarships.fetch_pages_batch", return_value=partial_pages),
                patch("pakistan_scholarships._extract_cards_from_pages", side_effect=[extracted[:3], extracted[3:]]),
            ):
                programs = get_pakistan_scholarships(today=ref, cache_path=cache_file, use_cache=True)

            self.assertEqual(len(programs), 6)

            # Second call with use_cache=True must NOT call fetch or LLM at all even though HEC fell back.
            with (
                patch("pakistan_scholarships.fetch_pages_batch", side_effect=AssertionError("fetch should not run")),
                patch("pakistan_scholarships._extract_cards_from_pages", side_effect=AssertionError("LLM should not run")),
            ):
                cached_programs = get_pakistan_scholarships(today=ref, cache_path=cache_file, use_cache=True)
            self.assertEqual(len(cached_programs), 6)

    def test_pakistan_scholarships_falls_back_for_single_failed_portal_like_hec(self) -> None:
        ref = date(2026, 12, 18)
        # Simulate HEC failing to fetch while the other 5 portals succeed.
        partial_pages = [
            {
                "url": url,
                "title": f"Portal {idx}",
                "h1": f"Portal {idx}",
                "text": "Open to Pakistani applicants.",
                "last_verified": ref.isoformat(),
            }
            for idx, url in enumerate(PAKISTAN_PORTAL_URLS[1:], start=2)
        ]
        extracted = [
            normalize_scholarship(
                {
                    "name": name,
                    "provider": "Official",
                    "country": "UK",
                    "funding_type": "Fully Funded",
                    "eligibility": "Pakistani applicants.",
                    "required_documents": [MISSING_INFO_TEXT],
                    "deadline": UNCONFIRMED_DEADLINE_TEXT,
                    "deadline_iso": None,
                    "last_verified": ref.isoformat(),
                    "official_url": url,
                },
                today=ref,
            )
            for name, url in zip(
                (
                    "Fulbright Scholarship (USEFP)",
                    "Chevening Scholarship",
                    "DAAD Scholarships",
                    "Commonwealth Scholarships",
                    "Erasmus Mundus Joint Masters",
                ),
                PAKISTAN_PORTAL_URLS[1:],
            )
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_file = Path(tmpdir) / "pk_cache.json"
            with (
                patch("pakistan_scholarships.fetch_pages_batch", return_value=partial_pages),
                patch("pakistan_scholarships._extract_cards_from_pages", side_effect=[extracted[:3], extracted[3:]]),
            ):
                programs = get_pakistan_scholarships(today=ref, cache_path=cache_file, use_cache=False)

        self.assertEqual(len(programs), 6)
        hec = next(p for p in programs if p["name"] == "HEC Scholarships")
        self.assertEqual(hec["official_url"], PAKISTAN_PORTAL_URLS[0])
        self.assertEqual(hec["deadline"], UNCONFIRMED_DEADLINE_TEXT)
        self.assertEqual(hec["eligibility"], MISSING_INFO_TEXT)
        self.assertIsNone(hec["last_verified"])
        for other in programs:
            if other["name"] != "HEC Scholarships":
                self.assertEqual(other["last_verified"], ref.isoformat())


class TestBroadeningAndOfficialLinks(unittest.TestCase):
    def test_broaden_field_and_official_country_portal(self) -> None:
        self.assertEqual(broaden_field_of_study("Computer"), "Computer Science OR Engineering")
        turkey = get_official_country_program("Turkey")
        self.assertIsNotNone(turkey)
        self.assertIn("turkiyeburslari.gov.tr", turkey["url"])

        self.assertTrue(_is_official_domain("https://www.turkiyeburslari.gov.tr/"))
        self.assertTrue(_is_official_domain("https://www.studyinjapan.go.jp/en/"))
        self.assertFalse(_is_official_domain("https://random-scholarship-blog.com/turkey"))

    def test_three_tier_broadening_succeeds_on_third_attempt(self) -> None:
        seen_queries: list[tuple[str, str, bool]] = []

        def fake_single(params, *, allow_any_field=False, force_fallback=False, progress_callback=None):
            seen_queries.append((params.field_of_study, params.university, allow_any_field))
            if len(seen_queries) < 4:
                return {
                    "scholarships": [],
                    "provider": "groq",
                    "model": "openai/gpt-oss-20b",
                    "fallback_used": False,
                    "fallback_reason": None,
                    "search_sources_count": 3,
                }
            card = normalize_scholarship(
                {
                    "name": "Türkiye Bursları",
                    "deadline": "2027-02-20",
                    "deadline_iso": "2027-02-20",
                    "official_url": "https://www.turkiyeburslari.gov.tr/",
                },
                today=date(2026, 11, 25),
            )
            return {
                "scholarships": [card],
                "provider": "groq",
                "model": "openai/gpt-oss-20b",
                "fallback_used": False,
                "fallback_reason": None,
                "search_sources_count": 5,
            }

        with patch("search_agent._run_single_search", side_effect=fake_single):
            res = find_scholarships(
                ScholarshipSearchQuery(
                    degree_level="MS",
                    field_of_study="Computer",
                    target_country="Turkey",
                    university="METU",
                )
            )

        self.assertEqual(len(seen_queries), 4)
        self.assertEqual(seen_queries[0], ("Computer Science", "METU", False))
        self.assertEqual(seen_queries[1], ("Computer Science OR Engineering", "METU", False))
        self.assertEqual(seen_queries[2], ("Computer Science OR Engineering", "", False))
        self.assertEqual(seen_queries[3], ("All Academic Fields", "", True))

        self.assertTrue(res["broadened"])
        self.assertEqual(len(res["broadened_steps"]), 3)
        self.assertIn("Broadened field", res["broadened_summary"])
        self.assertIn("Removed university filter", res["broadened_summary"])
        self.assertFalse(res["no_results_after_broadening"])
        self.assertEqual(len(res["scholarships"]), 1)
        self.assertIn("turkiyeburslari.gov.tr", res["official_country_program"]["url"])

    def test_no_results_only_after_all_three_broadening_attempts(self) -> None:
        calls = 0

        def always_empty(params, *, allow_any_field=False, force_fallback=False, progress_callback=None):
            nonlocal calls
            calls += 1
            return {
                "scholarships": [],
                "provider": "groq",
                "model": "openai/gpt-oss-20b",
                "fallback_used": False,
                "fallback_reason": None,
                "search_sources_count": 0,
            }

        with patch("search_agent._run_single_search", side_effect=always_empty):
            res = find_scholarships(
                ScholarshipSearchQuery(
                    degree_level="PhD",
                    field_of_study="Quantum",
                    target_country="Turkey",
                    university="Bilkent",
                )
            )

        self.assertEqual(calls, 4)
        self.assertTrue(res["broadened"])
        self.assertTrue(res["no_results_after_broadening"])
        self.assertEqual(res["scholarships"], [])

    def test_progress_callback_emits_real_search_stages(self) -> None:
        stages: list[tuple[str, str]] = []
        fake_hits = [
            {
                "title": "Bristol Think Big",
                "link": "https://www.bristol.ac.uk/international/fees-finance/scholarships/",
                "snippet": "UK scholarship",
            }
        ]
        fake_pages = [
            {
                "url": "https://www.bristol.ac.uk/international/fees-finance/scholarships/",
                "title": "Think Big Postgraduate Scholarship",
                "h1": "Think Big Postgraduate Scholarship",
                "text": "Pakistani students eligible for Master's Computer Science.",
                "last_verified": "2026-12-17",
            }
        ]
        fake_llm = json.dumps(
            {
                "scholarships": [
                    {
                        "name": "Think Big Postgraduate Scholarship",
                        "provider": "University of Bristol",
                        "country": "United Kingdom",
                        "funding_type": "Partial",
                        "eligible_for_pakistan": True,
                        "eligibility": "Pakistani MS CS applicants.",
                        "required_documents": ["See the official page for details"],
                        "deadline": UNCONFIRMED_DEADLINE_TEXT,
                        "deadline_iso": None,
                        "official_url": "https://www.bristol.ac.uk/international/fees-finance/scholarships/",
                    }
                ]
            }
        )

        with (
            patch("search_agent._gather_web_results", return_value=fake_hits),
            patch("search_agent.fetch_pages_batch", return_value=fake_pages),
            patch("search_agent.generate_completion") as mock_llm,
        ):
            mock_llm.return_value = type(
                "LLMRes",
                (),
                {
                    "content": fake_llm,
                    "provider": "groq",
                    "model": "openai/gpt-oss-20b",
                    "fallback_used": False,
                    "fallback_reason": None,
                },
            )()
            res = find_scholarships(
                ScholarshipSearchQuery(
                    degree_level="MS",
                    field_of_study="Computer Science",
                    target_country="United Kingdom",
                ),
                progress_callback=lambda stage, msg: stages.append((stage, msg)),
            )

        self.assertEqual(len(res["scholarships"]), 1)
        self.assertEqual([s for s, _ in stages], ["searching", "fetching", "extracting"])

    def test_null_deadline_cards_preserved_while_past_deadline_removed(self) -> None:
        fake_llm_payload = json.dumps(
            {
                "scholarships": [
                    {
                        "name": "UK Open Scholarship (Unconfirmed Cycle)",
                        "provider": "UK Council",
                        "country": "United Kingdom",
                        "funding_type": "Fully Funded",
                        "eligibility": "Pakistani MS CS applicants",
                        "required_documents": ["Transcripts", "SOP"],
                        "deadline": None,
                        "deadline_iso": None,
                        "official_url": "https://www.chevening.org/scholarship/pakistan/",
                    },
                    {
                        "name": "Expired UK Award",
                        "provider": "UK University",
                        "country": "United Kingdom",
                        "funding_type": "Partial",
                        "eligibility": "MS students",
                        "required_documents": ["Transcripts"],
                        "deadline": "2025-01-15",
                        "deadline_iso": "2025-01-15",
                        "official_url": "https://www.gov.uk/",
                    },
                ]
            }
        )

        fetched_pages = [
            {
                "url": "https://www.chevening.org/scholarship/pakistan/",
                "title": "UK Open Scholarship (Unconfirmed Cycle)",
                "h1": "UK Open Scholarship (Unconfirmed Cycle)",
                "text": "Open to Pakistani Master's students in Computer Science.",
                "last_verified": "2026-11-26",
            },
            {
                "url": "https://www.gov.uk/",
                "title": "Expired UK Award",
                "h1": "Expired UK Award",
                "text": "Expired award.",
                "last_verified": "2026-11-26",
            },
        ]

        with (
            patch("search_agent._gather_web_results", return_value=[{"title": "UK", "link": "https://www.chevening.org/scholarship/pakistan/", "snippet": ""}]),
            patch("search_agent.fetch_pages_batch", return_value=fetched_pages),
            patch("search_agent.generate_completion") as mock_llm,
        ):
            mock_llm.return_value = type(
                "LLMRes",
                (),
                {
                    "content": fake_llm_payload,
                    "provider": "groq",
                    "model": "openai/gpt-oss-20b",
                    "fallback_used": False,
                    "fallback_reason": None,
                },
            )()
            res = find_scholarships(
                ScholarshipSearchQuery(
                    degree_level="MS",
                    field_of_study="Computer Science",
                    target_country="United Kingdom",
                )
            )

        self.assertFalse(res["no_results_after_broadening"])
        self.assertEqual(len(res["scholarships"]), 1)
        kept = res["scholarships"][0]
        self.assertEqual(kept["name"], "UK Open Scholarship (Unconfirmed Cycle)")
        self.assertEqual(kept["deadline"], UNCONFIRMED_DEADLINE_TEXT)
        self.assertIsNone(kept["deadline_iso"])
        self.assertFalse(kept["is_expired"])

    def test_malformed_llm_response_logs_error_and_raises(self) -> None:
        with self.assertLogs("search_agent", level="ERROR") as log_ctx:
            with self.assertRaises(ValueError):
                _extract_json_payload("Sorry, I cannot provide JSON right now.")
        self.assertTrue(any("Failed to parse LLM JSON response" in msg for msg in log_ctx.output))

    def test_search_queries_use_degree_mapping_scholarship_and_international_students(self) -> None:
        cases = [
            ("BS", "undergraduate"),
            ("MS", "Master's degree"),
            ("PhD", "PhD / doctoral"),
        ]
        for degree_code, expected_phrase in cases:
            queries = build_search_queries(
                ScholarshipSearchQuery(
                    degree_level=degree_code,
                    field_of_study="Computer Science",
                    target_country="United Kingdom",
                )
            )
            self.assertIn(len(queries), (3, 4))
            for q in queries:
                self.assertIn(expected_phrase, q)
                self.assertIn("scholarship", q.lower())
                self.assertNotIn(" MS ", f" {q} ")
            self.assertIn("pakistani students", queries[0].lower())
            self.assertIn("fully funded", queries[1].lower())
            self.assertIn("international", queries[1].lower())
            self.assertTrue(any("site:" in q.lower() for q in queries))

            queries_with_uni = build_search_queries(
                ScholarshipSearchQuery(
                    degree_level=degree_code,
                    field_of_study="Computer Science",
                    target_country="Germany",
                    university="TU Munich",
                )
            )
            self.assertEqual(len(queries_with_uni), 4)
            self.assertIn("TU Munich", queries_with_uni[3])

    def test_serper_primary_24h_cache_and_http_429_ddgs_fallback(self) -> None:
        self.assertEqual(country_to_gl("United Kingdom"), "uk")
        self.assertEqual(country_to_gl("Germany"), "de")
        self.assertEqual(country_to_gl("Turkey"), "tr")

        with tempfile.TemporaryDirectory() as tmpdir:
            cache_file = Path(tmpdir) / "search_cache.json"
            sample_hits = [
                {
                    "title": "University of Bristol Think Big",
                    "link": "https://www.bristol.ac.uk/international/fees-finance/scholarships/",
                    "snippet": "Official UK scholarship",
                }
            ]

            with patch("search_agent._fetch_serper_results", return_value=sample_hits) as mock_serper:
                meta1: dict = {}
                res1 = fetch_web_results(
                    "Master's degree Computer Science scholarship Pakistani students",
                    gl="uk",
                    meta=meta1,
                    cache_path=cache_file,
                )
                self.assertEqual(res1, sample_hits)
                self.assertEqual(mock_serper.call_count, 1)
                self.assertEqual(meta1["search_provider"], "serper")
                self.assertFalse(meta1["cache_hit"])

                # Second call within 24 hours must hit cache without calling Serper.
                meta2: dict = {}
                res2 = fetch_web_results(
                    "Master's degree Computer Science scholarship Pakistani students",
                    gl="uk",
                    meta=meta2,
                    cache_path=cache_file,
                )
                self.assertEqual(res2, sample_hits)
                self.assertEqual(mock_serper.call_count, 1)
                self.assertTrue(meta2["cache_hit"])

            # Verify 24-hour TTL expiration removes stale entry.
            key = _make_cache_key("expired query", "uk")
            _save_cached_results(key, sample_hits, cache_path=cache_file, now=1000.0)
            self.assertIsNotNone(
                _load_cached_results(key, cache_path=cache_file, now=1000.0 + 3600)
            )
            self.assertIsNone(
                _load_cached_results(key, cache_path=cache_file, now=1000.0 + 24 * 3600 + 1)
            )

            # HTTP 429 from Serper gives clean warning and falls back to DDGS.
            ddgs_hits = [
                {
                    "title": "Chevening",
                    "link": "https://www.chevening.org/scholarship/pakistan/",
                    "snippet": "Official Chevening",
                }
            ]
            with (
                patch(
                    "search_agent._fetch_serper_results",
                    side_effect=SerperQuotaExceededError("HTTP 429", status_code=429),
                ),
                patch("search_agent._fetch_ddgs_results", return_value=ddgs_hits) as mock_ddgs,
            ):
                meta429: dict = {}
                res429 = fetch_web_results(
                    "Master's degree AI scholarship Pakistani students",
                    gl="uk",
                    meta=meta429,
                    cache_path=cache_file,
                )
            self.assertEqual(res429, ddgs_hits)
            self.assertEqual(mock_ddgs.call_count, 1)
            self.assertTrue(meta429["serper_quota_exceeded"])
            self.assertIn("429", meta429["search_warning"])
            self.assertEqual(meta429["search_provider"], "ddgs")

    def test_official_url_filter_blocks_blogs_aggregators_and_news(self) -> None:
        official_urls = [
            "https://www.gov.uk/government/topical-events",
            "https://cscuk.fcdo.gov.uk/scholarships/",
            "https://www.ox.ac.uk/admissions/graduate/fees-and-funding",
            "https://www.bristol.ac.uk/international/fees-finance/scholarships/",
            "https://www.stanford.edu/academics/",
            "https://www.chevening.org/scholarship/pakistan/",
            "https://www.daad.de/en/studying-in-germany/scholarships/",
            "https://www.usefp.org/scholarships/fulbright-degree.cfm",
            "https://www.hec.gov.pk/english/scholarshipsgrants/Pages/default.aspx",
            "https://erasmus-plus.ec.europa.eu/opportunities/opportunities-for-individuals/students/erasmus-mundus-joint-masters",
            "https://www.tum.de/en/studies/fees-and-financial-aid/scholarships",
            "https://www.uni-bonn.de/en/studying/international-students/scholarships",
        ]
        for url in official_urls:
            self.assertTrue(is_official_scholarship_url(url), f"Expected official: {url}")

        non_official_urls = [
            "https://www.scholarshipsads.com/computer-science-it-scholarships-for-pakistani-students-in-uk",
            "https://studytribune.com/scholarships/uk-scholarships-for-pakistani-students/",
            "https://propakistani.pk/2026/09/25/oxford-university-offers-fully-funded-masters-and-phd-scholarships-for-pakistanis/",
            "https://www.globaladmissions.com/scholarships-for/pakistan/united-kingdom",
            "https://www.scholarships.com.pk/scholarships-in-uk/",
            "https://medium.com/@someone/uk-scholarships-2026",
        ]
        for url in non_official_urls:
            self.assertFalse(is_official_scholarship_url(url), f"Expected blocked: {url}")

    def test_non_official_cards_filtered_and_empty_official_message_shown(self) -> None:
        bristol_url = "https://www.bristol.ac.uk/international/fees-finance/scholarships/"
        mixed_hits = [
            {"title": "Blog", "link": "https://studytribune.com/uk-scholarships/", "snippet": "blog"},
            {"title": "Official Bristol", "link": bristol_url, "snippet": "Bristol"},
        ]
        with patch("search_agent.fetch_web_results", return_value=mixed_hits):
            gathered = _gather_web_results(
                ScholarshipSearchQuery(
                    degree_level="MS",
                    field_of_study="Computer Science",
                    target_country="United Kingdom",
                )
            )
        self.assertEqual(len(gathered), 1)
        self.assertEqual(gathered[0]["link"], bristol_url)

        fetched_bristol = [
            {
                "url": bristol_url,
                "title": "Think Big Postgraduate Scholarship",
                "h1": "Think Big Postgraduate Scholarship",
                "text": "Eligible for Pakistani international postgraduate students.",
                "last_verified": "2026-11-26",
            }
        ]

        # If LLM returns a mix of blog + official cards, only fetched official card survives.
        mixed_llm = json.dumps(
            {
                "scholarships": [
                    {
                        "name": "Blog Aggregator Listing",
                        "provider": "Blog",
                        "country": "UK",
                        "funding_type": "Partial",
                        "eligible_for_pakistan": True,
                        "eligibility": "MS",
                        "required_documents": ["CV"],
                        "deadline": None,
                        "deadline_iso": None,
                        "official_url": "https://www.scholarshipsads.com/uk-cs",
                    },
                    {
                        "name": "Think Big Postgraduate Scholarship",
                        "provider": "University of Bristol",
                        "country": "United Kingdom",
                        "funding_type": "Partial",
                        "eligible_for_pakistan": True,
                        "eligibility": "Pakistani MS CS applicants",
                        "required_documents": [],
                        "deadline": None,
                        "deadline_iso": None,
                        "official_url": bristol_url,
                    },
                ]
            }
        )
        with (
            patch("search_agent.fetch_web_results", return_value=mixed_hits),
            patch("search_agent.fetch_pages_batch", return_value=fetched_bristol),
            patch("search_agent.generate_completion") as mock_llm,
        ):
            mock_llm.return_value = type(
                "LLMRes",
                (),
                {
                    "content": mixed_llm,
                    "provider": "groq",
                    "model": "openai/gpt-oss-20b",
                    "fallback_used": False,
                    "fallback_reason": None,
                },
            )()
            res = find_scholarships(
                ScholarshipSearchQuery(
                    degree_level="MS",
                    field_of_study="Computer Science",
                    target_country="United Kingdom",
                )
            )
        self.assertEqual(len(res["scholarships"]), 1)
        card = res["scholarships"][0]
        self.assertEqual(card["name"], "Think Big Postgraduate Scholarship")
        self.assertEqual(card["last_verified"], "2026-11-26")
        self.assertEqual(card["required_documents"], [MISSING_INFO_TEXT])

        # When only blogs exist (0 official sources), returns verified-empty message.
        only_blogs = [{"title": "Blog", "link": "https://studytribune.com/uk", "snippet": "blog"}]
        with patch("search_agent.fetch_web_results", return_value=only_blogs):
            empty_res = find_scholarships(
                ScholarshipSearchQuery(
                    degree_level="MS",
                    field_of_study="Computer Science",
                    target_country="United Kingdom",
                )
            )
        self.assertTrue(empty_res["no_results_after_broadening"])
        self.assertEqual(empty_res["scholarships"], [])
        self.assertEqual(empty_res["no_results_message"], NO_VERIFIED_OFFICIAL_RESULTS_MSG)

    def test_unfetchable_pages_dropped_and_non_pakistan_region_excluded(self) -> None:
        # Unfetchable URL returns None and is excluded from batch results.
        with tempfile.TemporaryDirectory() as tmpdir:
            page_cache = Path(tmpdir) / "page_cache.json"
            with (
                patch("search_agent._fetch_page_direct", return_value=None),
                patch("search_agent._fetch_page_serper_scrape", return_value=None),
            ):
                dropped = fetch_page_content(
                    "https://www.ox.ac.uk/broken",
                    page_cache_path=page_cache,
                )
            self.assertIsNone(dropped)

            with (
                patch(
                    "search_agent._fetch_page_direct",
                    side_effect=[
                        ("Valid Page", "Valid Page", "x " * 120),
                        None,
                    ],
                ),
                patch("search_agent._fetch_page_serper_scrape", return_value=None),
            ):
                batch = fetch_pages_batch(
                    ["https://www.ox.ac.uk/valid", "https://www.ox.ac.uk/broken"],
                    page_cache_path=page_cache,
                )
            self.assertEqual(len(batch), 1)
            self.assertEqual(batch[0]["url"], "https://www.ox.ac.uk/valid")

        # Nationality exclusion drops Africa-only / non-Pakistan scholarships.
        africa_item = {
            "name": "Mastercard Foundation Scholars Program",
            "eligible_for_pakistan": True,
            "eligibility": "Open to Sub-Saharan Africa citizens only.",
        }
        self.assertTrue(_is_pakistan_excluded(africa_item, "Applications open for African citizens."))
        self.assertTrue(
            _is_pakistan_excluded(
                {"name": "Some Award", "eligible_for_pakistan": False, "eligibility": "EU only"},
                "EU nationals only.",
            )
        )
        self.assertFalse(
            _is_pakistan_excluded(
                {"name": "Chevening", "eligible_for_pakistan": True, "eligibility": "Pakistani citizens"},
                "Open to citizens of Chevening-eligible countries including Pakistan.",
            )
        )


class TestFrontendAndServer(unittest.TestCase):
    def test_extract_json_handles_fences(self) -> None:
        fenced = '```json\n{"scholarships": [{"name": "DAAD"}]}\n```'
        items = _extract_json_payload(fenced)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["name"], "DAAD")

    def test_ui_tokens_filter_and_warnings_present(self) -> None:
        motion_ref = (BASE_DIR / "motion-reference.md").read_text(encoding="utf-8")
        self.assertTrue(
            motion_ref.startswith("REFERENCE ONLY. Never copy assets, text or brand from this file.")
        )

        css = (BASE_DIR / "static" / "styles.css").read_text(encoding="utf-8")
        for hex_code in ("#0F5132", "#D97706", "#FAFBF9", "#111827", "#15803D", "#B45309", "#B91C1C", "#FEE2E2"):
            self.assertIn(hex_code, css)
        self.assertIn("prefers-reduced-motion", css)
        self.assertNotIn("hero-tilt-card", css)
        self.assertNotIn("hero-split", css)
        self.assertIn("scroll-reveal", css)
        self.assertIn("badge-closing-soon", css)
        self.assertIn("search-progress", css)
        self.assertIn("max-width: 900px", css)
        self.assertIn("skeleton-card", css)

        html = (BASE_DIR / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("Inter", html)
        self.assertIn("Plus+Jakarta+Sans", html)
        self.assertIn("Plus Jakarta Sans", css)
        self.assertNotIn("hero-split", html)
        self.assertNotIn("hero-right-empty", html)
        self.assertNotIn("live-programmes-block", html)
        self.assertNotIn("hero-pakistan-cards", html)
        self.assertIn("search-progress", html)
        self.assertIn("pakistan-grid", html)
        self.assertIn('href="/static/logo.svg"', html)
        self.assertIn('src="/static/logo.svg"', html)
        self.assertIn("Scholarship Finder AI", html)
        self.assertIn("For Pakistani Students", html)
        self.assertNotIn("brand-mark", html)
        self.assertTrue((BASE_DIR / "static" / "logo.svg").exists())
        self.assertIn('id="deadline-filter"', html)
        self.assertIn('id="search-warning-banner"', html)
        self.assertIn("Deadline within:", html)
        for val in ('value="7"', 'value="30"', 'value="90"', 'value="all"'):
            self.assertIn(val, html)

        js = (BASE_DIR / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("Closing Soon", js)
        self.assertIn("Could not load programmes", js)
        self.assertIn("/api/search/stream", js)
        self.assertIn("attachCardTilt", js)
        self.assertNotIn("renderHeroCard", js)
        self.assertIn("Details may be outdated, please re-verify", js)
        self.assertIn("Last ${item.days_remaining}", js)
        self.assertIn("searchWarningBanner", js)

        # Ensure zero reference leftovers in project code
        for path in (
            BASE_DIR / "app.py",
            BASE_DIR / "search_agent.py",
            BASE_DIR / "pakistan_scholarships.py",
            BASE_DIR / "static" / "index.html",
            BASE_DIR / "static" / "styles.css",
            BASE_DIR / "static" / "app.js",
        ):
            text = path.read_text(encoding="utf-8").lower()
            for banned in ("cloudfront.net", "higgs.ai", "flowmead", "webgl"):
                self.assertNotIn(banned, text, f"Leftover '{banned}' found in {path.name}")

    def test_live_http_endpoints(self) -> None:
        port = "8014"
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", port],
            cwd=str(BASE_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            home_html = ""
            deadline = time.time() + 12.0
            while time.time() < deadline:
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as home:
                        self.assertEqual(home.status, 200)
                        home_html = home.read().decode("utf-8")
                    break
                except urllib.error.URLError:
                    time.sleep(0.4)
            self.assertIn("Scholarship Finder AI", home_html)

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/static/logo.svg", timeout=10) as logo_resp:
                self.assertEqual(logo_resp.status, 200)
                self.assertIn("<svg", logo_resp.read().decode("utf-8"))

            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/api/pakistan-scholarships", timeout=45
            ) as pk_resp:
                pk = json.loads(pk_resp.read())
            self.assertEqual(pk["count"], 6)
            expected_six = {
                "HEC Scholarships",
                "Fulbright Scholarship (USEFP)",
                "Chevening Scholarship",
                "DAAD Scholarships",
                "Commonwealth Scholarships",
                "Erasmus Mundus Joint Masters",
            }
            actual_names = {item["name"] for item in pk["scholarships"]}
            self.assertEqual(actual_names, expected_six)
            for item in pk["scholarships"]:
                self.assertTrue(item["official_url"].startswith("https://"))
                self.assertTrue(item["last_verified"])

            bad_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/search",
                data=json.dumps({"degree_level": "BS", "field_of_study": "A", "target_country": "UK"}).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(bad_req, timeout=10)
            self.assertEqual(ctx.exception.code, 422)
            ctx.exception.close()
        finally:
            proc.terminate()
            proc.wait(timeout=5)
            if proc.stdout:
                proc.stdout.close()
            if proc.stderr:
                proc.stderr.close()


if __name__ == "__main__":
    unittest.main()
