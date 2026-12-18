"""Live official-page fetcher with curated fallback for the 6 Pakistan flagship programmes."""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from typing import Any

from config import BASE_DIR
from llm_client import AllLLMProvidersFailedError, generate_completion
from scholarship_schema import (
    MISSING_INFO_TEXT,
    UNCONFIRMED_DEADLINE_TEXT,
    filter_active_scholarships,
    normalize_scholarship,
    sort_scholarships_by_deadline,
)
from search_agent import (
    _extract_json_payload,
    _load_cached_entry,
    _normalize_lookup_url,
    _save_cached_entry,
    extract_source_snippet,
    fetch_pages_batch,
)

logger = logging.getLogger(__name__)

PAKISTAN_FLAGSHIP_PROGRAMS: tuple[dict[str, str], ...] = (
    {
        "name": "HEC Scholarships",
        "provider": "Higher Education Commission (HEC) Pakistan",
        "country": "Pakistan",
        "degree_levels": "BS / MS / PhD",
        "funding_type": "Fully Funded",
        "official_url": "https://www.hec.gov.pk/english/scholarshipsgrants/Pages/default.aspx",
    },
    {
        "name": "Fulbright Scholarship (USEFP)",
        "provider": "USEFP — United States Educational Foundation in Pakistan",
        "country": "United States",
        "degree_levels": "MS / PhD",
        "funding_type": "Fully Funded",
        "official_url": "https://www.usefp.org/scholarships/fulbright-degree.cfm",
    },
    {
        "name": "Chevening Scholarship",
        "provider": "UK Foreign, Commonwealth & Development Office",
        "country": "United Kingdom",
        "degree_levels": "MS",
        "funding_type": "Fully Funded",
        "official_url": "https://www.chevening.org/scholarship/pakistan/",
    },
    {
        "name": "DAAD Scholarships",
        "provider": "German Academic Exchange Service (DAAD)",
        "country": "Germany",
        "degree_levels": "MS / PhD",
        "funding_type": "Fully Funded",
        "official_url": "https://www.daad.de/en/studying-in-germany/scholarships/daad-scholarships/",
    },
    {
        "name": "Commonwealth Scholarships",
        "provider": "Commonwealth Scholarship Commission (UK)",
        "country": "United Kingdom",
        "degree_levels": "MS",
        "funding_type": "Fully Funded",
        "official_url": "https://cscuk.fcdo.gov.uk/scholarships/commonwealth-masters-scholarships/",
    },
    {
        "name": "Erasmus Mundus Joint Masters",
        "provider": "European Union (Erasmus+)",
        "country": "Europe",
        "degree_levels": "MS",
        "funding_type": "Fully Funded",
        "official_url": "https://erasmus-plus.ec.europa.eu/opportunities/opportunities-for-individuals/students/erasmus-mundus-joint-masters",
    },
)

PAKISTAN_PORTAL_URLS: tuple[str, ...] = tuple(p["official_url"] for p in PAKISTAN_FLAGSHIP_PROGRAMS)

DEFAULT_PAKISTAN_CACHE_PATH = BASE_DIR / ".cache" / "pakistan_cache.json"


def _build_curated_fallback_card(program: dict[str, str], *, today: date) -> dict[str, Any]:
    """Build a safe fallback card with unverified last_verified=None when live fetch/LLM fails."""
    return normalize_scholarship(
        {
            "name": program["name"],
            "provider": program["provider"],
            "country": program["country"],
            "degree_levels": program["degree_levels"],
            "funding_type": program["funding_type"],
            "eligibility": MISSING_INFO_TEXT,
            "required_documents": [MISSING_INFO_TEXT],
            "deadline": UNCONFIRMED_DEADLINE_TEXT,
            "deadline_iso": None,
            "last_verified": None,
            "official_url": program["official_url"],
            "source_url": program["official_url"],
            "source_snippet": "",
            "eligibility_match": False,
        },
        today=today,
    )


