"""Web search and LLM extraction agent with 3-tier broadening and official country links."""

from __future__ import annotations

import json
import logging
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

from ddgs import DDGS

from llm_client import generate_completion
from scholarship_schema import (
    filter_active_scholarships,
    normalize_scholarship,
    sort_scholarships_by_deadline,
)

logger = logging.getLogger(__name__)

BING_RSS_URL = "https://www.bing.com/search?format=rss&q={query}"

_OFFICIAL_COUNTRY_PROGRAMS: dict[str, dict[str, str]] = {
    "turkey": {
        "name": "Türkiye Bursları (Official Turkish Government Scholarships)",
        "url": "https://www.turkiyeburslari.gov.tr/",
    },
    "turkiye": {
        "name": "Türkiye Bursları (Official Turkish Government Scholarships)",
        "url": "https://www.turkiyeburslari.gov.tr/",
    },
    "germany": {
        "name": "DAAD — German Academic Exchange Service",
        "url": "https://www.daad.de/en/studying-in-germany/scholarships/",
    },
    "uk": {
        "name": "Chevening — UK Government Scholarships for Pakistan",
        "url": "https://www.chevening.org/scholarship/pakistan/",
    },
    "united kingdom": {
        "name": "Chevening — UK Government Scholarships for Pakistan",
        "url": "https://www.chevening.org/scholarship/pakistan/",
    },
    "usa": {
        "name": "Fulbright Pakistan (USEFP Official Portal)",
        "url": "https://www.usefp.org/scholarships/fulbright-degree.cfm",
    },
    "united states": {
        "name": "Fulbright Pakistan (USEFP Official Portal)",
        "url": "https://www.usefp.org/scholarships/fulbright-degree.cfm",
    },
    "china": {
        "name": "Chinese Government Scholarship (CSC Official Portal)",
        "url": "https://www.campuschina.org/",
    },
    "hungary": {
        "name": "Stipendium Hungaricum (Hungarian Government Scholarship)",
        "url": "https://stipendiumhungaricum.hu/",
    },
    "japan": {
        "name": "MEXT — Japanese Government Scholarships (Study in Japan)",
        "url": "https://www.studyinjapan.go.jp/en/planning/scholarships/",
    },
    "australia": {
        "name": "Australia Awards Scholarships (DFAT)",
        "url": "https://www.dfat.gov.au/people-to-people/australia-awards/australia-awards-scholarships",
    },
    "canada": {
        "name": "EduCanada — Government of Canada Scholarships",
        "url": "https://www.educanada.ca/scholarships-bourses/index.aspx?lang=eng",
    },
    "south korea": {
        "name": "Global Korea Scholarship (GKS — Study in Korea)",
        "url": "https://www.studyinkorea.go.kr/",
    },
    "korea": {
        "name": "Global Korea Scholarship (GKS — Study in Korea)",
        "url": "https://www.studyinkorea.go.kr/",
    },
    "malaysia": {
        "name": "Malaysia International Scholarship (Ministry of Higher Education)",
        "url": "https://biasiswa.mohe.gov.my/INTER/",
    },
    "saudi arabia": {
        "name": "Study in Saudi Arabia (Ministry of Education)",
        "url": "https://studyinsaudi.moe.gov.sa/",
    },
}

_FIELD_BROADENING_RULES: list[tuple[tuple[str, ...], str]] = [
    (
        ("computer", "cs", "software", "ai", "artificial intelligence", "data", "cyber", "it", "computing"),
        "Computer Science OR Engineering",
    ),
    (
        ("electrical", "mechanical", "civil", "chemical", "aerospace", "robotics", "mechatronics", "engineering"),
        "Engineering OR Applied Sciences",
    ),
    (
        ("business", "finance", "accounting", "mba", "marketing", "economics", "commerce", "management"),
        "Business OR Economics OR Management",
    ),
    (
        ("medicine", "mbbs", "medical", "pharmacy", "nursing", "public health", "biotech", "biology"),
        "Medicine OR Health Sciences OR Life Sciences",
    ),
    (
        ("law", "policy", "international relations", "political", "sociology", "humanities", "arts", "education"),
        "Social Sciences OR Humanities OR Law",
    ),
]


@dataclass(frozen=True)
class ScholarshipSearchQuery:
    """User search parameters submitted from the Scholarship Finder form."""

    degree_level: str
    field_of_study: str
    target_country: str
    university: str = ""
    cgpa: float | None = None
    ielts_score: float | None = None


