"""FastAPI backend for the Scholarship Finder AI web application."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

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


@app.get("/", include_in_schema=False)
def serve_home() -> FileResponse:
    """Serve the main Scholarship Finder AI web interface."""
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Frontend index.html not found.")
    return FileResponse(index_path)


@app.get("/api/health")
def health_check() -> dict[str, str]:
    """Return service health status."""
    return {"status": "ok"}


@app.get("/api/pakistan-scholarships")
def pakistan_scholarships_endpoint() -> dict[str, object]:
    """Return curated Pakistan-specific scholarships sorted by deadline."""
    programs = get_pakistan_scholarships()
    return {
        "count": len(programs),
        "scholarships": programs,
    }


@app.post("/api/search")
def search_scholarships_endpoint(payload: SearchRequest) -> dict[str, object]:
    """Search the web for matching scholarships and return deadline-sorted cards."""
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
    except Exception as exc:
        logger.exception("Scholarship search failed for %s", payload.model_dump())
        raise HTTPException(
            status_code=502,
            detail=f"Unable to complete scholarship search right now: {exc}",
        ) from exc

    return {
        "query": payload.model_dump(),
        "count": len(result["scholarships"]),
        "provider": result["provider"],
        "model": result["model"],
        "fallback_used": result["fallback_used"],
        "search_sources_count": result["search_sources_count"],
        "broadened": result["broadened"],
        "broadened_steps": result["broadened_steps"],
        "broadened_summary": result["broadened_summary"],
        "official_country_program": result["official_country_program"],
        "no_results_after_broadening": result["no_results_after_broadening"],
        "no_results_message": result["no_results_message"],
        "scholarships": result["scholarships"],
    }
