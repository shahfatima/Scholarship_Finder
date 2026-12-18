"""Web search and LLM extraction agent with 3-tier broadening and official country links."""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any, Callable

from ddgs import DDGS

from config import BASE_DIR, get_serper_api_key
from llm_client import AllLLMProvidersFailedError, generate_completion
from scholarship_schema import (
    MISSING_INFO_TEXT,
    UNCONFIRMED_DEADLINE_TEXT,
    filter_active_scholarships,
    is_general_listing_url,
    normalize_scholarship,
    sort_scholarships_by_deadline,
)

logger = logging.getLogger(__name__)

SERPER_API_URL = "https://google.serper.dev/search"
SERPER_SCRAPE_URL = "https://scrape.serper.dev"
BING_RSS_URL = "https://www.bing.com/search?format=rss&q={query}"
CACHE_TTL_SECONDS = 24 * 60 * 60
STALE_CACHE_RETENTION_SECONDS = 7 * 24 * 60 * 60
DEFAULT_CACHE_PATH = BASE_DIR / ".cache" / "search_cache.json"
DEFAULT_PAGE_CACHE_PATH = BASE_DIR / ".cache" / "page_cache.json"
DEFAULT_EXTRACTION_CACHE_PATH = BASE_DIR / ".cache" / "extraction_cache.json"
DEFAULT_QUERY_RESULT_CACHE_PATH = BASE_DIR / ".cache" / "query_result_cache.json"
_CACHE_LOCK = threading.Lock()

_COUNTRY_GL_MAP: dict[str, str] = {
    "united kingdom": "uk",
    "uk": "uk",
    "england": "uk",
    "scotland": "uk",
    "wales": "uk",
    "united states": "us",
    "usa": "us",
    "us": "us",
    "america": "us",
    "germany": "de",
    "canada": "ca",
    "australia": "au",
    "turkey": "tr",
    "turkiye": "tr",
    "türkiye": "tr",
    "china": "cn",
    "japan": "jp",
    "south korea": "kr",
    "korea": "kr",
    "hungary": "hu",
    "malaysia": "my",
    "saudi arabia": "sa",
    "ksa": "sa",
    "france": "fr",
    "italy": "it",
    "netherlands": "nl",
    "holland": "nl",
    "sweden": "se",
    "switzerland": "ch",
    "ireland": "ie",
    "new zealand": "nz",
    "singapore": "sg",
    "uae": "ae",
    "united arab emirates": "ae",
    "qatar": "qa",
    "spain": "es",
    "austria": "at",
    "belgium": "be",
    "denmark": "dk",
    "norway": "no",
    "finland": "fi",
    "pakistan": "pk",
}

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
    "cambridgetrust.org",
    "tum.de",
    "lmu.de",
    "rwth-aachen.de",
    "tu.berlin",
    "tu-berlin.de",
    "tu-darmstadt.de",
    "tu-dresden.de",
    "fu-berlin.de",
    "hu-berlin.de",
    "fau.de",
    "h-brs.de",
    "kas.de",
    "kaad.de",
    "boell.de",
    "fes.de",
    "rosalux.de",
    "deutschlandstipendium.de",
    "stipendiumplus.de",
    "humboldt-foundation.de",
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
    "shiksha.com",
    "collegedunia.com",
    "leverageedu.com",
    "yocket.com",
    "savemyexams.com",
    "edvoy.com",
    "educations.com",
    "studyportals.com",
    "scholarshiproar.com",
    "opportunitiescorners.com",
    "brightscholarship.com",
    "globalscholarships.com",
    "scholarshipdesk.com",
    "scholarshipstimes.com",
    "scholarships.plus",
    "soft-consultants.com",
    "hrpakistan.com",
    "sefism.com",
    "applicationabroad.com",
    "scholarshiptab.com",
    "zorviamag.com",
    "mygermanuniversity.com",
    "studying-in-germany.org",
    "expatrio.com",
    "advance-africa.com",
    "foras.ps",
    "scholarbee.pk",
    "scholaroo.com",
    "wemakescholars.com",
    "scholars4dev.com",
    "oyaop.com",
    "scholarships360.org",
    "collegevine.com",
    "applyboard.com",
    "scholarbase.io",
    "icanstudent.com",
    "opportunitiesinfo.com",
    "scholarshipair.com",
    "globalstudyadvisor.com",
    "pakuni.org",
    "researchpedia.info",
    "acadanow.com",
    "ghanadmission.com",
    "google.com",
    "google.co.uk",
    "google.de",
    "bing.com",
    "instagram.com",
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

    # Reject foreign country US Embassy subdomains (e.g. bd.usembassy.gov, cr.usembassy.gov); allow pk.usembassy.gov.
    embassy_match = re.match(r"^([a-z]{2})\.usembassy\.gov$", host)
    if embassy_match and embassy_match.group(1) != "pk":
        return False
    # Official government & academic TLDs (.gov, .gov.uk, .ac.uk, .edu, .edu.pk, .go.jp, .gouv.fr, .europa.eu)
    if re.search(r"\.(gov|gouv|go|edu|ac)(\.[a-z]{2})?$|\.europa\.eu$", host):
        return True

    # Reject commercial/blog keyword domains that are not .gov/.edu/.ac
    if any(kw in host for kw in _NON_OFFICIAL_HOST_KEYWORDS):
        return False

    # Allow genuine European/Canadian university host patterns (e.g. uni-bonn.de, tu-berlin.de, tu.berlin, h-brs.de)
    if re.match(
        r"^(?:www\.)?(?:uni-|tu[-.]|fu-|hu-|hs-|fh-|h-|rwth-|univ-|universityof)[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:de|berlin|at|ch|nl|se|fr|it|es|ca|dk|no|fi)$",
        host,
    ):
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
        gl=country_to_gl(target_country),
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


def country_to_gl(target_country: str) -> str:
    """Map target country name to a Google/Serper lowercase gl country code."""
    key = (target_country or "").strip().lower()
    return _COUNTRY_GL_MAP.get(key, "pk")