def _build_pakistan_extraction_messages(
    fetched_pages: list[dict[str, str]],
    *,
    today: date,
) -> list[dict[str, str]]:
    """Prompt the LLM to extract cards strictly from the fetched official Pakistan pages."""
    pages_block = "\n\n".join(
        f"=== PAGE {idx} ===\n"
        f"URL: {p['url']}\n"
        f"Page Title: {p['title']}\n"
        f"Page H1: {p['h1']}\n"
        f"Page Text:\n{p['text'][:1600]}"
        for idx, p in enumerate(fetched_pages, start=1)
    )

    system_prompt = (
        "You are an expert Scholarship Advisor for Pakistani students. "
        "Return ONLY valid JSON with a top-level key 'scholarships' containing EXACTLY ONE card for EACH of the provided Official Pages. "
        "STRICT RULES:\n"
        "1. Extract every detail ONLY from the provided Page Text.\n"
        "2. 'name' MUST be the clean scholarship programme name from the page WITHOUT any trailing site/brand suffix like ' | Chevening' or ' - DAAD'.\n"
        f"3. If eligibility or required_documents are NOT explicitly stated in Page Text, set eligibility to '{MISSING_INFO_TEXT}' "
        f"and required_documents to ['{MISSING_INFO_TEXT}']. NEVER invent generic documents.\n"
        f"4. DEADLINE RULE: Set deadline_iso (YYYY-MM-DD) ONLY if an explicit active/upcoming closing date is confirmed in Page Text "
        f"(relative to Today's Date: {today.isoformat()}). If the cycle is closed, varies by programme, or has no confirmed upcoming date, "
        f"set deadline to '{UNCONFIRMED_DEADLINE_TEXT}' and deadline_iso to null. NEVER use '~' or guess.\n"
        "5. 'official_url' MUST be copied verbatim from one of the provided URL fields. Return a card for every single URL provided.\n"
        "Every object inside 'scholarships' MUST have:\n"
        "- name (string)\n"
        "- provider (string)\n"
        "- country (string)\n"
        "- degree_levels (string, e.g. 'BS / MS / PhD' or 'MS / PhD' if stated on page, else '')\n"
        "- funding_type ('Fully Funded' or 'Partial')\n"
        "- eligibility (string)\n"
        "- required_documents (array of strings)\n"
        "- deadline (string)\n"
        "- deadline_iso (string YYYY-MM-DD or null)\n"
        "- official_url (string)"
    )

    user_prompt = (
        f"Today's Date: {today.isoformat()}\n\n"
        f"Fetched Official Pages ({len(fetched_pages)} total — return {len(fetched_pages)} items):\n{pages_block}\n\n"
        "Return ONLY the JSON object."
    )

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def _extract_cards_from_pages(
    pages: list[dict[str, str]],
    *,
    today: date,
) -> list[dict[str, Any]]:
    """Run LLM extraction on a small batch of fetched pages and ground against page URLs."""
    if not pages:
        return []
    pages_by_url = {_normalize_lookup_url(p["url"]): p for p in pages}
    messages = _build_pakistan_extraction_messages(pages, today=today)
    llm_result = generate_completion(
        messages,
        temperature=0.1,
        max_tokens=4096,
        json_mode=True,
    )
    raw_items = _extract_json_payload(llm_result.content)

    extracted: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for raw_item in raw_items:
        norm_url = _normalize_lookup_url(str(raw_item.get("official_url") or ""))
        page = pages_by_url.get(norm_url)
        if page is None or norm_url in seen_urls:
            continue
        seen_urls.add(norm_url)

        item_copy = dict(raw_item)
        if not str(item_copy.get("name") or "").strip():
            item_copy["name"] = page["h1"] or page["title"]
        if "hec.gov.pk" in page["url"] and "default.aspx" in page["url"].lower():
            item_copy["name"] = page["title"] or "HEC Scholarships"
        item_copy["official_url"] = page["url"]
        item_copy["source_url"] = page["url"]
        item_copy["source_snippet"] = extract_source_snippet(page["text"])
        item_copy["last_verified"] = page["last_verified"]
        item_copy["eligibility_match"] = True
        extracted.append(normalize_scholarship(item_copy, page_text=page["text"], today=today))
    return extracted