def broaden_field_of_study(field_of_study: str) -> str:
    """Broaden a specific field into an OR-expanded academic discipline query."""
    cleaned = field_of_study.strip()
    lowered = cleaned.lower()
    for keywords, broadened in _FIELD_BROADENING_RULES:
        if any(kw in lowered for kw in keywords):
            if lowered == broadened.lower():
                return f"{cleaned} OR Science OR Technology"
            return broadened
    return f"{cleaned} OR STEM OR Social Sciences"


_OFFICIAL_ALLOWLIST_DOMAINS: tuple[str, ...] = (
    "chevening.org",
    "daad.de",
    "daad.pk",
    "usefp.org",
    "hec.gov.pk",
    "erasmus-plus.ec.europa.eu",
    "eacea.ec.europa.eu",
    "ec.europa.eu",
    "europa.eu",
    "britishcouncil.org",
    "britishcouncil.pk",
    "cscuk.fcdo.gov.uk",
    "turkiyeburslari.gov.tr",
    "campuschina.org",
    "stipendiumhungaricum.hu",
    "studyinjapan.go.jp",
    "studyinkorea.go.kr",
    "educanada.ca",
    "fulbrightonline.org",
    "cies.org",
    "gatescambridge.org",
    "tum.de",
    "lmu.de",
    "rwth-aachen.de",
    "kit.edu",
    "ethz.ch",
    "epfl.ch",
    "utoronto.ca",
    "ubc.ca",
    "mcgill.ca",
    "uwaterloo.ca",
    "ualberta.ca",
    "tudelft.nl",
    "kth.se",
    "sorbonne-universite.fr",
    "ku.dk",
    "dtu.dk",
)

_BLOCKED_AGGREGATOR_DOMAINS: tuple[str, ...] = (
    "scholarshipsads.com",
    "scholarships.com.pk",
    "scholarships.com",
    "pakscholarships.pk",
    "studytribune.com",
    "globaladmissions.com",
    "studyabroad.pk",
    "propakistani.pk",
    "beyondtaleem.com",
    "opportunitiescircle.com",
    "opportunitydesk.org",
    "scholarshipportal.com",
    "mastersportal.com",
    "bachelorsportal.com",
    "phdportal.com",
    "topuniversities.com",
    "timeshighereducation.com",
    "hotcoursesabroad.com",
    "idp.com",
    "applykite.com",
    "scholarshipunion.com",
    "scholarshipopenings.com",
    "fullyfundedscholar.com",
    "abroadmate.me",
    "pacedraft.com",
    "thenextstep.pk",
    "titansabroad.org",
    "universalscholarships.com",
    "wikipedia.org",
    "youtube.com",
    "facebook.com",
    "linkedin.com",
    "medium.com",
    "blogspot.com",
    "wordpress.com",
    "reddit.com",
    "quora.com",
)

_NON_OFFICIAL_HOST_KEYWORDS: tuple[str, ...] = (
    "blog",
    "news",
    "tribune",
    "taleem",
    "scholarship",
    "opportunities",
    "opportunity",
    "studyabroad",
    "admissions",
    "portal",
    "guide",
    "forum",
)

NO_VERIFIED_OFFICIAL_RESULTS_MSG = "No verified official results, check the official portal"


def _matches_domain_list(host: str, domains: tuple[str, ...]) -> bool:
    """Return True if host matches any domain or subdomain in domains."""
    return any(host == d or host.endswith(f".{d}") for d in domains)


def is_official_scholarship_url(url: str) -> bool:
    """Allow only official government, foundation, academic, or university domains."""
    if not url or not isinstance(url, str):
        return False
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except Exception:
        return False

    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False

    host = parsed.netloc.split(":", 1)[0].lower().strip(".")
    if not host:
        return False

    # Explicit verified official/university allowlist always passes unless blocked.
    if _matches_domain_list(host, _OFFICIAL_ALLOWLIST_DOMAINS):
        return True

    # Reject known aggregators, blogs, news, and social sites.
    if _matches_domain_list(host, _BLOCKED_AGGREGATOR_DOMAINS):
        return False

    # Official government & academic TLDs (.gov, .gov.uk, .ac.uk, .edu, .edu.pk, .go.jp, .gouv.fr, .europa.eu)
    if re.search(r"\.(gov|gouv|go|edu|ac)(\.[a-z]{2})?$|\.europa\.eu$", host):
        return True

    # Reject commercial/blog keyword domains that are not .gov/.edu/.ac
    if any(kw in host for kw in _NON_OFFICIAL_HOST_KEYWORDS):
        return False

    # Allow genuine European/Canadian university host patterns (e.g. uni-bonn.de, tu-berlin.de)
    if re.match(r"^(?:www\.)?(?:uni-|tu-|univ-|universityof)[a-z0-9-]+\.(?:de|at|ch|nl|se|fr|it|es|ca|dk|no|fi)$", host):
        return True

    return False