class SerperError(RuntimeError):
    """Raised when Serper API fails."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class SerperQuotaExceededError(SerperError):
    """Raised when Serper API returns HTTP 429 (credits exhausted)."""


def _make_cache_key(query: str, gl: str) -> str:
    """Build deterministic cache key for (gl, query)."""
    raw = f"{gl.strip().lower()}::{query.strip().lower()}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _load_cached_entry(
    cache_key: str,
    *,
    cache_path: Path,
    now: float | None = None,
    max_age: float | None = CACHE_TTL_SECONDS,
) -> Any | None:
    """Return cached value if present and within max_age (or any saved age when max_age is None)."""
    with _CACHE_LOCK:
        if not cache_path.exists():
            return None
        try:
            data = json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:
            return None
        entry = data.get(cache_key)
        if not isinstance(entry, dict):
            return None
        ts = entry.get("ts")
        if not isinstance(ts, (int, float)):
            return None
        if max_age is not None:
            ref_now = time.time() if now is None else now
            if (ref_now - ts) >= max_age:
                return None
        return entry.get("value")


def _save_cached_entry(
    cache_key: str,
    value: Any,
    *,
    cache_path: Path,
    now: float | None = None,
) -> None:
    """Persist value to disk cache with timestamp, retaining recent entries up to 7 days for limit fallback."""
    ref_now = time.time() if now is None else now
    with _CACHE_LOCK:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            data = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}

        pruned = {
            k: v
            for k, v in data.items()
            if isinstance(v, dict)
            and isinstance(v.get("ts"), (int, float))
            and (ref_now - v["ts"]) < STALE_CACHE_RETENTION_SECONDS
        }
        pruned[cache_key] = {"ts": ref_now, "value": value}
        cache_path.write_text(json.dumps(pruned), encoding="utf-8")


def _has_official_non_course_results(results: list[dict[str, str]]) -> bool:
    """Return True if search results contain at least one verified official non-course URL."""
    return any(
        isinstance(item, dict)
        and is_official_scholarship_url(str(item.get("link") or ""))
        and not _is_non_scholarship_course_url(str(item.get("link") or ""))
        for item in results
    )


def _load_cached_results(
    cache_key: str,
    *,
    cache_path: Path | None = None,
    now: float | None = None,
) -> list[dict[str, str]] | None:
    """Return cached web results only if valid, < 24h old, and non-empty with official hits."""
    val = _load_cached_entry(cache_key, cache_path=cache_path or DEFAULT_CACHE_PATH, now=now)
    if not isinstance(val, list) or not _has_official_non_course_results(val):
        return None
    return val


def _save_cached_results(
    cache_key: str,
    results: list[dict[str, str]],
    *,
    cache_path: Path | None = None,
    now: float | None = None,
) -> None:
    """Persist Serper search results only when official non-course hits are present."""
    if not results or not _has_official_non_course_results(results):
        return
    _save_cached_entry(cache_key, results, cache_path=cache_path or DEFAULT_CACHE_PATH, now=now)


def _fetch_serper_results(
    query: str,
    *,
    gl: str = "pk",
    max_results: int = 10,
    timeout: int = 18,
) -> list[dict[str, str]]:
    """Query Google via Serper API (POST https://google.serper.dev/search)."""
    api_key = get_serper_api_key(required=False)
    if not api_key:
        raise SerperError("SERPER_API_KEY is not configured.")

    payload = json.dumps({"q": query, "gl": gl, "num": max_results}).encode("utf-8")
    req = urllib.request.Request(
        SERPER_API_URL,
        data=payload,
        headers={
            "X-API-KEY": api_key,
            "Content-Type": "application/json",
            "User-Agent": "ScholarshipFinderAI/1.0",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raise SerperQuotaExceededError(
                "Serper API HTTP 429: Search credits exhausted.",
                status_code=429,
            ) from exc
        raise SerperError(f"Serper API returned HTTP {exc.code}.", status_code=exc.code) from exc
    except urllib.error.URLError as exc:
        raise SerperError(f"Serper network error: {exc.reason}") from exc
    except Exception as exc:
        raise SerperError(f"Serper request failed: {type(exc).__name__}") from exc

    organic = body.get("organic") or []
    results: list[dict[str, str]] = []
    for item in organic[:max_results]:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        link = str(item.get("link") or "").strip()
        snippet = str(item.get("snippet") or "").strip()
        if title and link:
            results.append({"title": title, "link": link, "snippet": snippet})
    return results


def _fetch_ddgs_results(query: str, *, max_results: int = 8) -> list[dict[str, str]]:
    """Fetch web search snippets via DDGS backends, falling back to Bing RSS if needed."""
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


def fetch_web_results(
    query: str,
    *,
    gl: str = "pk",
    max_results: int = 10,
    meta: dict[str, Any] | None = None,
    cache_path: Path | None = None,
    use_cache: bool = True,
) -> list[dict[str, str]]:
    """Search Google via Serper (24h cached), falling back cleanly to DDGS on failure or HTTP 429."""
    cache_key = _make_cache_key(query, gl)
    if use_cache:
        cached = _load_cached_results(cache_key, cache_path=cache_path)
        if cached is not None:
            if meta is not None:
                meta.setdefault("search_provider", "serper (cached)")
                meta["cache_hit"] = True
                meta["cache_hits"] = meta.get("cache_hits", 0) + 1
            return cached[:max_results]

    try:
        if meta is not None:
            meta["serper_credits_used"] = meta.get("serper_credits_used", 0) + 1
        serper_hits = _fetch_serper_results(query, gl=gl, max_results=max_results)
        if serper_hits:
            if use_cache:
                _save_cached_results(cache_key, serper_hits, cache_path=cache_path)
            if meta is not None:
                meta["search_provider"] = "serper"
                meta["cache_hit"] = False
            return serper_hits
        logger.warning("Serper returned 0 organic results; falling back to DDGS.")
    except SerperQuotaExceededError:
        logger.warning("Serper API quota exhausted (HTTP 429); falling back to DDGS.")
        if meta is not None:
            meta["serper_quota_exceeded"] = True
            meta["search_warning"] = (
                "Google Search (Serper) credits are exhausted (HTTP 429). "
                "Switched automatically to backup web search (DuckDuckGo/Bing); results may be limited."
            )
    except SerperError as exc:
        logger.warning("Serper unavailable (%s); falling back to DDGS.", exc)

    if meta is not None:
        meta["search_provider"] = "ddgs"
    return _fetch_ddgs_results(query, max_results=max_results)


_IGNORED_HEADING_TITLES = {"instagram", "facebook", "twitter", "x", "youtube", "linkedin", "menu", "search"}


def _clean_html_fragment(fragment: str) -> str:
    """Strip HTML tags and decode entities into single-line plain text."""
    text = re.sub(r"<[^>]+>", " ", fragment)
    return re.sub(r"\s+", " ", html_lib.unescape(text)).strip()


def _parse_html_page(raw_html: str) -> tuple[str, str, str]:
    """Extract (title, h1, body_text) from raw HTML cleanly."""
    title_match = re.search(r"<title[^>]*>(.*?)</title>", raw_html, re.I | re.S)
    title = _clean_html_fragment(title_match.group(1)) if title_match else ""
    if title.lower() in _IGNORED_HEADING_TITLES:
        title = ""

    h1 = ""
    for match in re.finditer(r"<h1[^>]*>(.*?)</h1>", raw_html, re.I | re.S):
        candidate = _clean_html_fragment(match.group(1))
        if candidate and candidate.lower() not in _IGNORED_HEADING_TITLES and len(candidate) >= 4:
            h1 = candidate
            break

    stripped = re.sub(
        r"<(script|style|noscript|svg|nav|footer)[^>]*>.*?</\1>",
        " ",
        raw_html,
        flags=re.I | re.S,
    )
    body_text = _clean_html_fragment(stripped)
    return title, h1, body_text[:14000]


def _fetch_page_direct(
    url: str,
    *,
    timeout: int = 18,
    retries: int = 2,
) -> tuple[str, str, str] | None:
    """Fetch HTML directly with a browser User-Agent, 18s timeout, and up to 2 retries."""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Cache-Control": "no-cache",
    }

    total_attempts = max(1, retries + 1)
    for attempt in range(1, total_attempts + 1):
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = getattr(resp, "status", 200)
                if status >= 400:
                    logger.warning(
                        "Direct fetch HTTP %s for %s (attempt %d/%d)",
                        status,
                        url,
                        attempt,
                        total_attempts,
                    )
                    if attempt < total_attempts:
                        time.sleep(0.6)
                        continue
                    return None
                raw_html = resp.read(350_000).decode("utf-8", errors="ignore")
        except Exception as exc:
            logger.warning(
                "Direct fetch failed for %s (attempt %d/%d): %s",
                url,
                attempt,
                total_attempts,
                exc,
            )
            if attempt < total_attempts:
                time.sleep(0.6)
                continue
            return None

        title, h1, text = _parse_html_page(raw_html)
        if len(text) < 150:
            logger.warning(
                "Direct fetch returned insufficient content (%d chars) for %s (attempt %d/%d)",
                len(text),
                url,
                attempt,
                total_attempts,
            )
            if attempt < total_attempts:
                time.sleep(0.6)
                continue
            return None
        return title, h1, text

    return None


def _fetch_page_serper_scrape(url: str, *, timeout: int = 15) -> tuple[str, str, str] | None:
    """Fallback page scrape via Serper Scrape API (POST https://scrape.serper.dev)."""
    api_key = get_serper_api_key(required=False)
    if not api_key:
        return None
    req = urllib.request.Request(
        SERPER_SCRAPE_URL,
        data=json.dumps({"url": url}).encode("utf-8"),
        headers={
            "X-API-KEY": api_key,
            "Content-Type": "application/json",
            "User-Agent": "ScholarshipFinderAI/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raise SerperQuotaExceededError("Serper scrape HTTP 429", status_code=429) from exc
        return None
    except Exception:
        return None

    text = re.sub(r"\s+", " ", str(body.get("text") or "")).strip()[:14000]
    if len(text) < 150:
        return None

    metadata = body.get("metadata") or {}
    raw_title = html_lib.unescape(str(metadata.get("title") or "").strip())
    title = "" if raw_title.lower() in _IGNORED_HEADING_TITLES else raw_title
    first_line = next(
        (
            html_lib.unescape(line.strip(" #-*"))
            for line in str(body.get("text") or "").splitlines()
            if len(line.strip()) >= 6 and line.strip().lower() not in _IGNORED_HEADING_TITLES
        ),
        "",
    )
    h1 = first_line[:140]
    if not title:
        title = h1
    return title, h1, text


def fetch_page_content(
    url: str,
    *,
    meta: dict[str, Any] | None = None,
    page_cache_path: Path | None = None,
    use_cache: bool = True,
    allow_serper_scrape: bool = True,
) -> dict[str, str] | None:
    """Fetch full official page text (24h cached). Returns None if page cannot be fetched."""
    cache_key = _make_cache_key(url, "page")
    cache_file = page_cache_path or DEFAULT_PAGE_CACHE_PATH
    if use_cache:
        cached = _load_cached_entry(cache_key, cache_path=cache_file)
        if isinstance(cached, dict) and len(str(cached.get("text") or "")) >= 150:
            if meta is not None:
                meta["page_cache_hits"] = meta.get("page_cache_hits", 0) + 1
            return cached

    parsed = _fetch_page_direct(url)
    method = "direct"

    if parsed is None and allow_serper_scrape:
        try:
            if meta is not None:
                meta["serper_credits_used"] = meta.get("serper_credits_used", 0) + 1
            parsed = _fetch_page_serper_scrape(url)
            method = "serper_scrape"
        except SerperQuotaExceededError:
            logger.warning("Serper scrape HTTP 429 for %s", url)
            if meta is not None:
                meta["serper_quota_exceeded"] = True
                meta["search_warning"] = (
                    "Google Search (Serper) credits are exhausted (HTTP 429). "
                    "Switched automatically to backup web search/fetching; results may be limited."
                )
            parsed = None
        except Exception as exc:
            logger.warning("Serper scrape failed for %s: %s", url, exc)
            parsed = None

    if parsed is None:
        logger.warning("Official page unavailable after direct and scrape fallbacks: %s", url)
        return None

    title, h1, text = parsed
    page_data = {
        "url": url,
        "title": title or h1,
        "h1": h1 or title,
        "text": text,
        "last_verified": date.today().isoformat(),
        "fetch_method": method,
    }
    if use_cache:
        _save_cached_entry(cache_key, page_data, cache_path=cache_file)
    return page_data


def fetch_pages_batch(
    urls: list[str],
    *,
    meta: dict[str, Any] | None = None,
    page_cache_path: Path | None = None,
    use_cache: bool = True,
    max_pages: int = 8,
) -> list[dict[str, str]]:
    """Concurrently fetch official scholarship pages, dropping any URL that fails to load."""
    targets = urls[:max_pages]
    if not targets:
        return []

    def _worker(target_url: str) -> tuple[dict[str, str] | None, dict[str, Any]]:
        worker_meta: dict[str, Any] = {}
        page = fetch_page_content(
            target_url,
            meta=worker_meta,
            page_cache_path=page_cache_path,
            use_cache=use_cache,
        )
        return page, worker_meta

    with ThreadPoolExecutor(max_workers=5) as executor:
        results_with_meta = list(executor.map(_worker, targets))

    pages: list[dict[str, str]] = []
    for page, worker_meta in results_with_meta:
        if meta is not None:
            meta["serper_credits_used"] = meta.get("serper_credits_used", 0) + worker_meta.get(
                "serper_credits_used", 0
            )
            meta["page_cache_hits"] = meta.get("page_cache_hits", 0) + worker_meta.get(
                "page_cache_hits", 0
            )
            if worker_meta.get("serper_quota_exceeded"):
                meta["serper_quota_exceeded"] = True
            if worker_meta.get("search_warning") and not meta.get("search_warning"):
                meta["search_warning"] = worker_meta["search_warning"]
        if page is not None:
            pages.append(page)
    return pages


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


_COUNTRY_GOVT_QUERY_HINTS: dict[str, str] = {
    "germany": "DAAD",
    "united kingdom": "Chevening OR Commonwealth",
    "uk": "Chevening OR Commonwealth",
    "usa": "Fulbright OR USEFP",
    "united states": "Fulbright OR USEFP",
    "turkey": "Turkiye Burslari",
    "turkiye": "Turkiye Burslari",
    "china": "CSC Chinese Government",
    "japan": "MEXT",
    "hungary": "Stipendium Hungaricum",
    "australia": "Australia Awards",
    "canada": "EduCanada OR Vanier",
    "south korea": "GKS Global Korea",
    "korea": "GKS Global Korea",
    "malaysia": "Malaysia International Scholarship",
    "saudi arabia": "Study in Saudi Arabia",
}

_CS_ALIASES: set[str] = {
    "cs",
    "c.s.",
    "comp sci",
    "computer",
    "computer science",
    "computing",
    "informatics",
    "software",
    "software engineering",
    "information technology",
    "it",
}


_FIELD_CANONICAL_MAP: dict[str, str] = {
    "cs": "Computer Science",
    "c.s.": "Computer Science",
    "comp sci": "Computer Science",
    "computer": "Computer Science",
    "computers": "Computer Science",
    "computer science": "Computer Science",
    "it": "Information Technology",
    "information technology": "Information Technology",
    "ai": "Artificial Intelligence",
    "ml": "Artificial Intelligence",
    "artificial intelligence": "Artificial Intelligence",
    "se": "Software Engineering",
    "software": "Software Engineering",
    "software engineering": "Software Engineering",
    "ds": "Data Science",
    "data science": "Data Science",
}


def canonicalize_field_of_study(field_of_study: str) -> str:
    """Normalize shorthand/alias field names so equivalent queries yield identical results."""
    cleaned = re.sub(r"\s+", " ", (field_of_study or "").strip())
    return _FIELD_CANONICAL_MAP.get(cleaned.lower(), cleaned)


_COUNTRY_CANONICAL_MAP: dict[str, str] = {
    "uk": "United Kingdom",
    "u.k.": "United Kingdom",
    "britain": "United Kingdom",
    "great britain": "United Kingdom",
    "united kingdom": "United Kingdom",
    "usa": "United States",
    "u.s.": "United States",
    "u.s.a.": "United States",
    "united states": "United States",
    "united states of america": "United States",
    "turkiye": "Turkey",
    "türkiye": "Turkey",
    "turkey": "Turkey",
    "germany": "Germany",
    "china": "China",
    "japan": "Japan",
    "canada": "Canada",
    "australia": "Australia",
    "hungary": "Hungary",
    "south korea": "South Korea",
    "korea": "South Korea",
    "malaysia": "Malaysia",
    "saudi arabia": "Saudi Arabia",
}


def canonicalize_country(target_country: str) -> str:
    """Normalize country aliases/casing so 'UK' and 'United Kingdom' yield identical results."""
    cleaned = re.sub(r"\s+", " ", (target_country or "").strip())
    return _COUNTRY_CANONICAL_MAP.get(cleaned.lower(), cleaned)


def _normalize_primary_field(field_of_study: str) -> str:
    """Normalize shorthand field names like 'CS' or 'Computer' into a clear query phrase."""
    return canonicalize_field_of_study(field_of_study)


def _expand_field_query_alias(field_of_study: str) -> str:
    """Expand common field aliases into an OR-clause for the first search query."""
    cleaned = re.sub(r"\s+", " ", (field_of_study or "").strip())
    lowered = cleaned.lower()
    if " or " in lowered:
        return cleaned
    if lowered in _CS_ALIASES:
        return "Computer Science OR informatics OR software OR IT OR STEM OR engineering"
    if lowered in {"ai", "ml", "artificial intelligence", "machine learning", "data science"}:
        return "Data Science OR Artificial Intelligence OR Computer Science OR informatics OR STEM"
    return cleaned


_COUNTRY_OFFICIAL_SITE_FILTERS: dict[str, str] = {
    "united kingdom": "(site:ac.uk OR site:gov.uk OR site:chevening.org OR site:britishcouncil.org)",
    "uk": "(site:ac.uk OR site:gov.uk OR site:chevening.org OR site:britishcouncil.org)",
    "united states": "(site:edu OR site:usefp.org OR site:state.gov)",
    "usa": "(site:edu OR site:usefp.org OR site:state.gov)",
    "germany": "(site:daad.de OR site:daad.pk OR site:kas.de OR site:tum.de OR site:tu-berlin.de)",
    "turkey": "(site:gov.tr OR site:edu.tr)",
    "canada": "(site:utoronto.ca OR site:ubc.ca OR site:mcgill.ca OR site:educanada.ca OR site:uwaterloo.ca)",
    "australia": "(site:edu.au OR site:gov.au)",
}


def _get_country_govt_hint(country: str, degree_level: str = "MS") -> str:
    """Return a flagship government/national scholarship keyword for the target country."""
    cleaned = re.sub(r"\s+", " ", (country or "").strip())
    if cleaned.lower() in {"united states", "usa"} and (degree_level or "").upper() == "BS":
        return "(USEFP OR EducationUSA OR \"Global UGRAD\")"
    return _COUNTRY_GOVT_QUERY_HINTS.get(cleaned.lower(), f"{cleaned} government")


def build_search_queries(
    params: ScholarshipSearchQuery,
    *,
    allow_any_field: bool = False,
) -> list[str]:
    """Build 4 distinct queries (including official academic/gov site filter) for wide official coverage."""
    year = date.today().year
    degree_phrase = format_degree_for_search(params.degree_level)
    country = canonicalize_country(params.target_country.strip())
    uni = params.university.strip()
    govt_hint = _get_country_govt_hint(country, params.degree_level)
    site_filter = _COUNTRY_OFFICIAL_SITE_FILTERS.get(
        country.lower(),
        "(site:edu OR site:gov OR site:ac)",
    )

    if allow_any_field:
        queries = [
            f"{degree_phrase} scholarship in {country} for Pakistani students international students {year} {year + 1}",
            f"fully funded {degree_phrase} scholarship {country} international students {year} {year + 1}",
            f"{site_filter} {degree_phrase} (scholarship OR funding) {country} international",
        ]
        if uni:
            queries.append(f'"{uni}" {degree_phrase} scholarship {country} international students')
        else:
            queries.append(f"{govt_hint} {degree_phrase} scholarship {country} international")
        return queries

    field_alias = _expand_field_query_alias(params.field_of_study)
    field_plain = _normalize_primary_field(params.field_of_study)
    queries = [
        f"{field_alias} {degree_phrase} scholarship {country} Pakistani students",
        f"fully funded {field_plain} {degree_phrase} scholarship {country} international students {year} {year + 1}",
        f"{site_filter} {field_plain} {degree_phrase} (scholarship OR scholarships OR funding) international",
    ]
    if uni:
        queries.append(f'"{uni}" {degree_phrase} {field_plain} scholarship {country} international students')
    else:
        queries.append(f"{govt_hint} {degree_phrase} scholarship {field_plain} {country} international")
    return queries


def _is_non_scholarship_course_url(url: str) -> bool:
    """Return True for pure degree-course or outbound study-abroad URLs that are not inbound scholarships."""
    url_lower = (url or "").lower()
    if any(seg in url_lower for seg in ("/studienangebote/", "/degree-programmes/", "/study-programmes/", "/course-finder/", "/study-abroad-scholarships/")):
        return True
    scholarship_words = ("scholarship", "funding", "bursary", "studentship", "fellowship", "financial-aid")
    if any(seg in url_lower for seg in ("/courses/", "/course/", "/programmes/", "/masters-degrees/", "/postgraduate-taught/", "/postgraduate-courses/")):
        if not any(word in url_lower for word in scholarship_words):
            return True
    return False


_KEEP_IDENTITY_PARAMS: set[str] = {"detail", "id", "program_id", "award_id", "scholarship_id"}


def canonical_dedupe_url(url: str) -> str:
    """Normalize URL by removing scheme, www., tracking query params, #fragment, and trailing slash."""
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parts = urllib.parse.urlsplit(raw)
    except Exception:
        return raw.rstrip("/").lower()

    host = (parts.netloc or "").split(":", 1)[0].lower().strip(".")
    if host.startswith("www."):
        host = host[4:]
    path = (parts.path or "").rstrip("/")

    # Keep only record-identifying query params (e.g. DAAD ?detail=57742130); strip tracking/navigation queries.
    identity_pairs = [
        (k, v.rstrip("/"))
        for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=False)
        if k.lower() in _KEEP_IDENTITY_PARAMS and v.rstrip("/")
    ]
    query_str = f"?{urllib.parse.urlencode(identity_pairs)}" if identity_pairs else ""
    return f"{host}{path}{query_str}"


def _extract_domain(url: str) -> str:
    """Return lowercase hostname (without www.) for reporting and UI traces."""
    try:
        host = urllib.parse.urlsplit((url or "").strip()).netloc.split(":", 1)[0].lower()
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


def _gather_web_results(
    params: ScholarshipSearchQuery,
    *,
    allow_any_field: bool = False,
    meta: dict[str, Any] | None = None,
    url_trace: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, str]]:
    """Run 4 focused queries, keep deduplicated official URLs, and log rejection reasons."""
    queries = build_search_queries(params, allow_any_field=allow_any_field)
    gl = country_to_gl(params.target_country)

    seen_links: set[str] = set()
    combined: list[dict[str, str]] = []
    for q in queries:
        for entry in fetch_web_results(q, gl=gl, max_results=10, meta=meta):
            raw_link = str(entry.get("link") or "").strip()
            if not raw_link:
                continue
            dedupe_key = canonical_dedupe_url(raw_link)
            if not is_official_scholarship_url(raw_link):
                if url_trace is not None and dedupe_key not in url_trace:
                    url_trace[dedupe_key] = {
                        "url": raw_link,
                        "domain": _extract_domain(raw_link),
                        "fetched": False,
                        "status": "rejected",
                        "reason": "Non-official or blocked domain",
                    }
                continue
            if _is_non_scholarship_course_url(raw_link):
                if url_trace is not None and dedupe_key not in url_trace:
                    url_trace[dedupe_key] = {
                        "url": raw_link,
                        "domain": _extract_domain(raw_link),
                        "fetched": False,
                        "status": "rejected",
                        "reason": "Degree course listing (not a scholarship)",
                    }
                continue
            if dedupe_key and dedupe_key not in seen_links:
                seen_links.add(dedupe_key)
                combined.append(entry)
    return combined[:18]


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


_EXCLUSION_PATTERNS: tuple[str, ...] = (
    "sub-saharan africa",
    "african citizens only",
    "african nationals only",
    "nationals of african countries",
    "citizens of africa",
    "exclusively for african",
    "africa only",
    "uk home students only",
    "home fee status only",
    "eu/eea citizens only",
    "eu nationals only",
    "us citizens only",
    "indian citizens only",
    "indian nationals only",
    "asean nationals only",
    "latin american citizens only",
)


def _is_pakistan_excluded(item: dict[str, Any], page_text: str = "") -> bool:
    """Return True if the scholarship is explicitly restricted to a non-Pakistan region/nationality."""
    if item.get("eligible_for_pakistan") is False:
        return True

    combined = f"{item.get('name', '')} {item.get('eligibility', '')} {page_text}".lower()
    if "pakistan" in combined and "not eligible" not in combined and "excludes pakistan" not in combined:
        # Page explicitly mentions Pakistan positively, unless a negative clause exists.
        pass

    elig_lower = f"{item.get('name', '')} {item.get('eligibility', '')}".lower()
    if "pakistan is not eligible" in combined or "not open to pakistani" in combined:
        return True

    if any(pat in elig_lower for pat in _EXCLUSION_PATTERNS):
        return True

    # Regional restriction in page text when Pakistan is not mentioned as eligible.
    if "pakistan" not in combined and any(pat in page_text.lower() for pat in _EXCLUSION_PATTERNS):
        return True

    # Mastercard Foundation Scholars Program is specifically for African students.
    if "mastercard foundation" in combined and "africa" in combined and "pakistan" not in combined:
        return True

    # Fulbright U.S. Student Program is for U.S. citizens studying abroad, NOT Pakistani students going to the US.
    if "fulbright u.s. student program" in elig_lower or "fulbright us student program" in elig_lower:
        return True
    if "/study-abroad-scholarships/" in (item.get("official_url", "") or "").lower() and "u.s. citizen" in combined:
        return True

    return False


_FIELD_SYNONYMS: dict[str, tuple[str, ...]] = {
    "computer": (
        "computer science",
        "computing",
        "informatics",
        "software engineering",
        "information technology",
        "data science",
        "artificial intelligence",
        "machine learning",
        "cybersecurity",
        "stem",
        "natural sciences and engineering",
    ),
    "software": (
        "software engineering",
        "computer science",
        "computing",
        "informatics",
        "information technology",
        "stem",
    ),
    "data": (
        "data science",
        "artificial intelligence",
        "machine learning",
        "computer science",
        "informatics",
        "analytics",
        "stem",
    ),
    "ai": (
        "artificial intelligence",
        "machine learning",
        "data science",
        "computer science",
        "informatics",
        "stem",
    ),
    "engineering": (
        "engineering",
        "stem",
        "technology",
        "applied sciences",
        "computer science",
        "informatics",
    ),
    "mechanical": ("mechanical engineering", "engineering", "stem", "technology"),
    "electrical": ("electrical engineering", "electronics", "engineering", "stem", "technology"),
    "civil": ("civil engineering", "engineering", "structural engineering", "stem"),
    "business": ("business", "economics", "finance", "accounting", "management", "mba", "commerce"),
    "economics": ("economics", "finance", "business", "development studies", "public policy"),
    "finance": ("finance", "accounting", "economics", "business", "management"),
    "medicine": ("medicine", "medical", "public health", "health sciences", "biomedical", "life sciences", "biology"),
    "biology": ("biology", "biotechnology", "biomedical", "life sciences", "health sciences", "stem"),
    "chemistry": ("chemistry", "chemical engineering", "natural sciences", "stem"),
    "physics": ("physics", "mathematics", "natural sciences", "stem"),
    "mathematics": ("mathematics", "statistics", "data science", "computer science", "stem"),
    "law": ("law", "legal studies", "llm", "international law", "human rights"),
}

_ALL_DISCIPLINE_MARKERS: tuple[str, ...] = (
    "all academic disciplines",
    "all disciplines",
    "all fields",
    "all subject areas",
    "all subjects",
    "any discipline",
    "any field",
    "any subject",
    "all areas of study",
    "open to all fields",
)

_SPECIALTY_EXCLUSIONS: tuple[str, ...] = (
    "music",
    "fine art",
    "fine arts",
    "performing arts",
    "visual communication",
    "film",
    "architecture",
    "public policy and good governance",
    "helmut-schmidt",
    "helmut schmidt",
    "theology",
    "divinity",
    "dentistry",
    "veterinary",
    "nursing",
    "journalism",
    "fashion design",
    "graphic design",
)

_GENERIC_FIELD_STOPWORDS: set[str] = {
    "and",
    "for",
    "from",
    "general",
    "in",
    "of",
    "or",
    "science",
    "sciences",
    "studies",
    "study",
    "the",
    "with",
}

# Ordered by extraction priority: exact documents list & eligibility must never be cut off.
_PRIORITY_SECTION_SPECS: tuple[tuple[re.Pattern[str], int, int], ...] = (
    (
        re.compile(
            r"\b(?:documents to be submitted(?:\s+to\s+the\s+daad\s+portal)?|required documents)\b",
            re.I,
        ),
        920,
        1,
    ),
    (
        re.compile(
            r"\b(?:please include your academic transcripts|upload the application documents)\b",
            re.I,
        ),
        480,
        1,
    ),
    (
        re.compile(
            r"\b(?:who can apply\??|what are the requirements|mandatory requirements|eligible applicants|which nationalities are eligible|international scholarship program is primarily aimed|what requirements must be met)\b",
            re.I,
        ),
        520,
        2,
    ),
    (
        re.compile(
            r"\b(?:deadline:\s*[a-z0-9]|application deadline|closing date|application period)\b",
            re.I,
        ),
        340,
        1,
    ),
    (
        re.compile(
            r"\b(?:financial support|value\s*\*|monthly scholarship|scholarship provides|what can be funded\??)\b",
            re.I,
        ),
        320,
        1,
    ),
)

_LEADING_BOILERPLATE_RE = re.compile(
    r"^(?:.*?\b(?:reject accept imprint privacy policy|hide cookie message|skip to main content|skip to content|breadcrumb)\b[^.?!]{0,80})",
    re.I,
)


def _strip_leading_boilerplate(normalized: str) -> str:
    """Trim common cookie-consent and navigation menu headers at the start of scraped pages."""
    trimmed = _LEADING_BOILERPLATE_RE.sub("", normalized, count=1).strip()
    return trimmed if len(trimmed) >= 300 else normalized


def _extract_relevant_page_excerpt(page_text: str, max_chars: int = 2300) -> str:
    """Return a concise excerpt prioritizing overview, eligibility, required documents, and deadlines."""
    normalized = _strip_leading_boilerplate(re.sub(r"\s+", " ", (page_text or "")).strip())
    if len(normalized) <= max_chars:
        return normalized

    candidate_windows: list[tuple[int, int]] = [(0, 420)]
    budget_used = 420

    for pattern, span_len, max_hits in _PRIORITY_SECTION_SPECS:
        if budget_used >= max_chars:
            break
        later_matches = [m for m in pattern.finditer(normalized) if m.start() >= 420]
        chosen = later_matches if later_matches else list(pattern.finditer(normalized))[:1]
        picked_positions: list[int] = []
        for match in chosen:
            if any(abs(match.start() - prev) < 850 for prev in picked_positions):
                continue
            picked_positions.append(match.start())
            start = max(0, match.start() - 15)
            end = min(len(normalized), match.start() + span_len)
            candidate_windows.append((start, end))
            budget_used += (end - start) + 5
            if len(picked_positions) >= max_hits or budget_used >= max_chars:
                break

    # If few section markers matched (e.g. directory/overview tables), expand opening slice up to 1600 chars.
    if len(candidate_windows) == 1:
        candidate_windows[0] = (0, min(len(normalized), min(max_chars, 1800)))

    # Sort selected priority windows back into natural document order and merge overlaps.
    candidate_windows.sort()
    merged: list[tuple[int, int]] = []
    for start, end in candidate_windows:
        if not merged or start > merged[-1][1] + 40:
            merged.append((start, end))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))

    parts: list[str] = []
    total = 0
    for start, end in merged:
        snippet = normalized[start:end].strip()
        if not snippet:
            continue
        sep = "\n...\n" if parts else ""
        remaining = max_chars - total - len(sep)
        if remaining <= 60:
            break
        if len(snippet) > remaining:
            snippet = snippet[:remaining].rsplit(" ", 1)[0]
        parts.append(snippet)
        total += len(sep) + len(snippet)
    return "\n...\n".join(parts)


