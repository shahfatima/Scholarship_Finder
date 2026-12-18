"""Shared scholarship normalization, deadline filtering, sorting, and badge helpers."""

from __future__ import annotations

import html
import re
import urllib.parse
from datetime import date, datetime
from typing import Any

VERIFICATION_NOTE = "Please verify all details and deadlines on the official website."
UNCONFIRMED_DEADLINE_TEXT = "Check official website for current cycle"
APPLICATIONS_CLOSED_TEXT = "Applications currently closed"
STALE_PAGE_NOTE = "Page may be outdated, verify on the official site"
MISSING_INFO_TEXT = "See the official page for details"
URGENT_DAYS = 7
CLOSING_SOON_DAYS = 30
OUTDATED_VERIFICATION_DAYS = 30

_MONTHS = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}


def parse_iso_date(value: str | None) -> date | None:
    """Parse a YYYY-MM-DD date string safely, returning None if invalid or missing."""
    if not value or not isinstance(value, str):
        return None
    cleaned = value.strip()[:10]
    try:
        return datetime.strptime(cleaned, "%Y-%m-%d").date()
    except ValueError:
        return None


def extract_approximate_month_label(deadline_text: str | None) -> str | None:
    """Format vague/monthly deadline hints cleanly without treating them as confirmed dates."""
    if not deadline_text or not isinstance(deadline_text, str):
        return None
    text = deadline_text.strip()
    lowered = text.lower()
    is_vague = any(
        kw in lowered
        for kw in (
            "generally",
            "usually",
            "around",
            "approx",
            "estimated",
            "end of",
            "start of",
            "beginning of",
            "mid-",
            "mid ",
            "early ",
            "late ",
        )
    )
    month_names = "|".join(_MONTHS.keys())
    month_match = re.search(rf"\b({month_names})\b", lowered)
    if not month_match:
        return None
    # Only convert when no exact YYYY-MM-DD or Day+Month+Year is present, or text is explicitly approximate.
    if is_vague or not infer_deadline_iso(text):
        month_num = _MONTHS[month_match.group(1)]
        full_month = date(2000, month_num, 1).strftime("%B")
        return f"Usually around {full_month} (check official page)"
    return None


def infer_deadline_iso(deadline_text: str | None, *, today: date | None = None) -> str | None:
    """Infer YYYY-MM-DD only when an explicit month, day, and year are present."""
    if not deadline_text or not isinstance(deadline_text, str):
        return None
    text = deadline_text.lower()
    if any(
        kw in text
        for kw in ("generally", "usually", "around", "approx", "estimated", "~")
    ):
        return None

    iso_match = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", text)
    if iso_match and parse_iso_date(iso_match.group(1)):
        return iso_match.group(1)

    month_names = "|".join(_MONTHS.keys())
    m1 = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({month_names}),?\s+(20\d{{2}})\b", text)
    m2 = re.search(rf"\b({month_names})\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(20\d{{2}})\b", text)

    if m1:
        day, month_str, year_str = int(m1.group(1)), m1.group(2), m1.group(3)
    elif m2:
        month_str, day, year_str = m2.group(1), int(m2.group(2)), m2.group(3)
    else:
        return None

    month = _MONTHS[month_str]
    try:
        return date(int(year_str), month, day).isoformat()
    except ValueError:
        return None


def compute_deadline_meta(
    deadline_iso: str | None,
    *,
    today: date | None = None,
) -> tuple[int | None, str | None, bool, bool, bool]:
    """Return (days_remaining, urgency_status, is_urgent, is_closing_soon, is_expired)."""
    ref_today = today or date.today()
    parsed = parse_iso_date(deadline_iso)
    if parsed is None:
        return None, None, False, False, False

    days_remaining = (parsed - ref_today).days
    is_expired = days_remaining < 0
    is_urgent = 0 <= days_remaining <= URGENT_DAYS
    is_closing_soon = URGENT_DAYS < days_remaining <= CLOSING_SOON_DAYS

    if is_urgent:
        urgency_status = "urgent"
    elif is_closing_soon:
        urgency_status = "closing_soon"
    else:
        urgency_status = None

    return days_remaining, urgency_status, is_urgent, is_closing_soon, is_expired


def is_verification_outdated(last_verified: str | None, *, today: date | None = None) -> bool:
    """Return True if last_verified is older than 30 days."""
    parsed = parse_iso_date(last_verified)
    if parsed is None:
        return False
    ref_today = today or date.today()
    return (ref_today - parsed).days > OUTDATED_VERIFICATION_DAYS