def _is_official_domain(url: str) -> bool:
    """Alias for is_official_scholarship_url."""
    return is_official_scholarship_url(url)


def get_official_country_program(target_country: str) -> dict[str, str] | None:
    """Return an official government scholarship portal for target_country, if verified."""
    key = target_country.strip().lower()
    if key in _OFFICIAL_COUNTRY_PROGRAMS:
        entry = _OFFICIAL_COUNTRY_PROGRAMS[key]
        return {
            "country": target_country.strip(),
            "name": entry["name"],
            "url": entry["url"],
        }

    # Dynamic lookup restricted strictly to official government/academic domains.
    results = fetch_web_results(
        f"{target_country} official government scholarship international students",
        max_results=8,
    )
    for item in results:
        if _is_official_domain(item["link"]):
            return {
                "country": target_country.strip(),
                "name": item["title"],
                "url": item["link"],
            }
    return None


def fetch_web_results(query: str, *, max_results: int = 8) -> list[dict[str, str]]:
    """Fetch live web search snippets via DDGS backends, falling back to Bing RSS if needed."""
    for backend in ("bing", "google", "ecosia", "yahoo"):
        try:
            raw_hits = list(
                DDGS().text(
                    query,
                    max_results=max_results,
                    backend=backend,
                )
            )
            results: list[dict[str, str]] = []
            for hit in raw_hits:
                title = str(hit.get("title") or "").strip()
                link = str(hit.get("href") or "").strip()
                snippet = str(hit.get("body") or "").strip()
                if title and link:
                    results.append({"title": title, "link": link, "snippet": snippet})
            if results:
                return results
        except Exception as exc:
            logger.debug("DDGS backend %s failed: %s", backend, exc)

    logger.warning("All DDGS backends returned empty results; falling back to Bing RSS.")
    return fetch_bing_rss(query, max_results=max_results)


def fetch_bing_rss(query: str, *, max_results: int = 8, timeout: int = 12) -> list[dict[str, str]]:
    """Fetch live web search snippets from Bing's RSS feed."""
    encoded = urllib.parse.quote_plus(query)
    url = BING_RSS_URL.format(query=encoded)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "Accept": "application/rss+xml, application/xml, text/xml",
        },
        method="GET",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            xml_bytes = resp.read()
    except Exception:
        return []

    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return []

    results: list[dict[str, str]] = []
    for item in root.findall(".//item")[:max_results]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        description = (item.findtext("description") or "").strip()
        if title and link:
            results.append(
                {
                    "title": title,
                    "link": link,
                    "snippet": description,
                }
            )
    return results


_DEGREE_QUERY_TERMS: dict[str, str] = {
    "BS": "undergraduate",
    "MS": "Master's degree",
    "PHD": "PhD / doctoral",
}


def format_degree_for_search(degree_level: str) -> str:
    """Map degree level code (BS/MS/PhD) to unambiguous search terms."""
    cleaned = (degree_level or "").strip()
    return _DEGREE_QUERY_TERMS.get(cleaned.upper(), cleaned)


def build_search_queries(
    params: ScholarshipSearchQuery,
    *,
    allow_any_field: bool = False,
) -> list[str]:
    """Build search queries using natural degree phrases, 'scholarship', and 'international students'."""
    year = date.today().year
    degree_phrase = format_degree_for_search(params.degree_level)
    uni_part = f" {params.university.strip()}" if params.university.strip() else ""

    if allow_any_field:
        return [
            f"{degree_phrase} scholarship in {params.target_country} for Pakistani and international students {year} {year + 1}",
            f"{params.target_country} government university {degree_phrase} scholarship international students",
        ]

    return [
        f"{degree_phrase} {params.field_of_study} scholarship in {params.target_country}{uni_part} for Pakistani and international students {year} {year + 1}",
        f"{params.target_country} {degree_phrase} {params.field_of_study} scholarship international students official",
    ]


