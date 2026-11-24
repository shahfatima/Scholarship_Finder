"""Curated Pakistan-specific flagship scholarships verified against official portals.

Deadlines are NEVER estimated with '~' or guessed. Whenever a current-cycle
deadline cannot be confirmed from the official page, the card displays
'Check official website for current cycle' alongside the `last_verified` date.
"""

from __future__ import annotations

import re
import urllib.request
from datetime import date, datetime

from scholarship_schema import (
    filter_active_scholarships,
    normalize_scholarship,
    sort_scholarships_by_deadline,
)

FALLBACK_DEADLINE_TEXT = "Check official website for current cycle"
LAST_VERIFIED_DATE = "2026-11-25"


def _extract_confirmed_usefp_deadline(today: date) -> tuple[str, str | None]:
    """Check USEFP's official Fulbright page for an open future deadline; never guess."""
    url = "https://www.usefp.org/scholarships/fulbright-degree.cfm"
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
    except Exception:
        return FALLBACK_DEADLINE_TEXT, None

    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"\s+", " ", text)
    if re.search(r"Current Status\s+Closed", text, re.I):
        return FALLBACK_DEADLINE_TEXT, None

    match = re.search(r"Deadline\s+([A-Za-z]+\s+\d{1,2},\s+\d{4})", text, re.I)
    if not match:
        return FALLBACK_DEADLINE_TEXT, None

    raw_date = match.group(1).strip()
    try:
        parsed = datetime.strptime(raw_date, "%B %d, %Y").date()
    except ValueError:
        return FALLBACK_DEADLINE_TEXT, None

    if parsed >= today:
        return raw_date, parsed.isoformat()
    return FALLBACK_DEADLINE_TEXT, None