_CLOSED_TEXT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bapplications?\s+(?:for\b[^.]{0,60}?)?\bare\s+(?:now\s+|currently\s+)?closed\b", re.I),
    re.compile(r"\bapplications?\s+(?:are\s+)?(?:now\s+|currently\s+)?closed\b", re.I),
    re.compile(r"\bapplications?\s+have\s+(?:now\s+)?closed\b", re.I),
    re.compile(r"\bclosed\s+for\s+applications?\b", re.I),
    re.compile(r"\bcurrent\s+status\s*[:\-]?\s*closed\b", re.I),
    re.compile(r"\bno\s+longer\s+accepting(?:\s+applications?)?\b", re.I),
    re.compile(
        r"\b(?:scholarships?|programmes?|programs?|call|portal|round|cycle|application window)\b[^.]{0,50}?\b(?:is|are)\s+(?:now\s+|currently\s+)?closed\b",
        re.I,
    ),
    re.compile(r"\bcurrently\s+closed\b", re.I),
)


def detect_applications_closed(page_text: str = "", deadline_text: str = "") -> bool:
    """Return True if fetched page or deadline text states applications are currently closed."""
    dl_lower = (deadline_text or "").strip().lower()
    if dl_lower in {"closed", "applications closed", "applications currently closed"}:
        return True
    combined = f"{page_text or ''} {deadline_text or ''}".strip()
    if not combined:
        return False
    return any(pattern.search(combined) for pattern in _CLOSED_TEXT_PATTERNS)


def detect_stale_page_years(page_text: str = "", *, today: date | None = None) -> bool:
    """Return True if page references old cycle years (e.g. 2020-2024) with no current/upcoming year."""
    if not page_text:
        return False
    ref_year = (today or date.today()).year
    # Ignore copyright notices so footer copyrights do not mask outdated content.
    cleaned = re.sub(r"(?:©|copyright)\s*20\d{2}", " ", page_text, flags=re.I)
    years = [int(y) for y in re.findall(r"\b(20\d{2})\b", cleaned)]
    if not years:
        return False
    has_current_or_upcoming = any(y >= ref_year for y in years)
    if has_current_or_upcoming:
        return False
    has_old_cycle_year = any(2020 <= y <= (ref_year - 2) for y in years)
    return has_old_cycle_year


def _normalize_funding_type(value: Any) -> str:
    """Map free-form funding labels strictly to 'Fully Funded' or 'Partial'."""
    text = str(value or "").strip().lower()
    if "partial" in text or "tuition" in text or "stipend only" in text:
        return "Partial"
    return "Fully Funded"


_PORTAL_NAME_OVERRIDES: dict[str, str] = {
    "hec.gov.pk": "HEC Scholarships",
    "usefp.org": "Fulbright Scholarship (USEFP)",
    "chevening.org": "Chevening Scholarship",
    "daad.de": "DAAD Scholarships",
    "daad.pk": "DAAD Scholarships",
    "cscuk.fcdo.gov.uk": "Commonwealth Scholarships",
    "erasmus-plus.ec.europa.eu": "Erasmus Mundus Joint Masters",
}

_GENERIC_PORTAL_TITLES: set[str] = {
    "scholarships home",
    "scholarships",
    "scholarships & funding",
    "scholarships archive",
    "scholarships and funding",
    "home",
}


