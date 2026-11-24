"""Shared scholarship normalization, deadline filtering, sorting, and badge helpers."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

VERIFICATION_NOTE = "Please verify all details and deadlines on the official website."
UNCONFIRMED_DEADLINE_TEXT = "Check official website for current cycle"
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


def infer_deadline_iso(deadline_text: str | None, *, today: date | None = None) -> str | None:
    """Infer YYYY-MM-DD only when an explicit month, day, and year are present."""
    if not deadline_text or not isinstance(deadline_text, str):
        return None
    text = deadline_text.lower()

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


def _normalize_funding_type(value: Any) -> str:
    """Map free-form funding labels strictly to 'Fully Funded' or 'Partial'."""
    text = str(value or "").strip().lower()
    if "partial" in text or "tuition" in text or "stipend only" in text:
        return "Partial"
    return "Fully Funded"


def _normalize_url(value: Any) -> str:
    """Allow only safe http/https URLs; otherwise return '#'."""
    url = str(value or "").strip()
    if url.startswith("https://") or url.startswith("http://"):
        return url
    return "#"


def _normalize_documents(value: Any) -> list[str]:
    """Normalize required documents into a clean list of short strings."""
    if isinstance(value, list):
        docs = [str(item).strip() for item in value if str(item).strip()]
    elif isinstance(value, str):
        docs = [part.strip(" -•") for part in value.split(",") if part.strip()]
    else:
        docs = []

    if not docs:
        return [
            "Academic Transcripts & Degree Certificate",
            "Statement of Purpose (SOP)",
            "Letters of Recommendation",
            "Valid Passport / CNIC",
        ]
    return docs[:6]


def normalize_scholarship(
    raw: dict[str, Any],
    *,
    today: date | None = None,
) -> dict[str, Any]:
    """Normalize a scholarship dictionary into the standard card schema."""
    ref_today = today or date.today()

    deadline_display = str(raw.get("deadline") or "").strip()
    unconfirmed_placeholders = {"null", "none", "n/a", "na", "unknown", "tba", "not specified"}
    if (
        deadline_display.lower() in unconfirmed_placeholders
        or "~" in deadline_display
        or any(word in deadline_display.lower() for word in ("approx", "estimated", "usually"))
    ):
        deadline_display = ""
        deadline_iso = None
    else:
        deadline_iso = raw.get("deadline_iso")

    if isinstance(deadline_iso, str) and not parse_iso_date(deadline_iso):
        deadline_iso = None
    if not deadline_iso:
        deadline_iso = infer_deadline_iso(deadline_display, today=ref_today)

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

    last_verified = str(raw.get("last_verified") or ref_today.isoformat()).strip()
    is_outdated = is_verification_outdated(last_verified, today=ref_today)

    return {
        "name": str(raw.get("name") or "Untitled Scholarship").strip(),
        "provider": str(raw.get("provider") or "").strip(),
        "country": str(raw.get("country") or "").strip(),
        "degree_levels": str(raw.get("degree_levels") or "").strip(),
        "funding_type": _normalize_funding_type(raw.get("funding_type")),
        "eligibility": str(
            raw.get("eligibility") or "See official website for full eligibility criteria."
        ).strip(),
        "required_documents": _normalize_documents(raw.get("required_documents")),
        "deadline": deadline_display,
        "deadline_iso": deadline_iso,
        "days_remaining": days_remaining,
        "urgency_status": urgency_status,
        "is_urgent": is_urgent,
        "is_closing_soon": is_closing_soon,
        "is_expired": is_expired,
        "last_verified": last_verified,
        "is_outdated": is_outdated,
        "official_url": _normalize_url(raw.get("official_url")),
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