_SHORT_FIELD_TOKENS: set[str] = {"cs", "ai", "ml", "it", "se"}


def _expand_field_terms(field_of_study: str) -> list[str]:
    """Expand a field name into exact phrases and related discipline keywords."""
    field_lower = re.sub(r"\s+", " ", (field_of_study or "").strip().lower())
    if not field_lower or field_lower in {"all", "any", "general"}:
        return []

    terms: list[str] = [field_lower]
    raw_tokens = re.findall(r"[a-z0-9]+", field_lower)
    tokens = [
        t
        for t in raw_tokens
        if (len(t) >= 3 or t in _SHORT_FIELD_TOKENS) and t not in _GENERIC_FIELD_STOPWORDS
    ]
    for token in tokens:
        if token not in terms:
            terms.append(token)
        mapped = {
            "cs": "computer",
            "it": "computer",
            "se": "software",
            "ml": "ai",
        }.get(token, token)
        for syn in _FIELD_SYNONYMS.get(mapped, ()):
            if syn not in terms:
                terms.append(syn)
    if any(alias in field_lower for alias in ("computer science", "computer", "informatics")) or "cs" in tokens:
        for syn in (
            "computer science",
            "computer",
            "computing",
            "informatics",
            "software",
            "engineering",
            "stem",
            "it",
        ):
            if syn not in terms:
                terms.append(syn)
    return terms