def _gather_web_results(
    params: ScholarshipSearchQuery,
    *,
    allow_any_field: bool = False,
) -> list[dict[str, str]]:
    """Run focused web searches for the student's profile and deduplicate by URL."""
    queries = build_search_queries(params, allow_any_field=allow_any_field)

    seen_links: set[str] = set()
    combined: list[dict[str, str]] = []
    for q in queries:
        for entry in fetch_web_results(q, max_results=12):
            if not is_official_scholarship_url(entry["link"]):
                continue
            link_key = entry["link"].rstrip("/").lower()
            if link_key not in seen_links:
                seen_links.add(link_key)
                combined.append(entry)
    return combined[:14]


def _extract_json_payload(raw_text: str) -> list[dict[str, Any]]:
    """Extract the JSON scholarship array from raw LLM text; log and raise on parse errors."""
    cleaned = (raw_text or "").strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as first_err:
        obj_match = re.search(r"\{[\s\S]*\}|\[[\s\S]*\]", cleaned)
        if not obj_match:
            logger.error("Failed to parse LLM JSON response: %s | raw=%.300r", first_err, raw_text)
            raise ValueError(f"LLM response could not be parsed as JSON: {first_err}") from first_err
        try:
            parsed = json.loads(obj_match.group(0))
        except json.JSONDecodeError as second_err:
            logger.error("Failed to parse extracted JSON block: %s | raw=%.300r", second_err, raw_text)
            raise ValueError(f"LLM JSON block is malformed: {second_err}") from second_err

    if isinstance(parsed, dict):
        if "scholarships" in parsed:
            items = parsed["scholarships"]
        elif "results" in parsed:
            items = parsed["results"]
        else:
            logger.error("LLM JSON missing 'scholarships' key: keys=%s", list(parsed.keys()))
            raise ValueError("LLM JSON response is missing 'scholarships' key.")
    elif isinstance(parsed, list):
        items = parsed
    else:
        logger.error("Unexpected LLM JSON root type: %s", type(parsed).__name__)
        raise ValueError("LLM JSON response has unexpected root structure.")

    if not isinstance(items, list):
        logger.error("LLM 'scholarships' field is not a list: %s", type(items).__name__)
        raise ValueError("LLM 'scholarships' field must be a JSON array.")

    return [item for item in items if isinstance(item, dict)]