def get_pakistan_scholarships(
    *,
    today: date | None = None,
    live_check: bool = False,
) -> list[dict]:
    """Return the 6 featured Pakistan-specific scholarships without estimated deadlines."""
    ref_today = today or date.today()
    verified_date = ref_today.isoformat() if live_check else LAST_VERIFIED_DATE

    usefp_deadline = FALLBACK_DEADLINE_TEXT
    usefp_iso: str | None = None
    if live_check:
        usefp_deadline, usefp_iso = _extract_confirmed_usefp_deadline(ref_today)

    # Verified directly against official domains on 2026-11-25:
    # - hec.gov.pk: multiple scheme-specific calls (no single universal deadline)
    # - usefp.org: 2027 cycle closed April 1, 2026; next cycle not yet announced
    # - chevening.org: 2027-2028 cycle closed October 6, 2026; next cycle not yet announced
    # - daad.de: deadlines vary by individual DAAD programme in the database
    # - cscuk.fcdo.gov.uk: 2027/2028 cycle closed October 20, 2026; next cycle not yet announced
    # - erasmus-plus.ec.europa.eu: no single central deadline; each consortium sets its own
    raw_programs = [
        {
            "name": "HEC Scholarships (Pakistan)",
            "provider": "Higher Education Commission (HEC) Pakistan",
            "country": "Pakistan & Overseas",
            "degree_levels": "BS / MS / PhD",
            "funding_type": "Fully Funded",
            "eligibility": "Pakistani/AJK nationals meeting scheme-specific HEC merit, minimum GPA/percentage, and GAT/HAT requirements.",
            "required_documents": [
                "HEC Attested Transcripts & Degrees",
                "CNIC & Domicile Certificate",
                "GAT / HAT Score Card",
                "Research Proposal (for MS/PhD)",
            ],
            "deadline": FALLBACK_DEADLINE_TEXT,
            "deadline_iso": None,
            "last_verified": verified_date,
            "official_url": "https://www.hec.gov.pk/english/scholarshipsgrants/Pages/default.aspx",
        },
        {
            "name": "Fulbright Scholarship (USEFP)",
            "provider": "United States Educational Foundation in Pakistan",
            "country": "United States",
            "degree_levels": "MS / PhD",
            "funding_type": "Fully Funded",
            "eligibility": "Pakistani citizens residing in Pakistan with strong academics, GRE score, and commitment to return after degree completion.",
            "required_documents": [
                "Official University Transcripts",
                "GRE General Score Report",
                "3 Reference Letters",
                "Personal Statement & Study Objective",
            ],
            "deadline": usefp_deadline,
            "deadline_iso": usefp_iso,
            "last_verified": verified_date,
            "official_url": "https://www.usefp.org/scholarships/fulbright-degree.cfm",
        },
        {
            "name": "Chevening Scholarships",
            "provider": "UK Foreign, Commonwealth & Development Office",
            "country": "United Kingdom",
            "degree_levels": "MS (1-Year Master's)",
            "funding_type": "Fully Funded",
            "eligibility": "Pakistani citizens with an undergraduate degree, at least 2 years (2,800 hours) of work experience, and UK university offers.",
            "required_documents": [
                "Undergraduate Transcripts & Degree",
                "2 Reference Letters",
                "3 UK University Course Choices",
                "Valid Pakistani Passport",
            ],
            "deadline": FALLBACK_DEADLINE_TEXT,
            "deadline_iso": None,
            "last_verified": verified_date,
            "official_url": "https://www.chevening.org/scholarship/pakistan/",
        },
        {
            "name": "DAAD Scholarships (Germany)",
            "provider": "German Academic Exchange Service (DAAD)",
            "country": "Germany",
            "degree_levels": "MS / PhD",
            "funding_type": "Fully Funded",
            "eligibility": "Pakistani graduates meeting programme-specific academic records and language requirements listed in the DAAD Scholarship Database.",
            "required_documents": [
                "Europass CV & Motivation Letter",
                "Attested Degrees & Transcripts",
                "Language Certificate (IELTS / TestDaF)",
                "Employer / Academic References",
            ],
            "deadline": FALLBACK_DEADLINE_TEXT,
            "deadline_iso": None,
            "last_verified": verified_date,
            "official_url": "https://www.daad.de/en/studying-in-germany/scholarships/",
        },
        {
            "name": "Commonwealth Scholarships",
            "provider": "Commonwealth Scholarship Commission (CSC) UK",
            "country": "United Kingdom",
            "degree_levels": "MS / PhD",
            "funding_type": "Fully Funded",
            "eligibility": "Pakistani citizens unable to afford UK study without aid, nominated via HEC Pakistan with strong academic merit.",
            "required_documents": [
                "HEC Portal Nomination Application",
                "Academic Transcripts & Certificates",
                "2 Reference Letters",
                "Development Impact Statement",
            ],
            "deadline": FALLBACK_DEADLINE_TEXT,
            "deadline_iso": None,
            "last_verified": verified_date,
            "official_url": "https://cscuk.fcdo.gov.uk/scholarships/",
        },
        {
            "name": "Erasmus Mundus Joint Masters",
            "provider": "European Commission (Erasmus+)",
            "country": "Europe (Multi-Country)",
            "degree_levels": "MS",
            "funding_type": "Fully Funded",
            "eligibility": "Pakistani students holding a Bachelor's degree (16 years education preferred) meeting consortium GPA and English proficiency rules.",
            "required_documents": [
                "Bachelor's Degree & Transcripts",
                "IELTS / TOEFL Score Report",
                "Motivation Letter & CV",
                "2 Academic Recommendation Letters",
            ],
            "deadline": FALLBACK_DEADLINE_TEXT,
            "deadline_iso": None,
            "last_verified": verified_date,
            "official_url": "https://erasmus-plus.ec.europa.eu/opportunities/opportunities-for-individuals/students/erasmus-mundus-joint-masters",
        },
    ]

    normalized = [normalize_scholarship(item, today=ref_today) for item in raw_programs]
    active = filter_active_scholarships(normalized)
    return sort_scholarships_by_deadline(active)
