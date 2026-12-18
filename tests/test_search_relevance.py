"""Tests for search result relevance filtering, deadline honesty, link classification, and merging."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import app
from llm_client import AllLLMProvidersFailedError, DAILY_LIMIT_USER_MSG, LLMResult
from scholarship_schema import (
    MISSING_INFO_TEXT,
    UNCONFIRMED_DEADLINE_TEXT,
    filter_active_scholarships,
    is_general_listing_url,
    normalize_scholarship,
)
from search_agent import (
    ScholarshipSearchQuery,
    _gather_web_results,
    _is_degree_level_incompatible,
    _is_non_scholarship_course_page,
    _load_cached_results,
    _save_cached_results,
    build_search_queries,
    canonical_dedupe_url,
    canonicalize_country,
    canonicalize_field_of_study,
    check_eligibility_match,
    extract_source_snippet,
    find_scholarships,
    is_field_relevant,
    merge_duplicate_scholarships,
)

BASE_DIR = Path(__file__).resolve().parent.parent


class TestSearchRelevanceAndHonesty(unittest.TestCase):
    def test_computer_science_excludes_music_fine_art_and_architecture(self) -> None:
        pages = [
            {
                "url": "https://www2.daad.de/deutschland/stipendium/datenbank/en/21148-scholarship-database/?detail=57742001",
                "title": "Study Scholarships - Postgraduate Studies in the Fields of Music - DAAD",
                "h1": "Study Scholarships - Postgraduate Studies in the Fields of Music",
                "text": "DAAD scholarships for graduates in Music from Pakistan and developing countries.",
                "last_verified": "2026-12-17",
            },
            {
                "url": "https://www2.daad.de/deutschland/stipendium/datenbank/en/21148-scholarship-database/?detail=57742002",
                "title": "Study Scholarships - Postgraduate Studies in the Fields of Fine Art, Design, Visual Communication and Film",
                "h1": "Study Scholarships - Postgraduate Studies in the Fields of Fine Art, Design, Visual Communication and Film",
                "text": "Funding for Fine Art and Visual Communication Master's students including Pakistan.",
                "last_verified": "2026-12-17",
            },
            {
                "url": "https://www2.daad.de/deutschland/stipendium/datenbank/en/21148-scholarship-database/?detail=57742003",
                "title": "Study Scholarships - Postgraduate Studies in the Field of Architecture",
                "h1": "Study Scholarships - Postgraduate Studies in the Field of Architecture",
                "text": "Funding for Architecture postgraduate degrees open to international students including Pakistan.",
                "last_verified": "2026-12-17",
            },
            {
                "url": "https://www2.daad.de/deutschland/stipendium/datenbank/en/21148-scholarship-database/?detail=57742130",
                "title": "Study Scholarships for STEM Disciplines - DAAD",
                "h1": "Study Scholarships for STEM Disciplines",
                "text": "Master's scholarships in mathematics, computer science, natural sciences and engineering for international graduates including Pakistan.",
                "last_verified": "2026-12-17",
            },
            {
                "url": "https://www.daad.pk/en/find-funding/daad-scholarship-programmes-for-pakistan/",
                "title": "DAAD Scholarship Programmes for Pakistan",
                "h1": "DAAD Scholarship Programmes for Pakistan",
                "text": "Study Scholarships - Master Studies for All Academic Disciplines for applicants from Pakistan. Generally at the end of July.",
                "last_verified": "2026-12-17",
            },
        ]
        web_results = [{"title": p["title"], "link": p["url"], "snippet": p["text"][:100]} for p in pages]
        llm_payload = {
            "scholarships": [
                {
                    "name": "Study Scholarships - Postgraduate Studies in the Fields of Music",
                    "provider": "DAAD",
                    "country": "Germany",
                    "funding_type": "Fully Funded",
                    "eligible_for_pakistan": True,
                    "eligibility": "Master's graduates in Music from Pakistan.",
                    "required_documents": ["Portfolio", "CV"],
                    "deadline": "Generally at the end of July",
                    "deadline_iso": None,
                    "official_url": pages[0]["url"],
                },
                {
                    "name": "Study Scholarships - Postgraduate Studies in the Fields of Fine Art, Design, Visual Communication and Film",
                    "provider": "DAAD",
                    "country": "Germany",
                    "funding_type": "Fully Funded",
                    "eligible_for_pakistan": True,
                    "eligibility": "Fine Art graduates from Pakistan.",
                    "required_documents": ["Work samples"],
                    "deadline": "Check official website for current cycle",
                    "deadline_iso": None,
                    "official_url": pages[1]["url"],
                },
                {
                    "name": "Study Scholarships - Postgraduate Studies in the Field of Architecture",
                    "provider": "DAAD",
                    "country": "Germany",
                    "funding_type": "Fully Funded",
                    "eligible_for_pakistan": True,
                    "eligibility": "Architecture Master's candidates from Pakistan.",
                    "required_documents": ["Design portfolio"],
                    "deadline": "Check official website for current cycle",
                    "deadline_iso": None,
                    "official_url": pages[2]["url"],
                },
                {
                    "name": "Study Scholarships for STEM Disciplines",
                    "provider": "DAAD",
                    "country": "Germany",
                    "funding_type": "Fully Funded",
                    "eligible_for_pakistan": True,
                    "eligibility": "Graduates from Pakistan applying for a Master's degree in STEM / Computer Science.",
                    "required_documents": ["CV", "University degree certificates"],
                    "deadline": "Check official website for current cycle",
                    "deadline_iso": None,
                    "official_url": pages[3]["url"],
                },
                {
                    "name": "Study Scholarships - Master Studies for All Academic Disciplines",
                    "provider": "DAAD",
                    "country": "Germany",
                    "funding_type": "Fully Funded",
                    "eligible_for_pakistan": True,
                    "eligibility": "Pakistani graduates in all academic disciplines for Master's degree study in Germany.",
                    "required_documents": [MISSING_INFO_TEXT],
                    "deadline": "Generally at the end of July",
                    "deadline_iso": None,
                    "official_url": pages[4]["url"],
                },
            ]
        }

        with (
            patch("search_agent._gather_web_results", return_value=web_results),
            patch("search_agent.fetch_pages_batch", return_value=pages),
            patch(
                "search_agent.generate_completion",
                return_value=LLMResult(
                    content=json.dumps(llm_payload),
                    provider="groq",
                    model="test",
                    fallback_used=False,
                ),
            ),
        ):
            res = find_scholarships(
                ScholarshipSearchQuery(
                    degree_level="MS",
                    field_of_study="Computer Science",
                    target_country="Germany",
                )
            )

        names = [s["name"] for s in res["scholarships"]]
        self.assertEqual(len(names), 2)
        self.assertIn("Study Scholarships for STEM Disciplines", names)
        self.assertIn("Study Scholarships - Master Studies for All Academic Disciplines", names)
        for bad in ("Music", "Fine Art", "Architecture"):
            self.assertFalse(any(bad in name for name in names), f"Unexpected unrelated card: {names}")

    def test_approximate_month_deadline_has_no_countdown_or_badge(self) -> None:
        card = normalize_scholarship(
            {
                "name": "DAAD Study Scholarships",
                "provider": "DAAD",
                "country": "Germany",
                "funding_type": "Fully Funded",
                "eligibility": "Graduates from Pakistan in all disciplines.",
                "required_documents": [MISSING_INFO_TEXT],
                "deadline": "Generally at the end of July",
                "deadline_iso": "2027-07-31",
                "official_url": "https://www.daad.pk/en/find-funding/daad-scholarship-programmes-for-pakistan/",
            }
        )
        self.assertEqual(card["deadline"], "Usually around July (check official page)")
        self.assertIsNone(card["deadline_iso"])
        self.assertIsNone(card["days_remaining"])
        self.assertFalse(card["is_closing_soon"])
        self.assertFalse(card["is_urgent"])
        self.assertIsNone(card["urgency_status"])
        self.assertFalse(card["is_expired"])
        self.assertEqual(len(filter_active_scholarships([card])), 1)

    def test_listing_url_detection_and_frontend_labels(self) -> None:
        self.assertTrue(
            is_general_listing_url(
                "https://www.daad.pk/en/find-funding/daad-scholarship-programmes-for-pakistan/",
                "DAAD Scholarship Programmes for Pakistan",
            )
        )
        self.assertFalse(
            is_general_listing_url(
                "https://www2.daad.de/deutschland/stipendium/datenbank/en/21148-scholarship-database/?detail=57742130",
                "Study Scholarships for STEM Disciplines",
            )
        )

        app_js = (BASE_DIR / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("Official Programme List", app_js)
        self.assertIn("Apply on Official Site", app_js)
        self.assertIn("item.eligibility_match === true", app_js)

    def test_eligibility_match_requires_real_text_degree_and_pakistan(self) -> None:
        params = ScholarshipSearchQuery(
            degree_level="MS",
            field_of_study="Computer Science",
            target_country="Germany",
        )
        page_ms = {
            "url": "https://www2.daad.de/deutschland/stipendium/datenbank/en/21148-scholarship-database/?detail=57742130",
            "title": "Study Scholarships for STEM Disciplines",
            "h1": "Study Scholarships for STEM Disciplines",
            "text": "Open to graduates from Pakistan pursuing a Master's degree in Germany.",
        }
        self.assertTrue(
            check_eligibility_match(
                params,
                {
                    "name": "Study Scholarships for STEM Disciplines",
                    "eligibility": "Bachelor's graduates from Pakistan applying for a Master's degree in STEM.",
                },
                page_ms,
            )
        )
        self.assertFalse(
            check_eligibility_match(
                params,
                {
                    "name": "Study Scholarships for STEM Disciplines",
                    "eligibility": MISSING_INFO_TEXT,
                },
                page_ms,
            )
        )
        self.assertFalse(
            check_eligibility_match(
                params,
                {
                    "name": "PhD Only Research Fellowship",
                    "eligibility": "PhD only doctoral researchers from Pakistan.",
                },
                page_ms,
            )
        )

    def test_merges_duplicate_and_same_page_cards(self) -> None:
        cards = [
            {
                "name": "Study Scholarships for STEM Disciplines",
                "official_url": "https://www.daad.pk/en/find-funding/daad-scholarship-programmes-for-pakistan/",
                "source_url": "https://www.daad.pk/en/find-funding/daad-scholarship-programmes-for-pakistan/",
                "is_listing_page": True,
                "eligibility": MISSING_INFO_TEXT,
                "required_documents": [MISSING_INFO_TEXT],
                "deadline": "Check official website for current cycle",
                "deadline_iso": None,
                "eligibility_match": False,
            },
            {
                "name": "Study Scholarships for STEM Disciplines",
                "official_url": "https://www2.daad.de/deutschland/stipendium/datenbank/en/21148-scholarship-database/?detail=57742130",
                "source_url": "https://www2.daad.de/deutschland/stipendium/datenbank/en/21148-scholarship-database/?detail=57742130",
                "is_listing_page": False,
                "eligibility": "Master's applicants from Pakistan in STEM fields.",
                "required_documents": ["Online application form", "Degree certificates"],
                "deadline": "2027-02-15",
                "deadline_iso": "2027-02-15",
                "eligibility_match": True,
            },
            {
                "name": "Another Card From Same Listing Page",
                "official_url": "https://www.daad.pk/en/find-funding/daad-scholarship-programmes-for-pakistan/",
                "source_url": "https://www.daad.pk/en/find-funding/daad-scholarship-programmes-for-pakistan/",
                "is_listing_page": True,
                "eligibility": "Graduates from Pakistan in all disciplines.",
                "required_documents": ["CV"],
                "deadline": "Usually around July (check official page)",
                "deadline_iso": None,
                "eligibility_match": True,
            },
        ]
        # Same-page card merges into index 0 first? Wait: normalize name match happens between 0 and 1,
        # which updates index 0's official_url to ?detail=57742130, while source_url index still tracks listing URL or merges cleanly.
        merged = merge_duplicate_scholarships(cards)
        self.assertLessEqual(len(merged), 2)
        stem = next(c for c in merged if "STEM" in c["name"])
        self.assertFalse(stem["is_listing_page"])
        self.assertIn("57742130", stem["official_url"])
        self.assertIn("Online application form", stem["required_documents"])

    def test_drops_non_scholarship_course_catalogue_page(self) -> None:
        course_page = {
            "url": "https://www2.daad.de/deutschland/studienangebote/international-programmes/en/detail/4455/",
            "title": "Master of Science in Computer Science • Saarland University",
            "h1": "Master of Science in Computer Science",
            "text": "Tuition fees, modules, and course structure.",
        }
        self.assertTrue(_is_non_scholarship_course_page(course_page))
        self.assertFalse(
            is_field_relevant(
                "Computer Science",
                {"name": "Music Fellowship", "eligibility": "For conservatories"},
                {"h1": "Music Fellowship", "title": "Music Fellowship", "text": "All disciplines mentioned elsewhere"},
            )
        )

    def test_cs_and_computer_aliases_expand_in_first_query_and_relevance(self) -> None:
        for field in ("Computer", "CS", "Computer Science"):
            queries = build_search_queries(
                ScholarshipSearchQuery(
                    degree_level="MS",
                    field_of_study=field,
                    target_country="Germany",
                    university="RWTH Aachen",
                )
            )
            self.assertEqual(len(queries), 4)
            q1 = queries[0].lower()
            for kw in ("computer science", "informatics", "software", "it", "stem", "engineering"):
                self.assertIn(kw, q1)
            self.assertIn("daad", queries[2].lower())
            self.assertIn("rwth aachen", queries[3].lower())
            self.assertTrue(
                is_field_relevant(
                    field,
                    {"name": "DAAD STEM Scholarship", "eligibility": "MSc Informatics"},
                    {"h1": "STEM Scholarships", "title": "DAAD", "text": "Master studies in IT and engineering."},
                )
            )

    def test_gather_web_results_merges_and_dedupes_official_urls(self) -> None:
        def fake_fetch(query: str, *, gl: str = "pk", max_results: int = 10, meta=None):
            if "Pakistani students" in query:
                return [
                    {"title": "DAAD STEM", "link": "https://www2.daad.de/deutschland/stipendium/datenbank/en/21148-scholarship-database/?detail=57742130", "snippet": ""},
                    {"title": "Course List", "link": "https://www2.daad.de/deutschland/studienangebote/international-programmes/en/detail/4455/", "snippet": ""},
                ]
            if "fully funded" in query.lower():
                return [
                    {"title": "DAAD STEM Dup", "link": "https://www2.daad.de/deutschland/stipendium/datenbank/en/21148-scholarship-database/?detail=57742130/", "snippet": ""},
                    {"title": "TUM Scholarships", "link": "https://www.tum.de/en/studies/fees-and-financial-aid/scholarships", "snippet": ""},
                ]
            return [
                {"title": "DAAD Pakistan", "link": "https://www.daad.pk/en/find-funding/daad-scholarship-programmes-for-pakistan/", "snippet": ""},
                {"title": "Blog", "link": "https://scholarshiproar.com/germany/", "snippet": ""},
            ]

        with patch("search_agent.fetch_web_results", side_effect=fake_fetch):
            hits = _gather_web_results(
                ScholarshipSearchQuery(
                    degree_level="MS",
                    field_of_study="CS",
                    target_country="Germany",
                )
            )
        urls = [h["link"].rstrip("/") for h in hits]
        self.assertEqual(len(urls), 3)
        self.assertIn("https://www.tum.de/en/studies/fees-and-financial-aid/scholarships", urls)
        self.assertFalse(any("studienangebote" in u for u in urls))
        self.assertFalse(any("scholarshiproar" in u for u in urls))

    def test_ui_collapsible_search_details_and_low_results_hint(self) -> None:
        index_html = (BASE_DIR / "static" / "index.html").read_text(encoding="utf-8")
        app_js = (BASE_DIR / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="search-details"', index_html)
        self.assertIn("Search details", index_html)
        self.assertLess(index_html.index('id="results-grid"'), index_html.index('id="official-portal-banner"'))
        self.assertIn("searchDetails.open = false", app_js)
        self.assertIn("Try a broader field or another country", app_js)
        self.assertIn("totalCount >= 3", app_js)

    def test_equivalent_field_and_country_inputs_return_exact_same_scholarships(self) -> None:
        self.assertEqual(canonicalize_field_of_study("Computer"), "Computer Science")
        self.assertEqual(canonicalize_field_of_study("cs"), "Computer Science")
        self.assertEqual(canonicalize_field_of_study("  computer   science "), "Computer Science")
        self.assertEqual(canonicalize_country("uk"), "United Kingdom")
        self.assertEqual(canonicalize_country("germany"), "Germany")

        fake_pages = [
            {
                "url": "https://www2.daad.de/deutschland/stipendium/datenbank/en/21148-scholarship-database/?detail=57742130",
                "title": "Study scholarships for STEM disciplines - DAAD",
                "h1": "Study scholarships for STEM disciplines",
                "text": "High-achieving students from developing and emerging countries who would like to complete a Master's degree in STEM subjects including Computer Science. Documents to be submitted: CV, Letter of motivation, Transcripts.",
                "last_verified": "2026-12-18",
            }
        ]
        fake_hits = [{"title": fake_pages[0]["title"], "link": fake_pages[0]["url"], "snippet": ""}]
        llm_payload = {
            "scholarships": [
                {
                    "name": "Study scholarships for STEM disciplines",
                    "provider": "DAAD",
                    "country": "Germany",
                    "funding_type": "Fully Funded",
                    "eligible_for_pakistan": True,
                    "eligibility": "Bachelor graduates from developing countries for Master's degree in STEM/Computer Science.",
                    "required_documents": ["CV", "Letter of motivation", "Transcripts"],
                    "deadline": "Check official website for current cycle",
                    "deadline_iso": None,
                    "official_url": fake_pages[0]["url"],
                }
            ]
        }

        results = []
        for field_input, country_input in (("Computer", "germany"), ("CS", "Germany"), ("Computer Science", "Germany")):
            with (
                patch("search_agent._gather_web_results", return_value=fake_hits),
                patch("search_agent.fetch_pages_batch", return_value=fake_pages),
                patch(
                    "search_agent.generate_completion",
                    return_value=LLMResult(
                        content=json.dumps(llm_payload),
                        provider="groq",
                        model="test",
                        fallback_used=False,
                    ),
                ),
            ):
                res = find_scholarships(
                    ScholarshipSearchQuery(
                        degree_level="MS",
                        field_of_study=field_input,
                        target_country=country_input,
                    )
                )
                results.append(res["scholarships"])

        self.assertEqual(results[0], results[1])
        self.assertEqual(results[1], results[2])

    def test_phd_only_page_excluded_from_ms_search(self) -> None:
        self.assertTrue(
            _is_degree_level_incompatible(
                "MS",
                {"name": "HEC PhD Scholarships for Germany", "eligibility": "PhD only applicants"},
                {"h1": "Guideline for Germany"},
            )
        )
        self.assertFalse(
            _is_degree_level_incompatible(
                "MS",
                {"name": "DAAD STEM Scholarship", "eligibility": "Master's degree applicants"},
                {"h1": "Study scholarships for STEM disciplines"},
            )
        )

    def test_empty_or_unofficial_search_results_are_not_cached(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_path = Path(tmpdir) / "search_cache.json"
            _save_cached_results("k_empty", [], cache_path=cache_path)
            _save_cached_results(
                "k_blog",
                [{"title": "Blog", "link": "https://scholarshiproar.com/test/", "snippet": ""}],
                cache_path=cache_path,
            )
            self.assertFalse(cache_path.exists())

            _save_cached_results(
                "k_official",
                [{"title": "Chevening", "link": "https://www.chevening.org/scholarships/", "snippet": ""}],
                cache_path=cache_path,
            )
            loaded = _load_cached_results("k_official", cache_path=cache_path)
            self.assertIsNotNone(loaded)
            self.assertEqual(len(loaded or []), 1)

    def test_canonical_dedupe_url_strips_www_tracking_query_fragment_and_slash(self) -> None:
        a = canonical_dedupe_url("https://www.chevening.org/scholarships/?utm_source=google#top")
        b = canonical_dedupe_url("http://chevening.org/scholarships/")
        self.assertEqual(a, b)
        self.assertEqual(a, "chevening.org/scholarships")

        # Database detail IDs remain distinct.
        d1 = canonical_dedupe_url("https://www2.daad.de/deutschland/stipendium/datenbank/en/21148-scholarship-database/?detail=57742130#tabs")
        d2 = canonical_dedupe_url("https://www2.daad.de/deutschland/stipendium/datenbank/en/21148-scholarship-database/?detail=50015456")
        self.assertNotEqual(d1, d2)

    def test_source_snippet_ui_url_trace_and_boolean_health_endpoint(self) -> None:
        snippet = extract_source_snippet(
            "Cookie notice Reject Accept Imprint Privacy Policy Objective Funding is available for a Master's degree in Computer Science for students from developing countries."
        )
        self.assertIn("Funding is available", snippet)

        app_js = (BASE_DIR / "static" / "app.js").read_text(encoding="utf-8")
        index_html = (BASE_DIR / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("Source text", app_js)
        self.assertIn("item.source_snippet", app_js)
        self.assertIn('id="search-url-trace"', index_html)
        self.assertIn("renderUrlTrace", app_js)

        client = TestClient(app)
        resp = client.get("/api/health")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(len(body) >= 3)
        self.assertTrue(all(isinstance(v, bool) for v in body.values()))

    def test_university_wide_international_uk_and_course_url_filters(self) -> None:
        from search_agent import (
            _is_non_scholarship_course_url,
            _is_pakistan_excluded,
            is_official_scholarship_url,
        )

        self.assertTrue(_is_non_scholarship_course_url("https://www.ucl.ac.uk/study/prospective-students/graduate/courses/computer-science-msc"))
        self.assertFalse(_is_non_scholarship_course_url("https://www.bristol.ac.uk/international/fees-finance/scholarships/"))
        self.assertFalse(is_official_scholarship_url("https://bd.usembassy.gov/apply-for-global-ugrad/"))
        self.assertTrue(is_official_scholarship_url("https://pk.usembassy.gov/scholarships-exchanges/"))
        self.assertTrue(
            _is_pakistan_excluded(
                {"name": "Fulbright U.S. Student Program", "eligibility": "For U.S. citizens studying abroad"},
                "Open to U.S. citizens",
            )
        )
        self.assertTrue(
            is_field_relevant(
                "Computer Science",
                {"name": "Postgraduate scholarships for international students", "eligibility": "Taught masters"},
                {
                    "h1": "Postgraduate scholarships for international students",
                    "title": "Postgraduate scholarships - GOV.UK",
                    "text": "Apply for a scholarship for international students to study a postgraduate degree in the UK.",
                },
            )
        )

    def test_closed_applications_badge_official_page_button_and_stale_years(self) -> None:
        from datetime import date
        from scholarship_schema import APPLICATIONS_CLOSED_TEXT, STALE_PAGE_NOTE

        closed_card = normalize_scholarship(
            {
                "name": "Chevening Scholarship",
                "provider": "FCDO",
                "country": "United Kingdom",
                "funding_type": "Fully Funded",
                "eligibility": "Pakistani graduates.",
                "required_documents": ["Passport", "Degree certificates"],
                "deadline": UNCONFIRMED_DEADLINE_TEXT,
                "deadline_iso": None,
                "official_url": "https://www.chevening.org/scholarship/pakistan/",
            },
            page_text="Chevening Scholarships are now closed for 2027/28 applications.",
            today=date(2026, 12, 18),
        )
        self.assertTrue(closed_card["applications_closed"])
        self.assertEqual(closed_card["deadline"], APPLICATIONS_CLOSED_TEXT)
        self.assertFalse(closed_card["is_expired"])
        self.assertEqual(len(filter_active_scholarships([closed_card])), 1)

        stale_card = normalize_scholarship(
            {
                "name": "Old Grant Programme",
                "provider": "State Dept",
                "country": "United States",
                "funding_type": "Fully Funded",
                "eligibility": "Undergraduate students.",
                "required_documents": [MISSING_INFO_TEXT],
                "deadline": UNCONFIRMED_DEADLINE_TEXT,
                "deadline_iso": None,
                "official_url": "https://www.usefp.org/scholarships/global-ugrad.cfm",
            },
            page_text="Applications for the 2022 and 2023 exchange cycle were open through March 2023.",
            today=date(2026, 12, 18),
        )
        self.assertTrue(stale_card["page_outdated"])
        self.assertEqual(stale_card["stale_page_note"], STALE_PAGE_NOTE)

        fresh_card = normalize_scholarship(
            {
                "name": "Active 2026/27 Grant",
                "provider": "DAAD",
                "country": "Germany",
                "funding_type": "Fully Funded",
                "eligibility": "Graduates.",
                "required_documents": [MISSING_INFO_TEXT],
                "deadline": UNCONFIRMED_DEADLINE_TEXT,
                "deadline_iso": None,
                "official_url": "https://www.daad.de/en/",
            },
            page_text="Funding available since 2021. Current intake is 2026/2027.",
            today=date(2026, 12, 18),
        )
        self.assertFalse(fresh_card["page_outdated"])

        app_js = (BASE_DIR / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("Applications currently closed", app_js)
        self.assertIn('"Official Page"', app_js)
        self.assertIn("Page may be outdated, verify on the official site", app_js)

    def test_direct_fetch_retries_with_browser_user_agent_and_logs_error(self) -> None:
        from search_agent import _fetch_page_direct

        captured_headers: list[dict[str, str]] = []
        captured_timeouts: list[float] = []

        class FakeResp:
            status = 200

            def __init__(self, body: bytes) -> None:
                self._body = body

            def read(self, _limit: int = -1) -> bytes:
                return self._body

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        good_html = (
            b"<html><head><title>HEC Scholarships</title></head>"
            b"<body><h1>HEC Scholarships</h1><p>" + (b"Higher Education Commission Pakistan scholarship programme. " * 6) + b"</p></body></html>"
        )
        attempts = {"count": 0}

        def fake_urlopen(req, timeout=0):
            attempts["count"] += 1
            captured_headers.append(dict(req.header_items()))
            captured_timeouts.append(timeout)
            if attempts["count"] == 1:
                raise TimeoutError("timed out")
            return FakeResp(good_html)

        with (
            patch("search_agent.urllib.request.urlopen", side_effect=fake_urlopen),
            patch("search_agent.time.sleep"),
            self.assertLogs("search_agent", level="WARNING") as log_ctx,
        ):
            parsed = _fetch_page_direct("https://www.hec.gov.pk/english/scholarshipsgrants/Pages/default.aspx")

        self.assertIsNotNone(parsed)
        self.assertEqual(attempts["count"], 2)
        self.assertTrue(all(15 <= t <= 20 for t in captured_timeouts))
        self.assertTrue(any("Chrome/" in h.get("User-agent", "") for h in captured_headers))
        self.assertTrue(any("hec.gov.pk" in msg and "timed out" in msg for msg in log_ctx.output))

    def test_query_cache_skips_repeat_llm_and_returns_stale_cache_on_daily_limit(self) -> None:
        fake_pages = [
            {
                "url": f"https://www2.daad.de/deutschland/stipendium/datenbank/en/21148-scholarship-database/?detail=5774213{i}",
                "title": f"DAAD Computer Science Grant {i}",
                "h1": f"DAAD Computer Science Grant {i}",
                "text": "Master's degree scholarships for Pakistani and developing-country Computer Science students.",
                "last_verified": "2026-12-18",
            }
            for i in range(6)
        ]
        fake_hits = [{"title": p["title"], "link": p["url"], "snippet": ""} for p in fake_pages]
        batch_payloads = [
            LLMResult(
                content=json.dumps(
                    {
                        "scholarships": [
                            {
                                "name": p["title"],
                                "provider": "DAAD",
                                "country": "Germany",
                                "funding_type": "Fully Funded",
                                "eligible_for_pakistan": True,
                                "eligibility": "Pakistani CS graduates.",
                                "required_documents": ["CV"],
                                "deadline": UNCONFIRMED_DEADLINE_TEXT,
                                "deadline_iso": None,
                                "official_url": p["url"],
                            }
                            for p in fake_pages[:3]
                        ]
                    }
                ),
                provider="groq",
                model="openai/gpt-oss-20b",
                fallback_used=False,
            ),
            LLMResult(
                content=json.dumps(
                    {
                        "scholarships": [
                            {
                                "name": p["title"],
                                "provider": "DAAD",
                                "country": "Germany",
                                "funding_type": "Fully Funded",
                                "eligible_for_pakistan": True,
                                "eligibility": "Pakistani CS graduates.",
                                "required_documents": ["CV"],
                                "deadline": UNCONFIRMED_DEADLINE_TEXT,
                                "deadline_iso": None,
                                "official_url": p["url"],
                            }
                            for p in fake_pages[3:]
                        ]
                    }
                ),
                provider="groq",
                model="openai/gpt-oss-20b",
                fallback_used=False,
            ),
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            q_cache = Path(tmpdir) / "query_cache.json"
            with (
                patch("search_agent._gather_web_results", return_value=fake_hits),
                patch("search_agent.fetch_pages_batch", return_value=fake_pages),
                patch("search_agent.generate_completion", side_effect=batch_payloads) as mock_llm,
            ):
                first = find_scholarships(
                    ScholarshipSearchQuery(degree_level="MS", field_of_study="Computer", target_country="Germany"),
                    query_cache_path=q_cache,
                    use_query_cache=True,
                )
            # 6 pages must run in at most 2 batch LLM calls (not 6 separate per-page calls).
            self.assertEqual(mock_llm.call_count, 2)
            self.assertEqual(len(first["scholarships"]), 6)

            # Equivalent alias query ("CS") hits canonical query cache with 0 LLM or web calls.
            with (
                patch("search_agent._gather_web_results", side_effect=AssertionError("Should hit cache")),
                patch("search_agent.generate_completion", side_effect=AssertionError("Should hit cache")),
            ):
                second = find_scholarships(
                    ScholarshipSearchQuery(degree_level="MS", field_of_study="CS", target_country="Germany"),
                    query_cache_path=q_cache,
                    use_query_cache=True,
                )
            self.assertEqual(len(second["scholarships"]), 6)

            # If query cache check is bypassed (e.g. expired TTL) and all LLM providers fail,
            # return saved cached results with clear daily limit + Retry-After notice.
            with (
                patch("search_agent._gather_web_results", return_value=fake_hits),
                patch("search_agent.fetch_pages_batch", return_value=fake_pages),
                patch(
                    "search_agent._load_valid_query_result_cache",
                    side_effect=[None, second],
                ),
                patch(
                    "search_agent.generate_completion",
                    side_effect=AllLLMProvidersFailedError(
                        "Daily AI limit reached, try again later (Retry after: 18m)",
                        user_message="Daily AI limit reached, try again later (Retry after: 18m)",
                        retry_after="18m",
                    ),
                ),
            ):
                limited = find_scholarships(
                    ScholarshipSearchQuery(degree_level="MS", field_of_study="Computer Science", target_country="Germany"),
                    query_cache_path=q_cache,
                    use_query_cache=True,
                )
            self.assertEqual(len(limited["scholarships"]), 6)
            self.assertIn(DAILY_LIMIT_USER_MSG, limited["search_warning"])
            self.assertEqual(limited["retry_after"], "18m")
            self.assertTrue(limited["ai_limit_reached"])


if __name__ == "__main__":
    unittest.main()