def _build_extraction_messages(
    params: ScholarshipSearchQuery,
    web_results: list[dict[str, str]],
) -> list[dict[str, str]]:
    """Build system and user messages instructing the LLM to extract structured cards."""
    today_str = date.today().isoformat()
    profile_lines = [
        f"- Degree Level: {params.degree_level}",
        f"- Field of Study: {params.field_of_study}",
        f"- Target Country: {params.target_country}",
        f"- Preferred University: {params.university or 'Any'}",
        f"- CGPA: {params.cgpa if params.cgpa is not None else 'Not provided'}",
        f"- IELTS Score: {params.ielts_score if params.ielts_score is not None else 'Not provided'}",
        "- Nationality: Pakistani student",
        f"- Today's Date: {today_str}",
    ]

    sources_block = "\n".join(
        f"{idx}. Title: {r['title']}\n   URL: {r['link']}\n   Snippet: {r['snippet'][:280]}"
        for idx, r in enumerate(web_results, start=1)
    ) or "No live search snippets returned."

    system_prompt = (
        "You are an expert Scholarship Advisor for Pakistani students. "
        "Return ONLY valid JSON with a top-level key 'scholarships' containing up to 6 DISTINCT, real "
        "scholarships matching the student's profile. ONLY include scholarships from official domains "
        "(.gov, .gov.uk, .ac.uk, .edu, chevening.org, daad.de, usefp.org, hec.gov.pk, erasmus-plus.ec.europa.eu, "
        "or the university's own official website). NEVER use blog, news, or third-party aggregator URLs. "
        "Do NOT drop scholarships just because their current-cycle "
        "deadline is unconfirmed or varies by university — keep them with deadline set to "
        "'Check official website for current cycle' and deadline_iso set to null. Only exclude programs "
        "that are permanently discontinued or whose confirmed current-cycle deadline has already passed. "
        "Include both Fully Funded and Partial awards when applicable. "
        "Every object inside 'scholarships' MUST have these exact keys:\n"
        "- name (string: distinct official program name)\n"
        "- provider (string)\n"
        "- country (string)\n"
        "- funding_type ('Fully Funded' or 'Partial')\n"
        "- eligibility (string: clear summary referencing degree, nationality, and how the student's CGPA/IELTS fits if provided)\n"
        "- required_documents (array of 3 to 5 short strings)\n"
        "- deadline (string: exact confirmed deadline from Web Search Results, or 'Check official website for current cycle' if not confirmed — NEVER use '~' or guess)\n"
        "- deadline_iso (string YYYY-MM-DD ONLY if an exact current/upcoming date is confirmed in the Web Search Results, otherwise null)\n"
        "- official_url (string starting with https:// from an official government, foundation, or university website)"
    )

    user_prompt = (
        "Student Profile:\n"
        + "\n".join(profile_lines)
        + "\n\nWeb Search Results:\n"
        + sources_block
        + "\n\nReturn ONLY the JSON object."
    )

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def _run_single_search(
    params: ScholarshipSearchQuery,
    *,
    allow_any_field: bool = False,
    force_fallback: bool = False,
) -> dict[str, Any]:
    """Execute one web search + LLM extraction pass and return active sorted official cards."""
    web_results = _gather_web_results(params, allow_any_field=allow_any_field)
    if not web_results:
        return {
            "scholarships": [],
            "provider": "none",
            "model": "none",
            "fallback_used": False,
            "fallback_reason": None,
            "search_sources_count": 0,
        }

    messages = _build_extraction_messages(params, web_results)

    llm_result = generate_completion(
        messages,
        temperature=0.1,
        max_tokens=4096,
        json_mode=True,
        force_fallback=force_fallback,
    )

    raw_items = _extract_json_payload(llm_result.content)
    normalized = [normalize_scholarship(item) for item in raw_items]
    official_only = [
        item for item in normalized if is_official_scholarship_url(item["official_url"])
    ]
    active = filter_active_scholarships(official_only)
    sorted_items = sort_scholarships_by_deadline(active)

    return {
        "scholarships": sorted_items,
        "provider": llm_result.provider,
        "model": llm_result.model,
        "fallback_used": llm_result.fallback_used,
        "fallback_reason": llm_result.fallback_reason,
        "search_sources_count": len(web_results),
    }


def find_scholarships(
    params: ScholarshipSearchQuery,
    *,
    force_fallback: bool = False,
) -> dict[str, Any]:
    """Search for matching scholarships with 3-tier zero-result broadening and official portal lookup."""
    official_program = get_official_country_program(params.target_country)
    result = _run_single_search(params, force_fallback=force_fallback)
    broadened_steps: list[str] = []

    if not result["scholarships"]:
        broadened_field = broaden_field_of_study(params.field_of_study)
        attempts: list[tuple[ScholarshipSearchQuery, bool, str]] = [
            (
                replace(params, field_of_study=broadened_field),
                False,
                f'Broadened field of study from "{params.field_of_study}" to "{broadened_field}"',
            ),
            (
                replace(params, field_of_study=broadened_field, university=""),
                False,
                (
                    f'Removed university filter ("{params.university.strip()}")'
                    if params.university.strip()
                    else f"Expanded search across all universities in {params.target_country}"
                ),
            ),
            (
                replace(params, field_of_study="All Academic Fields", university=""),
                True,
                f"Searched all fields for {params.degree_level} scholarships in {params.target_country}",
            ),
        ]

        for retry_query, any_field, step_desc in attempts:
            broadened_steps.append(step_desc)
            result = _run_single_search(
                retry_query,
                allow_any_field=any_field,
                force_fallback=force_fallback,
            )
            if result["scholarships"]:
                break

    broadened = len(broadened_steps) > 0
    broadened_summary = (
        "No exact matches found, so we broadened your search: " + "; ".join(broadened_steps) + "."
        if broadened
        else ""
    )

    no_results = len(result["scholarships"]) == 0
    return {
        **result,
        "broadened": broadened,
        "broadened_steps": broadened_steps,
        "broadened_summary": broadened_summary,
        "official_country_program": official_program,
        "no_results_after_broadening": no_results,
        "no_results_message": NO_VERIFIED_OFFICIAL_RESULTS_MSG if no_results else "",
    }