def get_pakistan_scholarships(
    *,
    today: date | None = None,
    cache_path: Path | None = None,
    use_cache: bool = True,
) -> list[dict[str, Any]]:
    """Return all 6 flagship Pakistan scholarships using 24h cache, live pages, and curated fallback."""
    ref_today = today or date.today()
    cache_file = cache_path or DEFAULT_PAKISTAN_CACHE_PATH
    cache_key = "pakistan_flagship_v5"

    if use_cache:
        cached = _load_cached_entry(cache_key, cache_path=cache_file)
        if (
            isinstance(cached, list)
            and len(cached) == len(PAKISTAN_PORTAL_URLS)
            and all(isinstance(item, dict) and item.get("official_url") for item in cached)
        ):
            normalized = [normalize_scholarship(item, today=ref_today) for item in cached]
            return sort_scholarships_by_deadline(normalized)

    try:
        fetched_pages = fetch_pages_batch(list(PAKISTAN_PORTAL_URLS), max_pages=6)
    except Exception as exc:
        logger.warning("Failed to fetch official Pakistan portal pages: %s", exc)
        fetched_pages = []

    fetched_urls = {_normalize_lookup_url(p["url"]) for p in fetched_pages}
    for url in PAKISTAN_PORTAL_URLS:
        if _normalize_lookup_url(url) not in fetched_urls:
            logger.warning("Pakistan programme page could not be fetched; using curated fallback for %s", url)

    cards_by_url: dict[str, dict[str, Any]] = {}
    llm_exhausted = False
    if fetched_pages:
        batch_size = max(3, (len(fetched_pages) + 1) // 2)
        for start in range(0, len(fetched_pages), batch_size):
            batch = fetched_pages[start : start + batch_size]
            try:
                for card in _extract_cards_from_pages(batch, today=ref_today):
                    norm = _normalize_lookup_url(card["official_url"])
                    if norm not in cards_by_url and not card.get("is_expired"):
                        cards_by_url[norm] = card
            except AllLLMProvidersFailedError as exc:
                logger.warning("LLM providers exhausted for Pakistan batch: %s", exc)
                llm_exhausted = True
                break
            except Exception as exc:
                logger.warning("LLM extraction failed for Pakistan batch (%s): %s", [p["url"] for p in batch], exc)

        # Retry any fetched official page omitted by the initial batch calls in 1 single call.
        if not llm_exhausted:
            missing_pages = [
                p for p in fetched_pages if _normalize_lookup_url(p["url"]) not in cards_by_url
            ]
            if missing_pages:
                try:
                    for card in _extract_cards_from_pages(missing_pages, today=ref_today):
                        norm = _normalize_lookup_url(card["official_url"])
                        if norm not in cards_by_url and not card.get("is_expired"):
                            cards_by_url[norm] = card
                except Exception as exc:
                    logger.warning("LLM retry failed for omitted Pakistan pages (%s): %s", [p["url"] for p in missing_pages], exc)

    # If LLM daily limit was hit while cache expired, prefer previously saved 6-card snapshot if available.
    if llm_exhausted and not cards_by_url and use_cache:
        stale_cached = _load_cached_entry(cache_key, cache_path=cache_file, max_age=None)
        if (
            isinstance(stale_cached, list)
            and len(stale_cached) == len(PAKISTAN_PORTAL_URLS)
            and all(isinstance(item, dict) and item.get("official_url") for item in stale_cached)
        ):
            return sort_scholarships_by_deadline(
                [normalize_scholarship(item, today=ref_today) for item in stale_cached]
            )

    # Guarantee all 6 flagship programmes are returned even if live fetch/LLM failed for one or all.
    all_cards: list[dict[str, Any]] = []
    for program in PAKISTAN_FLAGSHIP_PROGRAMS:
        norm = _normalize_lookup_url(program["official_url"])
        card = cards_by_url.get(norm)
        if card is None:
            card = _build_curated_fallback_card(program, today=ref_today)
        all_cards.append(card)

    sorted_cards = sort_scholarships_by_deadline(filter_active_scholarships(all_cards))

    # Cache 24h whenever all 6 programmes are returned (even if some pages failed live fetch).
    if use_cache and len(sorted_cards) == len(PAKISTAN_FLAGSHIP_PROGRAMS) and not llm_exhausted:
        _save_cached_entry(cache_key, sorted_cards, cache_path=cache_file)

    return sorted_cards