def clean_scholarship_name(raw_name: Any, official_url: str = "") -> str:
    """Clean extracted scholarship titles by removing site suffixes and generic portal labels."""
    text = html.unescape(str(raw_name or "")).strip()
    text = re.sub(r"\s+", " ", text)

    # Strip trailing site suffixes like ' | Chevening', ' - DAAD', ' - Erasmus+', etc.
    for sep in (" | ", " • ", " — ", " – "):
        if sep in text:
            head = text.split(sep, 1)[0].strip()
            if len(head) >= 4:
                text = head

    text = re.sub(
        r"\s+-\s+(?:DAAD|Erasmus\+|An Overview|Commonwealth Scholarship Commission in the UK|USEFP|Chevening)$",
        "",
        text,
        flags=re.I,
    ).strip()

    # Strip trailing ' - DAAD' if chained (e.g. 'DAAD Scholarships - An Overview - DAAD')
    text = re.sub(
        r"\s+-\s+(?:DAAD|Erasmus\+|An Overview|Commonwealth Scholarship Commission in the UK|USEFP|Chevening)$",
        "",
        text,
        flags=re.I,
    ).strip()

    # Unwrap country-prefixed parenthetical titles like 'Pakistan (Chevening Scholarship)'
    paren_match = re.match(r"^Pakistan\s*\(([^)]+)\)$", text, flags=re.I)
    if paren_match:
        text = paren_match.group(1).strip()

    # Strip leading 'USEFP - ' prefix
    text = re.sub(r"^USEFP\s*[-–—]\s*", "", text, flags=re.I).strip()

    host = urllib.parse.urlparse(official_url).netloc.lower() if official_url else ""
    if "usefp.org" in host and text.lower() in {"fulbright degree", "fulbright degree program"}:
        return "Fulbright Scholarship (USEFP)"
    if "cscuk.fcdo.gov.uk" in host and "commonwealth" in text.lower():
        return "Commonwealth Scholarships"
    if "erasmus-plus.ec.europa.eu" in host and "erasmus mundus joint masters" in text.lower():
        return "Erasmus Mundus Joint Masters"

    if not text or text.lower() in _GENERIC_PORTAL_TITLES:
        for domain, clean_title in _PORTAL_NAME_OVERRIDES.items():
            if host == domain or host.endswith(f".{domain}"):
                return clean_title

    return text or "Untitled Scholarship"


def is_general_listing_url(url: str, title: str = "") -> bool:
    """Return True when the URL points to a general directory/listing page rather than a specific programme."""
    if not url or url == "#":
        return True
    parsed = urllib.parse.urlparse(url.strip())
    path = parsed.path.lower().rstrip("/")
    query = parsed.query.lower()
    combined_title = f"{title}".lower()

    # Specific detail/programme query params or known single-programme pages
    if "detail=" in query or "award/" in path or "?id=" in query:
        return False
    if any(
        specific in path
        for specific in (
            "/scholarship/pakistan",
            "/scholarships/fulbright-degree",
            "/scholarships/commonwealth-masters-scholarships",
            "/erasmus-mundus-joint-masters",
            "/great-scholarships/pakistan",
            "/great-scholarship",
            "/ucl-global-scholarships",
        )
    ):
        return False

    listing_path_markers = (
        "/default.aspx",
        "/scholarships",
        "/scholarships-funding",
        "/scholarships-and-other-funding",
        "/scholarships-and-other-funding-for-international-students",
        "/daad-scholarships",
        "/find-funding",
        "/funding",
        "/guidelines/",
        "/daad-scholarship-programmes-for-pakistan",
        "/scholarships-a-z-listing",
        "/search-results",
    )
    if any(path.endswith(marker) or path.endswith(marker.rstrip("/")) for marker in listing_path_markers):
        return True
    if any(
        kw in combined_title
        for kw in (
            "programmes for pakistan",
            "scholarships archive",
            "scholarships home",
            "scholarships - an overview",
            "scholarships and other funding",
            "guideline for",
            "a-z listing",
            "all scholarships",
        )
    ):
        return True
    return False


def _normalize_url(value: Any) -> str:
    """Allow only safe http/https URLs; otherwise return '#'."""
    url = str(value or "").strip()
    if url.startswith("https://") or url.startswith("http://"):
        return url
    return "#"


def _normalize_documents(value: Any) -> list[str]:
    """Normalize required documents strictly from extracted values; never fill generic templates."""
    placeholders = {"null", "none", "n/a", "na", "unknown", "not specified", "not mentioned"}
    if isinstance(value, list):
        docs = [
            str(item).strip()
            for item in value
            if str(item).strip() and str(item).strip().lower() not in placeholders
        ]
    elif isinstance(value, str):
        docs = [
            part.strip(" -•")
            for part in value.split(",")
            if part.strip() and part.strip(" -•").lower() not in placeholders
        ]
    else:
        docs = []

    if not docs:
        return [MISSING_INFO_TEXT]
    return docs[:6]