def _contains_keyword(text: str, keyword: str) -> bool:
    """Match a keyword with word boundaries to avoid false substring hits."""
    if not keyword or not text:
        return False
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(keyword)}(?![a-z0-9])", text))


def is_field_relevant(
    field_of_study: str,
    item: dict[str, Any],
    page: dict[str, str],
    *,
    allow_any_field: bool = False,
) -> bool:
    """Return True only if the scholarship matches the requested field or accepts all disciplines."""
    terms = _expand_field_terms(field_of_study)
    if not terms or allow_any_field:
        return True

    item_header = f"{item.get('name', '')} {item.get('eligibility', '')}".lower()
    page_header = f"{page.get('h1', '')} {page.get('title', '')}".lower()
    subject_text = f"{item_header} {page_header}"
    full_text = f"{subject_text} {page.get('text', '')}".lower()

    # Reject explicit unrelated domain programmes (e.g. Music, Fine Art, Architecture for CS).
    for excluded in _SPECIALTY_EXCLUSIONS:
        if any(_contains_keyword(excluded, t) or _contains_keyword(t, excluded) for t in terms):
            continue
        # Only reject if the card itself or the dedicated page header specifies that unrelated field.
        if _contains_keyword(item_header, excluded) or _contains_keyword(page_header, excluded):
            return False

    # Accept programmes explicitly open to all disciplines/fields.
    if any(marker in subject_text for marker in _ALL_DISCIPLINE_MARKERS):
        return True

    # Accept if any target-field keyword appears in title/eligibility/page headers.
    if any(_contains_keyword(subject_text, term) for term in terms):
        return True

    # For specific programme pages, also allow strong matches in page body text.
    if any(_contains_keyword(full_text, term) for term in terms):
        return True

    # Allow general all-disciplines mention in body only when card itself is not a niche subject.
    if any(marker in full_text for marker in _ALL_DISCIPLINE_MARKERS):
        return True

    # Official general/university-wide scholarships for Pakistani or international students
    # (when not restricted to an unrelated niche discipline above) should still be shown.
    scholarship_header_markers = ("scholarship", "scholarships", "funding", "financial aid", "bursary", "fellowship")
    general_intl_markers = (
        "pakistan",
        "international students",
        "overseas students",
        "developing countries",
        "commonwealth",
    )
    if any(m in page_header or m in item_header for m in scholarship_header_markers) and any(
        g in full_text for g in general_intl_markers
    ):
        return True

    return False


