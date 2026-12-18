"""FastAPI backend for the Scholarship Finder AI web application."""

from __future__ import annotations

import json
import logging
import queue
import threading
from pathlib import Path
from typing import Iterator, Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from config import get_groq_api_key, get_openrouter_api_key, get_serper_api_key
from llm_client import AllLLMProvidersFailedError
from pakistan_scholarships import get_pakistan_scholarships
from search_agent import ScholarshipSearchQuery, find_scholarships

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(
    title="Scholarship Finder AI — Pakistan",
    description="AI-powered scholarship discovery tool for Pakistani students.",
    version="1.0.0",
)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class SearchRequest(BaseModel):
    """Validated input schema for scholarship searches."""

    degree_level: Literal["BS", "MS", "PhD"]
    field_of_study: str = Field(..., min_length=2, max_length=120)
    target_country: str = Field(..., min_length=2, max_length=80)
    university: str = Field(default="", max_length=120)
    cgpa: float | None = Field(default=None, ge=0.0, le=4.0)
    ielts_score: float | None = Field(default=None, ge=0.0, le=9.0)

    @field_validator("field_of_study", "target_country", "university", mode="before")
    @classmethod
    def strip_text(cls, value: object) -> str:
        """Trim surrounding whitespace on text fields."""
        return str(value or "").strip()


def _format_search_response(payload: SearchRequest, result: dict) -> dict[str, object]:
    """Build standard API response payload from find_scholarships output."""
    return {
        "query": payload.model_dump(),
        "count": len(result["scholarships"]),
        "provider": result["provider"],
        "model": result["model"],
        "fallback_used": result["fallback_used"],
        "search_sources_count": result["search_sources_count"],
        "search_provider": result.get("search_provider", "serper"),
        "search_warning": result.get("search_warning", ""),
        "serper_quota_exceeded": bool(result.get("serper_quota_exceeded")),
        "serper_credits_used": int(result.get("serper_credits_used", 0)),
        "cache_hits": int(result.get("cache_hits", 0)),
        "broadened": result["broadened"],
        "broadened_steps": result["broadened_steps"],
        "broadened_summary": result["broadened_summary"],
        "official_country_program": result["official_country_program"],
        "url_trace": result.get("url_trace", []),
        "retry_after": result.get("retry_after"),
        "ai_limit_reached": bool(result.get("ai_limit_reached")),
        "no_results_after_broadening": result["no_results_after_broadening"],
        "no_results_message": result["no_results_message"],
        "scholarships": result["scholarships"],
    }


@app.get("/", include_in_schema=False)
def serve_home() -> FileResponse:
    """Serve the main Scholarship Finder AI web interface."""
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Frontend index.html not found.")
    return FileResponse(index_path)


@app.get("/api/health")
def health_check() -> dict[str, bool]:
    """Return service and key readiness strictly as booleans (never expose secrets)."""
    or_key = get_openrouter_api_key(required=False)
    or_configured = bool(or_key) and not or_key.lower().startswith("your_") and "placeholder" not in or_key.lower()
    return {
        "ok": True,
        "groq_configured": bool(get_groq_api_key(required=False)),
        "openrouter_configured": or_configured,
        "serper_configured": bool(get_serper_api_key(required=False)),
        "ddgs_fallback_available": True,
    }


@app.get("/api/pakistan-scholarships")
def pakistan_scholarships_endpoint() -> dict[str, object]:
    """Return live official Pakistan-specific scholarships sorted by deadline."""
    try:
        programs = get_pakistan_scholarships()
    except Exception as exc:
        logger.exception("Failed to load Pakistan scholarships from official pages")
        raise HTTPException(
            status_code=502,
            detail="Could not load programmes",
        ) from exc

    return {
        "count": len(programs),
        "scholarships": programs,
    }


@app.post("/api/search")
def search_scholarships_endpoint(payload: SearchRequest) -> dict[str, object]:
    """Search official pages for matching scholarships and return deadline-sorted cards."""
    query = ScholarshipSearchQuery(
        degree_level=payload.degree_level,
        field_of_study=payload.field_of_study,
        target_country=payload.target_country,
        university=payload.university,
        cgpa=payload.cgpa,
        ielts_score=payload.ielts_score,
    )
    try:
        result = find_scholarships(query)
    except AllLLMProvidersFailedError as exc:
        logger.warning("All LLM providers failed for %s: %s", payload.model_dump(), exc.user_message)
        raise HTTPException(
            status_code=429,
            detail=exc.user_message,
            headers={"Retry-After": exc.retry_after} if exc.retry_after else None,
        ) from exc
    except Exception as exc:
        logger.exception("Scholarship search failed for %s", payload.model_dump())
        raise HTTPException(
            status_code=502,
            detail=f"Unable to complete scholarship search right now: {exc}",
        ) from exc

    return _format_search_response(payload, result)


@app.post("/api/search/stream")
def search_scholarships_stream_endpoint(payload: SearchRequest) -> StreamingResponse:
    """Stream real backend search stages as NDJSON followed by the final search result."""
    query = ScholarshipSearchQuery(
        degree_level=payload.degree_level,
        field_of_study=payload.field_of_study,
        target_country=payload.target_country,
        university=payload.university,
        cgpa=payload.cgpa,
        ielts_score=payload.ielts_score,
    )

    events_queue: queue.Queue[dict[str, object] | None] = queue.Queue()

    def on_progress(stage: str, message: str) -> None:
        events_queue.put({"type": "progress", "stage": stage, "message": message})

    def worker() -> None:
        try:
            result = find_scholarships(query, progress_callback=on_progress)
            events_queue.put(
                {"type": "result", "data": _format_search_response(payload, result)}
            )
        except AllLLMProvidersFailedError as exc:
            logger.warning("Streaming search AI limit reached for %s: %s", payload.model_dump(), exc.user_message)
            events_queue.put(
                {
                    "type": "error",
                    "detail": exc.user_message,
                    "retry_after": exc.retry_after,
                }
            )
        except Exception as exc:
            logger.exception("Streaming scholarship search failed for %s", payload.model_dump())
            events_queue.put(
                {
                    "type": "error",
                    "detail": f"Unable to complete scholarship search right now: {exc}",
                }
            )
        finally:
            events_queue.put(None)

    threading.Thread(target=worker, daemon=True).start()

    def event_stream() -> Iterator[str]:
        while True:
            item = events_queue.get()
            if item is None:
                break
            yield json.dumps(item) + "\n"

    return StreamingResponse(event_stream(), media_type="application/x-ndjson")