def normalize_scholarship(
    raw: dict[str, Any],
    *,
    page_text: str = "",
    today: date | None = None,
) -> dict[str, Any]:
    """Normalize a scholarship dictionary into the standard card schema."""
    ref_today = today or date.today()

    deadline_display = str(raw.get("deadline") or "").strip()
    unconfirmed_placeholders = {"null", "none", "n/a", "na", "unknown", "tba", "not specified"}
    approx_month_label = extract_approximate_month_label(deadline_display)

    if deadline_display.lower() in unconfirmed_placeholders:
        deadline_display = ""
        deadline_iso = None
    elif approx_month_label is not None:
        deadline_display = approx_month_label
        deadline_iso = None
    elif "~" in deadline_display or any(
        word in deadline_display.lower() for word in ("approx", "estimated", "usually", "generally")
    ):
        deadline_display = ""
        deadline_iso = None
    else:
        deadline_iso = raw.get("deadline_iso")

    if isinstance(deadline_iso, str) and not parse_iso_date(deadline_iso):
        deadline_iso = None
    if not deadline_iso and approx_month_label is None:
        deadline_iso = infer_deadline_iso(deadline_display, today=ref_today)

    applications_closed = bool(raw.get("applications_closed")) or detect_applications_closed(
        page_text,
        deadline_display,
    )
    if applications_closed:
        deadline_iso = None
        deadline_display = APPLICATIONS_CLOSED_TEXT

    days_remaining, urgency_status, is_urgent, is_closing_soon, is_expired = (
        compute_deadline_meta(deadline_iso, today=ref_today)
    )

    if not deadline_display:
        deadline_display = deadline_iso or UNCONFIRMED_DEADLINE_TEXT

    if deadline_iso is None:
        days_remaining = None
        urgency_status = None
        is_urgent = False
        is_closing_soon = False
        is_expired = False

    raw_verified = raw.get("last_verified")
    last_verified: str | None = None
    if isinstance(raw_verified, str) and raw_verified.strip():
        last_verified = raw_verified.strip()
    is_outdated = is_verification_outdated(last_verified, today=ref_today) if last_verified else False
    page_outdated = bool(raw.get("page_outdated")) or detect_stale_page_years(page_text, today=ref_today)

    raw_elig = str(raw.get("eligibility") or "").strip()
    if not raw_elig or raw_elig.lower() in {"null", "none", "n/a", "na", "unknown", "not specified"}:
        eligibility = MISSING_INFO_TEXT
    else:
        eligibility = raw_elig

    has_real_eligibility = eligibility != MISSING_INFO_TEXT
    eligibility_match = bool(raw.get("eligibility_match")) and has_real_eligibility

    official_url = _normalize_url(raw.get("official_url"))
    source_url = _normalize_url(raw.get("source_url") or official_url)
    source_snippet = str(raw.get("source_snippet") or "").strip()
    cleaned_name = clean_scholarship_name(raw.get("name"), official_url)
    is_listing_page = (
        bool(raw["is_listing_page"])
        if "is_listing_page" in raw
        else is_general_listing_url(official_url, cleaned_name)
    )

    return {
        "name": cleaned_name,
        "provider": str(raw.get("provider") or "").strip(),
        "country": str(raw.get("country") or "").strip(),
        "degree_levels": str(raw.get("degree_levels") or "").strip(),
        "funding_type": _normalize_funding_type(raw.get("funding_type")),
        "eligibility": eligibility,
        "eligibility_match": eligibility_match,
        "required_documents": _normalize_documents(raw.get("required_documents")),
        "deadline": deadline_display,
        "deadline_iso": deadline_iso,
        "days_remaining": days_remaining,
        "urgency_status": urgency_status,
        "is_urgent": is_urgent,
        "is_closing_soon": is_closing_soon,
        "is_expired": is_expired,
        "applications_closed": applications_closed,
        "last_verified": last_verified,
        "is_outdated": is_outdated,
        "page_outdated": page_outdated,
        "stale_page_note": STALE_PAGE_NOTE if page_outdated else "",
        "official_url": official_url,
        "source_url": source_url,
        "source_snippet": source_snippet,
        "is_listing_page": is_listing_page,
        "verification_note": VERIFICATION_NOTE,
    }


def filter_active_scholarships(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove scholarships whose confirmed deadline has already passed."""
    return [item for item in items if not item.get("is_expired")]


def sort_scholarships_by_deadline(
    items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Sort active scholarships with nearest upcoming deadlines first, then unconfirmed."""

    def sort_key(item: dict[str, Any]) -> tuple[int, int, str]:
        days = item.get("days_remaining")
        name = item.get("name", "").lower()
        if days is None:
            return (1, 10**6, name)
        return (0, days, name)

    return sorted(items, key=sort_key)