def _is_non_scholarship_course_page(page: dict[str, str]) -> bool:
    """Return True for degree programme directory pages that are not scholarship/funding offers."""
    url_lower = (page.get("url") or "").lower()
    header_lower = f"{page.get('h1', '')} {page.get('title', '')}".lower()
    scholarship_words = ("scholarship", "stipend", "fellowship", "grant", "bursary", "funding", "award")
    course_directory_paths = ("/studienangebote/", "/degree-programmes/", "/study-programmes/", "/course-finder/")
    if any(seg in url_lower for seg in course_directory_paths):
        if not any(word in header_lower for word in scholarship_words):
            return True
    return False


def check_eligibility_match(
    params: ScholarshipSearchQuery,
    item: dict[str, Any],
    page: dict[str, str],
) -> bool:
    """Return True only when real eligibility text was extracted and matches degree + Pakistan."""
    eligibility = str(item.get("eligibility") or "").strip()
    if not eligibility or eligibility == MISSING_INFO_TEXT or len(eligibility) < 15:
        return False

    elig_and_title = f"{item.get('name', '')} {eligibility} {page.get('h1', '')}".lower()
    page_text_lower = (page.get("text") or "").lower()
    combined = f"{elig_and_title} {page_text_lower}"

    degree = (params.degree_level or "").upper()
    if degree == "BS":
        positive_deg = ("undergraduate", "bachelor", "b.s.", "bsc", "first degree", "all degree")
        conflicting_deg = ("master's only", "masters only", "phd only", "doctoral only", "postdoctoral only")
    elif degree == "PHD":
        positive_deg = ("phd", "doctoral", "doctorate", "dphil", "research", "postgraduate", "all degree")
        conflicting_deg = ("undergraduate only", "bachelor only", "master's only", "masters only")
    else:  # MS
        positive_deg = ("master", "masters", "master's", "postgraduate", "graduate", "msc", "m.s.", "mphil", "all degree")
        conflicting_deg = ("undergraduate only", "bachelor only", "phd only", "doctoral only", "postdoctoral only")

    if any(c in elig_and_title for c in conflicting_deg):
        return False
    if not any(_contains_keyword(combined, p) for p in positive_deg):
        return False

    # Confirm Pakistan or open international eligibility is stated in extracted text or page.
    pakistan_markers = (
        "pakistan",
        "developing countries",
        "developing and emerging countries",
        "eligible countries",
        "international students",
        "foreign graduates",
        "foreign applicants",
        "all nationalities",
        "global south",
        "dac list",
        "commonwealth",
    )
    return any(marker in combined for marker in pakistan_markers)


def _is_degree_level_incompatible(
    degree_level: str,
    item: dict[str, Any],
    page: dict[str, str],
) -> bool:
    """Return True if a programme explicitly targets only a different degree level (e.g. PhD-only when searching MS)."""
    degree = (degree_level or "").upper()
    header = f"{item.get('name', '')} {item.get('eligibility', '')} {page.get('h1', '')}".lower()
    if degree == "BS":
        if any(p in header for p in ("phd only", "doctoral only", "master's only", "masters only", "postdoctoral")):
            return True
    elif degree == "MS":
        if any(p in header for p in ("phd only", "doctoral only", "postdoctoral only", "phd scholarships")):
            if not any(m in header for m in ("master", "masters", "master's", "postgraduate")):
                return True
    elif degree == "PHD":
        if any(p in header for p in ("undergraduate only", "bachelor only", "master's only", "masters only")):
            return True
    return False


def _canonical_card_name(name: str) -> str:
    """Produce a normalized comparison key for deduplicating scholarship cards."""
    cleaned = re.sub(r"\s*[|\-–:]\s*(daad|chevening|usefp|hec|gov\.uk|scholarship database).*$", "", name.lower())
    cleaned = re.sub(r"[^a-z0-9\s]", " ", cleaned)
    words = [w for w in cleaned.split() if w not in {"scholarship", "scholarships", "programme", "program", "for", "the", "in"}]
    return " ".join(words)


