"""Automated unit and integration tests for Scholarship Finder AI."""

from __future__ import annotations

import json
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
from datetime import date
from unittest.mock import patch

from config import BASE_DIR, get_groq_api_key, get_openrouter_api_key
from llm_client import LLMProviderError, generate_completion
from pakistan_scholarships import get_pakistan_scholarships
from scholarship_schema import (
    UNCONFIRMED_DEADLINE_TEXT,
    VERIFICATION_NOTE,
    filter_active_scholarships,
    infer_deadline_iso,
    normalize_scholarship,
    sort_scholarships_by_deadline,
)
from search_agent import (
    NO_VERIFIED_OFFICIAL_RESULTS_MSG,
    ScholarshipSearchQuery,
    _extract_json_payload,
    _gather_web_results,
    _is_official_domain,
    broaden_field_of_study,
    build_search_queries,
    find_scholarships,
    get_official_country_program,
    is_official_scholarship_url,
)


class TestConfigAndEnv(unittest.TestCase):
    def test_env_keys_and_gitignore(self) -> None:
        self.assertTrue(get_groq_api_key(required=True))
        self.assertTrue(get_openrouter_api_key(required=False))
        gitignore = (BASE_DIR / ".gitignore").read_text(encoding="utf-8")
        self.assertIn(".env", gitignore.splitlines())


class TestLLMFallback(unittest.TestCase):
    def test_groq_error_falls_back_to_openrouter(self) -> None:
        calls: list[str] = []

        def fake_call(provider, messages, *, temperature, max_tokens, timeout):
            calls.append(provider.name)
            if provider.name == "groq":
                raise LLMProviderError("groq HTTP 429: rate limit exceeded")
            return '{"scholarships": []}'

        with patch("llm_client._call_chat_completion", side_effect=fake_call):
            result = generate_completion([{"role": "user", "content": "hi"}])

        self.assertEqual(calls, ["groq", "openrouter"])
        self.assertEqual(result.provider, "openrouter")
        self.assertTrue(result.fallback_used)
        self.assertIn("429", result.fallback_reason or "")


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
        approx = normalize_scholarship(
            {"name": "Approx", "deadline": "Annual Cycle (~2027-05-14)", "deadline_iso": "2027-05-14"},
            today=ref,
        )
        self.assertEqual(approx["deadline"], UNCONFIRMED_DEADLINE_TEXT)
        self.assertIsNone(approx["deadline_iso"])
        self.assertIsNone(approx["days_remaining"])


class TestPakistanPrograms(unittest.TestCase):
    def test_pakistan_scholarships_contains_all_six_programs(self) -> None:
        programs = get_pakistan_scholarships(today=date(2026, 11, 25))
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
            self.assertEqual(p["last_verified"], "2026-11-25")
            self.assertEqual(p["verification_note"], VERIFICATION_NOTE)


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

        def fake_single(params, *, allow_any_field=False, force_fallback=False):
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
        self.assertEqual(seen_queries[0], ("Computer", "METU", False))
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

        def always_empty(params, *, allow_any_field=False, force_fallback=False):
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

        with (
            patch("search_agent._gather_web_results", return_value=[{"title": "UK", "link": "https://www.chevening.org/", "snippet": "UK scholarship"}]),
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
            self.assertEqual(len(queries), 2)
            for q in queries:
                self.assertIn(expected_phrase, q)
                self.assertIn("scholarship", q.lower())
                self.assertIn("international students", q.lower())
                self.assertNotIn(" MS ", f" {q} ")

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
        mixed_hits = [
            {"title": "Blog", "link": "https://studytribune.com/uk-scholarships/", "snippet": "blog"},
            {"title": "Official Bristol", "link": "https://www.bristol.ac.uk/scholarships/", "snippet": "Bristol"},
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
        self.assertEqual(gathered[0]["link"], "https://www.bristol.ac.uk/scholarships/")

        # If LLM returns a mix of blog + official cards, only official card survives.
        mixed_llm = json.dumps(
            {
                "scholarships": [
                    {
                        "name": "Blog Aggregator Listing",
                        "provider": "Blog",
                        "country": "UK",
                        "funding_type": "Partial",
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
                        "eligibility": "Pakistani MS CS applicants",
                        "required_documents": ["Offer Letter", "SOP"],
                        "deadline": None,
                        "deadline_iso": None,
                        "official_url": "https://www.bristol.ac.uk/international/fees-finance/scholarships/",
                    },
                ]
            }
        )
        with (
            patch("search_agent.fetch_web_results", return_value=mixed_hits),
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
        self.assertEqual(res["scholarships"][0]["name"], "Think Big Postgraduate Scholarship")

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


class TestFrontendAndServer(unittest.TestCase):
    def test_extract_json_handles_fences(self) -> None:
        fenced = '```json\n{"scholarships": [{"name": "DAAD"}]}\n```'
        items = _extract_json_payload(fenced)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["name"], "DAAD")

    def test_ui_tokens_filter_and_warnings_present(self) -> None:
        css = (BASE_DIR / "static" / "styles.css").read_text(encoding="utf-8")
        for hex_code in ("#0F5132", "#D97706", "#FAFBF9", "#111827", "#15803D", "#B45309", "#B91C1C", "#FEE2E2"):
            self.assertIn(hex_code, css)

        html = (BASE_DIR / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="deadline-filter"', html)
        self.assertIn("Deadline within:", html)
        for val in ('value="7"', 'value="30"', 'value="90"', 'value="all"'):
            self.assertIn(val, html)

        js = (BASE_DIR / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("Closing Soon", js)
        self.assertIn("Details may be outdated, please re-verify", js)
        self.assertIn("Last ${item.days_remaining}", js)

    def test_live_http_endpoints(self) -> None:
        port = "8014"
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", port],
            cwd=str(BASE_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            time.sleep(2.5)
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=10) as home:
                self.assertEqual(home.status, 200)
                self.assertIn("Scholarship Finder AI", home.read().decode("utf-8"))

            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/api/pakistan-scholarships", timeout=10
            ) as pk_resp:
                pk = json.loads(pk_resp.read())
            self.assertEqual(pk["count"], 6)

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
