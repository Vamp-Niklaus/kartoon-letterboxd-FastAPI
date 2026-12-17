"""Additive Letterboxd reads used by Soulstash. These never start a scrape."""

from __future__ import annotations

import re
import time
from collections import defaultdict
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.db import COLLECTIONS, get_db
from app.letterboxd.list_service import serialize_doc
from app.routes.letterboxd_routes import _find_list_by_identifier

router = APIRouter(prefix="/api/letterboxd", tags=["letterboxd-support"])

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,150}$")
CARD_FIELDS = (
    "slug",
    "listSlug",
    "name",
    "owner",
    "directoryUser",
    "url",
    "expectedCount",
    "movieCount",
    "resolvedCount",
    "isComplete",
    "previewImages",
    "banner",
    "description",
    "category",
    "populated",
    "updatedAt",
)
_HITS: dict[str, list[float]] = defaultdict(list)


class LookupBody(BaseModel):
    slugs: list[str] = Field(default_factory=list)


class MapItem(BaseModel):
    slug: str
    tmdbId: int
    tmdbType: str = "movie"
    title: str = ""
    releaseYear: int | None = None
    source: str = "client-search"


class MapBatchBody(BaseModel):
    items: list[MapItem] = Field(default_factory=list)


def _card(doc: dict) -> dict:
    raw = serialize_doc(doc) or {}
    card = {key: raw.get(key) for key in CARD_FIELDS if key in raw}
    images = card.get("previewImages") or []
    card["previewImages"] = [img for img in images if img][:5]
    desc = card.get("description") or ""
    if len(desc) > 240:
        card["description"] = desc[:240]
    return card


def _film_card(item: dict) -> dict:
    return {
        "letterboxdSlug": item.get("letterboxdSlug") or item.get("slug") or "",
        "title": item.get("title") or "",
        "tmdbId": item.get("tmdbId"),
        "mediaType": item.get("media_type") or "Movie",
        "poster_path": item.get("poster_path") or "",
        "backdrop_path": item.get("backdrop_path") or "",
        "release_date": item.get("release_date") or "",
        "position": item.get("position"),
    }


def _rate_limit(request: Request) -> None:
    ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    recent = [t for t in _HITS[ip] if now - t < 60]
    if len(recent) >= 30:
        raise HTTPException(status_code=429, detail="Too many film map requests")
    recent.append(now)
    _HITS[ip] = recent


@router.get("/cards")
def list_cards(
    page: int = Query(1, ge=1),
    limit: int = Query(24, ge=1, le=60),
    q: str = "",
    directoryUser: str = "",
    onlyRendered: bool = True,
    complete: bool = False,
):
    col = get_db()[COLLECTIONS["LISTS_ONLY"]]
    query: dict = {}
    if onlyRendered:
        query["$or"] = [{"previewImages.0": {"$exists": True}}, {"banner": {"$nin": ["", None]}}]
    if directoryUser.strip():
        query["directoryUser"] = directoryUser.strip()
    if q.strip():
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        query["$and"] = query.get("$and", []) + [
            {"$or": [{"name": rx}, {"description": rx}, {"owner": rx}, {"directoryUser": rx}, {"slug": rx}, {"category": rx}]}
        ]
    if complete:
        query["isComplete"] = True
    total = col.count_documents(query)
    docs = list(
        col.find(query, {"movies": 0})
        .sort([("expectedCount", -1), ("updatedAt", -1)])
        .skip((page - 1) * limit)
        .limit(limit)
    )
    return {
        "page": page,
        "limit": limit,
        "total": total,
        "hasMore": page * limit < total,
        "cards": [_card(doc) for doc in docs],
    }


@router.get("/cards/{slug}/films")
def list_films(
    slug: str,
    page: int = Query(1, ge=1),
    limit: int = Query(60, ge=1, le=200),
    resolvedOnly: bool = False,
):
    doc = _find_list_by_identifier(slug)
    if not doc:
        raise HTTPException(status_code=404, detail="Letterboxd list not found")
    movies = doc.get("movies") or []
    start = (page - 1) * limit
    window = movies[start : start + limit]
    films = [_film_card(item) for item in window if isinstance(item, dict)]
    if resolvedOnly:
        films = [item for item in films if item.get("tmdbId")]
    total = int(doc.get("movieCount") or len(movies) or 0)
    return {
        "list": _card(doc),
        "page": page,
        "limit": limit,
        "total": total,
        "hasMore": start + limit < len(movies),
        "films": films,
    }


@router.post("/films/lookup")
def lookup_films(body: LookupBody):
    slugs = []
    for slug in body.slugs[:200]:
        clean = (slug or "").strip().lower()
        if SLUG_RE.match(clean):
            slugs.append(clean)
    if not slugs:
        return {"films": {}}
    docs = get_db()[COLLECTIONS["LETTERBOXD_FILMS"]].find(
        {"slug": {"$in": slugs}, "tmdbId": {"$ne": None}},
        {"slug": 1, "tmdbId": 1, "tmdbType": 1, "title": 1, "releaseYear": 1, "poster_path": 1, "tmdbSource": 1},
    )
    films = {}
    for doc in docs:
        films[doc["slug"]] = {
            "tmdbId": doc.get("tmdbId"),
            "tmdbType": doc.get("tmdbType") or "movie",
            "title": doc.get("title") or "",
            "releaseYear": doc.get("releaseYear"),
            "posterPath": doc.get("poster_path") or "",
            "source": doc.get("tmdbSource") or "resolver",
        }
    return {"films": films}


@router.post("/films/map-batch")
def map_batch(body: MapBatchBody, request: Request):
    _rate_limit(request)
    if len(body.items) > 100:
        raise HTTPException(status_code=422, detail="at most 100 items")
    col = get_db()[COLLECTIONS["LETTERBOXD_FILMS"]]
    written = 0
    skipped = 0
    now = datetime.now(timezone.utc)
    for item in body.items:
        slug = item.slug.strip().lower()
        if not SLUG_RE.match(slug) or item.tmdbId <= 0 or item.tmdbType not in {"movie", "tv"}:
            raise HTTPException(status_code=422, detail=f"invalid item {item.slug}")
        if item.releaseYear is not None and not (1870 <= item.releaseYear <= 2100):
            raise HTTPException(status_code=422, detail=f"invalid year for {slug}")
        if item.source not in {"film-page", "client-search"}:
            raise HTTPException(status_code=422, detail="invalid source")
        existing = col.find_one({"slug": slug}, {"tmdbId": 1, "tmdbSource": 1})
        if existing and existing.get("tmdbId"):
            stored = existing.get("tmdbSource") or "resolver"
            if not (item.source == "film-page" and stored == "client-search"):
                skipped += 1
                continue
        col.update_one(
            {"slug": slug},
            {
                "$set": {
                    "slug": slug,
                    "tmdbId": item.tmdbId,
                    "tmdbType": item.tmdbType,
                    "tmdbSource": item.source,
                    "title": item.title,
                    "releaseYear": item.releaseYear,
                    "updatedAt": now,
                }
            },
            upsert=True,
        )
        written += 1
    return {"ok": True, "written": written, "skipped": skipped}