def _merge_two_cards(primary: dict[str, Any], secondary: dict[str, Any]) -> dict[str, Any]:
    """Merge two cards for the same programme or source page, keeping richest verified details."""
    merged = dict(primary)
    # Prefer specific programme page URL over general listing URL.
    if primary.get("is_listing_page") and not secondary.get("is_listing_page"):
        merged["official_url"] = secondary["official_url"]
        merged["source_url"] = secondary.get("source_url", secondary["official_url"])
        merged["is_listing_page"] = False
        if len(str(secondary.get("name") or "")) >= 6:
            merged["name"] = secondary["name"]

    p_elig = str(merged.get("eligibility") or "")
    s_elig = str(secondary.get("eligibility") or "")
    if (not p_elig or p_elig == MISSING_INFO_TEXT) and s_elig and s_elig != MISSING_INFO_TEXT:
        merged["eligibility"] = s_elig
    elif s_elig and s_elig != MISSING_INFO_TEXT and s_elig.lower() not in p_elig.lower():
        if len(p_elig) < len(s_elig):
            merged["eligibility"] = s_elig

    docs: list[str] = []
    for source_docs in (merged.get("required_documents") or [], secondary.get("required_documents") or []):
        for doc in source_docs:
            doc_str = str(doc).strip()
            if doc_str and doc_str != MISSING_INFO_TEXT and doc_str not in docs:
                docs.append(doc_str)
    merged["required_documents"] = docs or [MISSING_INFO_TEXT]

    if not merged.get("deadline_iso") and secondary.get("deadline_iso"):
        for key in (
            "deadline",
            "deadline_iso",
            "days_remaining",
            "urgency_status",
            "is_urgent",
            "is_closing_soon",
            "is_expired",
        ):
            if key in secondary:
                merged[key] = secondary[key]

    merged["eligibility_match"] = bool(merged.get("eligibility_match")) or bool(secondary.get("eligibility_match"))
    return merged


def extract_source_snippet(page_text: str, *, max_chars: int = 380) -> str:
    """Extract a clean verbatim excerpt from fetched page text as verifiable card proof."""
    cleaned = _strip_leading_boilerplate(re.sub(r"\s+", " ", (page_text or "")).strip())
    if not cleaned:
        return ""
    # Prefer starting near funding/eligibility description rather than breadcrumb/header noise.
    anchor = re.search(
        r"\b(?:objective|who can apply|the scholarship|this scholarship|financial support|funding is available|applicants|eligibility|grants|chevening|fulbright|commonwealth)\b",
        cleaned,
        flags=re.I,
    )
    start = max(0, anchor.start()) if anchor and anchor.start() < len(cleaned) - 180 else 0
    snippet = cleaned[start : start + max_chars].strip()
    if len(cleaned) > start + max_chars and " " in snippet:
        snippet = snippet.rsplit(" ", 1)[0] + "..."
    return snippet


def merge_duplicate_scholarships(cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge duplicate cards by canonical URL (no www/tracking query/fragment/slash) and name."""
    by_page_or_name: list[dict[str, Any]] = []
    page_index: dict[str, int] = {}
    name_index: dict[str, int] = {}

    for card in cards:
        canon_url = canonical_dedupe_url(str(card.get("source_url") or card.get("official_url") or ""))
        name_key = _canonical_card_name(str(card.get("name") or ""))

        match_idx: int | None = None
        if canon_url and canon_url in page_index:
            match_idx = page_index[canon_url]
        elif name_key and len(name_key) >= 6 and name_key in name_index:
            match_idx = name_index[name_key]

        if match_idx is not None:
            by_page_or_name[match_idx] = _merge_two_cards(by_page_or_name[match_idx], card)
            if not by_page_or_name[match_idx].get("source_snippet") and card.get("source_snippet"):
                by_page_or_name[match_idx]["source_snippet"] = card["source_snippet"]
            merged_url = canonical_dedupe_url(str(by_page_or_name[match_idx].get("official_url") or ""))
            if merged_url:
                page_index[merged_url] = match_idx
            continue

        idx = len(by_page_or_name)
        by_page_or_name.append(card)
        if canon_url:
            page_index[canon_url] = idx
        if name_key and len(name_key) >= 6:
            name_index[name_key] = idx

    return by_page_or_name


def _build_extraction_messages(
    params: ScholarshipSearchQuery,
    fetched_pages: list[dict[str, str]],
) -> list[dict[str, str]]:
    """Build system and user messages instructing the LLM to extract cards strictly from fetched page text."""
    today_str = date.today().isoformat()
    profile_lines = [
        f"- Degree Level: {params.degree_level}",
        f"- Field of Study: {params.field_of_study}",
        f"- Target Country: {params.target_country}",
        f"- Preferred University: {params.university or 'Any'}",
        f"- CGPA: {params.cgpa if params.cgpa is not None else 'Not provided'}",
        f"- IELTS Score: {params.ielts_score if params.ielts_score is not None else 'Not provided'}",
        "- Nationality: Pakistani citizen",
        f"- Today's Date: {today_str}",
    ]

    pages_block = "\n\n".join(
        f"=== PAGE {idx} ===\n"
        f"URL: {p['url']}\n"
        f"Page Title: {p['title']}\n"
        f"Page H1: {p['h1']}\n"
        f"Page Text:\n{_extract_relevant_page_excerpt(p['text'], max_chars=1900)}"
        for idx, p in enumerate(fetched_pages, start=1)
    )

    system_prompt = (
        "You are an expert Scholarship Advisor for Pakistani students. "
        "Return ONLY valid JSON with a top-level key 'scholarships' extracted STRICTLY from the provided Official Pages.\n"
        "STRICT RULES:\n"
        "1. TITLE RULE: 'name' MUST match the Page H1 or Page Title (you may trim a trailing site/institution suffix). NEVER invent your own scholarship name.\n"
        "2. RELEVANCE & ONE CARD PER PAGE: Include EVERY actual scholarship/funding page that fits the student's Field of Study "
        "(or is open to all disciplines / international students, even if required_documents or exact deadline are not listed on the page — use "
        f"'{MISSING_INFO_TEXT}' / '{UNCONFIRMED_DEADLINE_TEXT}' in that case). EXCLUDE unrelated specialty programmes (e.g. Music, Fine Art, Architecture, Public Policy for Computer Science) and pure course listings without funding. Extract at most ONE card per Page URL.\n"
        "3. COMPLETE GROUNDED EXTRACTION: Extract funding_type, eligibility, required_documents, and deadline directly from the Page Text. "
        "Whenever eligibility criteria (target group, degree required, language/academic requirements) or required_documents (e.g. CV, motivation letter, transcripts, admission letter, recommendations) appear in the Page Text, list them concisely and faithfully. "
        f"ONLY set eligibility to '{MISSING_INFO_TEXT}' or required_documents to ['{MISSING_INFO_TEXT}'] if the Page Text genuinely lacks them.\n"
        f"4. DEADLINE RULE: Only set deadline_iso (YYYY-MM-DD) if an exact calendar date (day + month + year) is explicitly stated in the Page Text. "
        "If an exact recurring month+day deadline is stated (e.g. 'July 15 each year'), set deadline to 'July 15 (annual — check official page)' and deadline_iso to null. "
        "If an approximate timeframe is stated (e.g. 'Generally at the end of July'), copy that phrasing into 'deadline' and set deadline_iso to null. "
        f"Otherwise set deadline to '{UNCONFIRMED_DEADLINE_TEXT}' and deadline_iso to null.\n"
        "5. NATIONALITY CHECK: The applicant is a Pakistani citizen. If the Page Text states the scholarship is restricted ONLY to another region or nationality (e.g. Africa / Sub-Saharan Africa only, EU citizens only, UK home students only, India only) such that Pakistan is NOT eligible, EXCLUDE that page (or set eligible_for_pakistan: false).\n"
        "6. SOURCE URL: 'official_url' MUST be copied verbatim from one of the provided URL fields. Do NOT create cards for URLs not in the provided pages.\n"
        "Every object inside 'scholarships' MUST have these exact keys:\n"
        "- name (string)\n"
        "- provider (string)\n"
        "- country (string)\n"
        "- funding_type ('Fully Funded' or 'Partial')\n"
        "- eligible_for_pakistan (boolean)\n"
        "- eligibility (string)\n"
        "- required_documents (array of strings)\n"
        "- deadline (string)\n"
        "- deadline_iso (string YYYY-MM-DD or null)\n"
        "- official_url (string)"
    )

    user_prompt = (
        "Student Profile:\n"
        + "\n".join(profile_lines)
        + "\n\nFetched Official Pages:\n"
        + pages_block
        + "\n\nReturn ONLY the JSON object."
    )

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def _normalize_lookup_url(url: str) -> str:
    """Normalize URL for exact matching against fetched pages."""
    return url.strip().rstrip("/")


def _emit_progress(
    callback: Callable[[str, str], None] | None,
    stage: str,
    message: str,
) -> None:
    """Invoke optional real-time progress callback safely."""
    if callback is not None:
        callback(stage, message)


def _make_query_result_cache_key(
    params: ScholarshipSearchQuery,
    *,
    allow_any_field: bool = False,
) -> str:
    """Build deterministic cache key from canonical (degree, field, country, university)."""
    payload = {
        "v": 1,
        "degree": (params.degree_level or "").strip().upper(),
        "field": canonicalize_field_of_study(params.field_of_study).lower(),
        "country": canonicalize_country(params.target_country).lower(),
        "university": (params.university or "").strip().lower(),
        "any_field": bool(allow_any_field),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def _load_valid_query_result_cache(
    cache_key: str,
    *,
    cache_path: Path,
    max_age: float | None = CACHE_TTL_SECONDS,
) -> dict[str, Any] | None:
    """Load a cached search result payload only when it holds >= 1 non-expired card."""
    cached = _load_cached_entry(cache_key, cache_path=cache_path, max_age=max_age)
    if (
        isinstance(cached, dict)
        and isinstance(cached.get("scholarships"), list)
        and len(cached["scholarships"]) >= 1
    ):
        active_cached = filter_active_scholarships(cached["scholarships"])
        if active_cached:
            return {
                **cached,
                "scholarships": sort_scholarships_by_deadline(active_cached),
            }
    return None


def _run_single_search(
    params: ScholarshipSearchQuery,
    *,
    allow_any_field: bool = False,
    force_fallback: bool = False,
    progress_callback: Callable[[str, str], None] | None = None,
    query_cache_path: Path | None = None,
    use_query_cache: bool | None = None,
) -> dict[str, Any]:
    """Search official URLs, fetch full pages, extract strictly grounded cards, and sort."""
    params = replace(
        params,
        field_of_study=canonicalize_field_of_study(params.field_of_study),
        target_country=canonicalize_country(params.target_country),
    )
    is_real_llm = getattr(generate_completion, "__module__", "") == "llm_client"
    should_use_query_cache = (
        (is_real_llm and not force_fallback) if use_query_cache is None else bool(use_query_cache)
    )
    active_query_cache_path = query_cache_path or DEFAULT_QUERY_RESULT_CACHE_PATH
    query_cache_key = _make_query_result_cache_key(params, allow_any_field=allow_any_field)

    if should_use_query_cache:
        cached_query = _load_valid_query_result_cache(
            query_cache_key,
            cache_path=active_query_cache_path,
            max_age=CACHE_TTL_SECONDS,
        )
        if cached_query is not None:
            _emit_progress(
                progress_callback,
                "searching",
                f"Loaded cached verified results for {params.degree_level} ({params.field_of_study})...",
            )
            return {
                **cached_query,
                "cache_hits": int(cached_query.get("cache_hits", 0)) + 1,
            }

    search_meta: dict[str, Any] = {}
    url_trace: dict[str, dict[str, Any]] = {}
    _emit_progress(
        progress_callback,
        "searching",
        f"Searching official portals for {params.degree_level} ({params.field_of_study})...",
    )
    web_results = _gather_web_results(
        params,
        allow_any_field=allow_any_field,
        meta=search_meta,
        url_trace=url_trace,
    )
    candidate_urls = [r["link"] for r in web_results]
    for skipped_url in candidate_urls[8:]:
        url_trace[canonical_dedupe_url(skipped_url)] = {
            "url": skipped_url,
            "domain": _extract_domain(skipped_url),
            "fetched": False,
            "status": "skipped",
            "reason": "Fetch cap reached (top 8 official URLs evaluated)",
        }

    to_fetch_urls = candidate_urls[:8]
    if to_fetch_urls:
        _emit_progress(
            progress_callback,
            "fetching",
            f"Fetching {len(to_fetch_urls)} official pages...",
        )
    fetched_pages = fetch_pages_batch(to_fetch_urls, meta=search_meta, max_pages=8)
    fetched_keys = {canonical_dedupe_url(p["url"]) for p in fetched_pages}
    for u in to_fetch_urls:
        dk = canonical_dedupe_url(u)
        if dk not in fetched_keys:
            url_trace[dk] = {
                "url": u,
                "domain": _extract_domain(u),
                "fetched": False,
                "status": "rejected",
                "reason": "Page could not be fetched",
            }
        else:
            url_trace[dk] = {
                "url": u,
                "domain": _extract_domain(u),
                "fetched": True,
                "status": "fetched",
                "reason": "Fetched official page",
            }

    if not fetched_pages:
        return {
            "scholarships": [],
            "provider": "none",
            "model": "none",
            "fallback_used": False,
            "fallback_reason": None,
            "search_sources_count": 0,
            "search_provider": search_meta.get("search_provider", "none"),
            "search_warning": search_meta.get("search_warning", ""),
            "serper_quota_exceeded": bool(search_meta.get("serper_quota_exceeded")),
            "serper_credits_used": search_meta.get("serper_credits_used", 0),
            "cache_hits": search_meta.get("cache_hits", 0) + search_meta.get("page_cache_hits", 0),
            "url_trace": list(url_trace.values()),
        }

    candidate_pages: list[dict[str, str]] = []
    for p in fetched_pages:
        dk = canonical_dedupe_url(p["url"])
        if _is_non_scholarship_course_page(p):
            url_trace[dk] = {
                "url": p["url"],
                "domain": _extract_domain(p["url"]),
                "fetched": True,
                "status": "rejected",
                "reason": "Degree course listing (not a scholarship)",
            }
            continue
        if not is_field_relevant(
            params.field_of_study,
            {"name": p.get("h1") or p.get("title") or "", "eligibility": ""},
            p,
            allow_any_field=allow_any_field,
        ):
            url_trace[dk] = {
                "url": p["url"],
                "domain": _extract_domain(p["url"]),
                "fetched": True,
                "status": "rejected",
                "reason": f"Field unrelated to {params.field_of_study}",
            }
            continue
        candidate_pages.append(p)

    if not candidate_pages:
        return {
            "scholarships": [],
            "provider": "none",
            "model": "none",
            "fallback_used": False,
            "fallback_reason": None,
            "search_sources_count": len(fetched_pages),
            "search_provider": search_meta.get("search_provider", "serper"),
            "search_warning": search_meta.get("search_warning", ""),
            "serper_quota_exceeded": bool(search_meta.get("serper_quota_exceeded")),
            "serper_credits_used": search_meta.get("serper_credits_used", 0),
            "cache_hits": search_meta.get("cache_hits", 0) + search_meta.get("page_cache_hits", 0),
            "url_trace": list(url_trace.values()),
        }

    # Use canonical 24h extraction cache only for valid entries containing source_snippet and url_trace.
    use_extraction_cache = (
        getattr(generate_completion, "__module__", "") == "llm_client" and not force_fallback
    )
    extraction_cache_key = ""
    if use_extraction_cache:
        sig_payload = {
            "v": 2,
            "degree": params.degree_level.upper(),
            "field": canonicalize_field_of_study(params.field_of_study).lower(),
            "country": canonicalize_country(params.target_country).lower(),
            "university": params.university.strip().lower(),
            "any_field": allow_any_field,
            "pages": [
                (p["url"], p.get("last_verified", ""), len(p.get("text", "")), p.get("text", "")[:120])
                for p in candidate_pages
            ],
        }
        extraction_cache_key = hashlib.sha256(
            json.dumps(sig_payload, sort_keys=True).encode("utf-8")
        ).hexdigest()
        cached_extract = _load_cached_entry(
            extraction_cache_key,
            cache_path=DEFAULT_EXTRACTION_CACHE_PATH,
        )
        if (
            isinstance(cached_extract, dict)
            and isinstance(cached_extract.get("scholarships"), list)
            and len(cached_extract["scholarships"]) >= 1
            and all(isinstance(s, dict) and s.get("source_snippet") for s in cached_extract["scholarships"])
            and isinstance(cached_extract.get("url_trace"), list)
        ):
            active_cached = filter_active_scholarships(cached_extract["scholarships"])
            return {
                "scholarships": sort_scholarships_by_deadline(active_cached),
                "provider": cached_extract.get("provider", "groq"),
                "model": cached_extract.get("model", "cached"),
                "fallback_used": bool(cached_extract.get("fallback_used", False)),
                "fallback_reason": cached_extract.get("fallback_reason"),
                "search_sources_count": len(fetched_pages),
                "search_provider": search_meta.get("search_provider", "serper"),
                "search_warning": search_meta.get("search_warning", ""),
                "serper_quota_exceeded": bool(search_meta.get("serper_quota_exceeded")),
                "serper_credits_used": search_meta.get("serper_credits_used", 0),
                "cache_hits": search_meta.get("cache_hits", 0) + search_meta.get("page_cache_hits", 0) + 1,
                "url_trace": cached_extract["url_trace"],
            }

    _emit_progress(
        progress_callback,
        "extracting",
        f"Checking Pakistani eligibility & deadlines across {len(candidate_pages)} official pages...",
    )
    pages_by_url = {_normalize_lookup_url(p["url"]): p for p in candidate_pages}

    # Minimize LLM calls: send all fetched candidate pages in 1 batch (<= 4 pages) or at most 2 batches (5-8 pages).
    raw_items: list[dict[str, Any]] = []
    last_llm_result = None
    batch_size = max(4, (len(candidate_pages) + 1) // 2)
    try:
        for start in range(0, len(candidate_pages), batch_size):
            page_batch = candidate_pages[start : start + batch_size]
            messages = _build_extraction_messages(params, page_batch)
            last_llm_result = generate_completion(
                messages,
                temperature=0.0,
                max_tokens=1600,
                json_mode=True,
                force_fallback=force_fallback,
            )
            raw_items.extend(_extract_json_payload(last_llm_result.content))
    except AllLLMProvidersFailedError as exc:
        # When all AI providers fail / reach daily limits, surface any saved query/extraction cache cleanly.
        fallback_cached = _load_valid_query_result_cache(
            query_cache_key,
            cache_path=active_query_cache_path,
            max_age=None,
        )
        if fallback_cached is None and extraction_cache_key:
            stale_ext = _load_cached_entry(
                extraction_cache_key,
                cache_path=DEFAULT_EXTRACTION_CACHE_PATH,
                max_age=None,
            )
            if isinstance(stale_ext, dict) and stale_ext.get("scholarships"):
                active_ext = filter_active_scholarships(stale_ext["scholarships"])
                if active_ext:
                    fallback_cached = {
                        "scholarships": sort_scholarships_by_deadline(active_ext),
                        "provider": stale_ext.get("provider", "groq"),
                        "model": stale_ext.get("model", "cached"),
                        "fallback_used": bool(stale_ext.get("fallback_used", False)),
                        "fallback_reason": stale_ext.get("fallback_reason"),
                        "search_sources_count": len(fetched_pages),
                        "search_provider": search_meta.get("search_provider", "serper"),
                        "serper_credits_used": search_meta.get("serper_credits_used", 0),
                        "cache_hits": search_meta.get("cache_hits", 0) + search_meta.get("page_cache_hits", 0) + 1,
                        "url_trace": stale_ext.get("url_trace", list(url_trace.values())),
                    }
        if fallback_cached is not None:
            return {
                **fallback_cached,
                "search_warning": f"{exc.user_message}. Showing previously cached verified results.",
                "retry_after": exc.retry_after,
                "ai_limit_reached": True,
            }
        raise

    assert last_llm_result is not None
    llm_result = last_llm_result
    verified_cards: list[dict[str, Any]] = []
    accepted_keys: set[str] = set()
    for raw_item in raw_items:
        norm_url = _normalize_lookup_url(str(raw_item.get("official_url") or ""))
        page = pages_by_url.get(norm_url)
        if page is None:
            continue
        dk = canonical_dedupe_url(page["url"])
        if _is_non_scholarship_course_page(page):
            url_trace[dk] = {
                "url": page["url"],
                "domain": _extract_domain(page["url"]),
                "fetched": True,
                "status": "rejected",
                "reason": "Degree course listing (not a scholarship)",
            }
            continue
        if _is_pakistan_excluded(raw_item, page["text"]):
            url_trace[dk] = {
                "url": page["url"],
                "domain": _extract_domain(page["url"]),
                "fetched": True,
                "status": "rejected",
                "reason": "Restricted to non-Pakistan nationals/region",
            }
            continue
        if _is_degree_level_incompatible(params.degree_level, raw_item, page):
            url_trace[dk] = {
                "url": page["url"],
                "domain": _extract_domain(page["url"]),
                "fetched": True,
                "status": "rejected",
                "reason": f"Incompatible with {params.degree_level} degree level",
            }
            continue
        if not is_field_relevant(
            params.field_of_study,
            raw_item,
            page,
            allow_any_field=allow_any_field,
        ):
            url_trace[dk] = {
                "url": page["url"],
                "domain": _extract_domain(page["url"]),
                "fetched": True,
                "status": "rejected",
                "reason": f"Field unrelated to {params.field_of_study}",
            }
            continue

        item_copy = dict(raw_item)
        if not str(item_copy.get("name") or "").strip():
            item_copy["name"] = page["h1"] or page["title"]
        item_copy["official_url"] = page["url"]
        item_copy["source_url"] = page["url"]
        item_copy["source_snippet"] = extract_source_snippet(page["text"])
        item_copy["last_verified"] = page["last_verified"]
        item_copy["eligibility_match"] = check_eligibility_match(params, item_copy, page)
        item_copy["is_listing_page"] = is_general_listing_url(page["url"], item_copy["name"])

        card = normalize_scholarship(item_copy, page_text=page["text"])
        if is_official_scholarship_url(card["official_url"]):
            verified_cards.append(card)
            accepted_keys.add(dk)
            url_trace[dk] = {
                "url": page["url"],
                "domain": _extract_domain(page["url"]),
                "fetched": True,
                "status": "accepted",
                "reason": f"Included: {card['name']}",
            }

    for p in candidate_pages:
        dk = canonical_dedupe_url(p["url"])
        if dk not in accepted_keys and url_trace.get(dk, {}).get("status") == "fetched":
            url_trace[dk] = {
                "url": p["url"],
                "domain": _extract_domain(p["url"]),
                "fetched": True,
                "status": "rejected",
                "reason": "No matching Pakistani scholarship extracted from page",
            }

    merged_cards = merge_duplicate_scholarships(verified_cards)
    active = filter_active_scholarships(merged_cards)
    sorted_items = sort_scholarships_by_deadline(active)
    trace_list = list(url_trace.values())

    if use_extraction_cache and extraction_cache_key and len(sorted_items) >= 1:
        _save_cached_entry(
            extraction_cache_key,
            {
                "scholarships": sorted_items,
                "provider": llm_result.provider,
                "model": llm_result.model,
                "fallback_used": llm_result.fallback_used,
                "fallback_reason": llm_result.fallback_reason,
                "url_trace": trace_list,
            },
            cache_path=DEFAULT_EXTRACTION_CACHE_PATH,
        )

    response_payload = {
        "scholarships": sorted_items,
        "provider": llm_result.provider,
        "model": llm_result.model,
        "fallback_used": llm_result.fallback_used,
        "fallback_reason": llm_result.fallback_reason,
        "search_sources_count": len(fetched_pages),
        "search_provider": search_meta.get("search_provider", "serper"),
        "search_warning": search_meta.get("search_warning", ""),
        "serper_quota_exceeded": bool(search_meta.get("serper_quota_exceeded")),
        "serper_credits_used": search_meta.get("serper_credits_used", 0),
        "cache_hits": search_meta.get("cache_hits", 0) + search_meta.get("page_cache_hits", 0),
        "url_trace": trace_list,
    }

    if should_use_query_cache and len(sorted_items) >= 1:
        _save_cached_entry(
            query_cache_key,
            response_payload,
            cache_path=active_query_cache_path,
        )

    return response_payload


def find_scholarships(
    params: ScholarshipSearchQuery,
    *,
    force_fallback: bool = False,
    progress_callback: Callable[[str, str], None] | None = None,
    query_cache_path: Path | None = None,
    use_query_cache: bool | None = None,
) -> dict[str, Any]:
    """Search for matching scholarships with 3-tier zero-result broadening and official portal lookup."""
    canonical_field = canonicalize_field_of_study(params.field_of_study)
    canonical_country = canonicalize_country(params.target_country)
    search_params = replace(
        params,
        field_of_study=canonical_field,
        target_country=canonical_country,
    )
    official_program = get_official_country_program(search_params.target_country)
    run_kwargs: dict[str, Any] = {
        "force_fallback": force_fallback,
        "progress_callback": progress_callback,
    }
    if query_cache_path is not None:
        run_kwargs["query_cache_path"] = query_cache_path
    if use_query_cache is not None:
        run_kwargs["use_query_cache"] = use_query_cache

    result = _run_single_search(search_params, **run_kwargs)
    broadened_steps: list[str] = []
    search_warning = result.get("search_warning", "")
    serper_quota_exceeded = bool(result.get("serper_quota_exceeded"))
    total_credits = int(result.get("serper_credits_used", 0))
    total_cache_hits = int(result.get("cache_hits", 0))
    merged_trace: dict[str, dict[str, Any]] = {
        canonical_dedupe_url(t["url"]): t
        for t in result.get("url_trace", [])
        if isinstance(t, dict) and t.get("url")
    }

    if not result["scholarships"]:
        broadened_field = broaden_field_of_study(search_params.field_of_study)
        attempts: list[tuple[ScholarshipSearchQuery, bool, str]] = [
            (
                replace(search_params, field_of_study=broadened_field),
                False,
                f'Broadened field of study from "{search_params.field_of_study}" to "{broadened_field}"',
            ),
            (
                replace(search_params, field_of_study=broadened_field, university=""),
                False,
                (
                    f'Removed university filter ("{search_params.university.strip()}")'
                    if search_params.university.strip()
                    else f"Expanded search across all universities in {search_params.target_country}"
                ),
            ),
            (
                replace(search_params, field_of_study="All Academic Fields", university=""),
                True,
                f"Searched all fields for {search_params.degree_level} scholarships in {search_params.target_country}",
            ),
        ]

        for retry_query, any_field, step_desc in attempts:
            broadened_steps.append(step_desc)
            _emit_progress(progress_callback, "broadening", step_desc)
            result = _run_single_search(
                retry_query,
                allow_any_field=any_field,
                **run_kwargs,
            )
            total_credits += int(result.get("serper_credits_used", 0))
            total_cache_hits += int(result.get("cache_hits", 0))
            for t in result.get("url_trace", []):
                if isinstance(t, dict) and t.get("url"):
                    merged_trace[canonical_dedupe_url(t["url"])] = t
            if result.get("search_warning"):
                search_warning = result["search_warning"]
            if result.get("serper_quota_exceeded"):
                serper_quota_exceeded = True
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
        "url_trace": list(merged_trace.values()),
        "search_warning": search_warning,
        "serper_quota_exceeded": serper_quota_exceeded,
        "serper_credits_used": total_credits,
        "cache_hits": total_cache_hits,
        "broadened": broadened,
        "broadened_steps": broadened_steps,
        "broadened_summary": broadened_summary,
        "official_country_program": official_program,
        "no_results_after_broadening": no_results,
        "no_results_message": NO_VERIFIED_OFFICIAL_RESULTS_MSG if no_results else "",
    }
