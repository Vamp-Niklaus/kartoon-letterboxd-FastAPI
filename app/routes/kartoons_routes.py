"""Kartoons-compatible read API. Catalog misses fall through to the live API once."""

from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Query
from fastapi.responses import JSONResponse

from app.kartoons.live_client import (
    KartoonsLiveError,
    fetch_detail_once,
    fetch_episodes_once,
    refresh_show_background,
    resolve_streams,
)
from app.kartoons.normalize import normalize_title, sanitize_kartoons_doc
from app.kartoons.repository import (
    catalog_is_empty,
    episodes_for,
    get_by_slug,
    list_catalog,
    search_catalog,
)

router = APIRouter(prefix="/api/kartoons", tags=["kartoons"])

STALE_HOURS = float(os.getenv("KARTOONS_STALE_HOURS", "72") or "72")
_COMPLETED = {"completed", "ended", "finished", "canceled", "cancelled"}


def _err(status: int, message: str) -> JSONResponse:
    return JSONResponse({"success": False, "message": message}, status_code=status)


def _cache(body: dict, seconds: int) -> JSONResponse:
    return JSONResponse(body, headers={"Cache-Control": f"public, max-age={seconds}"})


def _stale_show(doc: dict) -> bool:
    status = str(doc.get("status") or "").strip().lower()
    if status in _COMPLETED:
        return False
    synced = doc.get("detailSyncedAt")
    if not isinstance(synced, datetime):
        return True
    if synced.tzinfo is None:
        synced = synced.replace(tzinfo=timezone.utc)
    return synced < datetime.now(timezone.utc) - timedelta(hours=STALE_HOURS)


@router.get("/resolve-stream")
def resolve_stream(type: str = "movie", id: str = "", slug: str = ""):
    kind = "show" if type in {"series", "tv", "show"} else "movie"
    target = (id or "").strip()
    if not target and slug.strip():
        doc = fetch_detail_once(kind, slug.strip()) or {}
        target = str(doc.get("kartoonsId") or doc.get("_id") or "").strip()
    if not target:
        return JSONResponse({"success": False, "error": "Missing id or slug", "streams": []}, status_code=400)
    try:
        streams = resolve_streams("series" if kind == "show" else "movie", target)
    except KartoonsLiveError as exc:
        status = exc.status if exc.status in {400, 401, 404, 502} else 502
        return JSONResponse({"success": False, "streams": []}, status_code=status)
    return {"success": True, "streams": streams}


@router.get("/search")
def search(q: str = "", type: str = "all", limit: int = Query(20, ge=1, le=40)):
    kind = type if type in {"all", "show", "movie"} else "all"
    data = search_catalog(q, kind=kind, limit=limit) if len(normalize_title(q)) >= 2 else []
    return _cache({"success": True, "query": q, "data": data}, 60)


@router.get("/shows")
def list_shows(
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=50),
    category: str = "",
    search: str = "",
    sort: str = "top",
):
    if search.strip():
        data = search_catalog(search, kind="show", limit=limit)
        return _cache(
            {
                "success": True,
                "data": data,
                "pagination": {
                    "page": 1,
                    "limit": limit,
                    "total": len(data),
                    "pages": 1 if data else 0,
                    "totalPages": 1 if data else 0,
                    "hasMore": False,
                },
                "source": "db",
            },
            60,
        )
    if catalog_is_empty("show", category):
        return _err(404, "kartoons shows catalog is empty")
    return _cache(list_catalog("show", page=page, limit=limit, category=category, sort=sort if sort == "latest" else "top"), 300)


@router.get("/movies")
def list_movies(
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=50),
    category: str = "",
    search: str = "",
    sort: str = "top",
):
    if search.strip():
        data = search_catalog(search, kind="movie", limit=limit)
        return _cache(
            {
                "success": True,
                "data": data,
                "pagination": {
                    "page": 1,
                    "limit": limit,
                    "total": len(data),
                    "pages": 1 if data else 0,
                    "totalPages": 1 if data else 0,
                    "hasMore": False,
                },
                "source": "db",
            },
            60,
        )
    if catalog_is_empty("movie", category):
        return _err(404, "kartoons movies catalog is empty")
    return _cache(list_catalog("movie", page=page, limit=limit, category=category, sort=sort if sort == "latest" else "top"), 300)


@router.get("/shows/{slug}/season/{season_slug}/all-episodes")
def show_episodes(slug: str, season_slug: str):
    match = re.search(r"season-(\d+)", season_slug or "")
    season_number = int(match.group(1)) if match else None
    rows = episodes_for(slug, season_slug, season_number)
    source = "db"
    if not rows:
        fetch_episodes_once(slug, season_slug)
        rows = episodes_for(slug, season_slug, season_number)
        source = "live"
    if not rows:
        return _err(404, "episodes not found")
    return _cache({"success": True, "data": rows, "source": source}, 300)


@router.get("/shows/{slug}")
def show_detail(slug: str, background: BackgroundTasks):
    doc = get_by_slug("show", slug)
    source = "db"
    if not doc:
        doc = fetch_detail_once("show", slug)
        source = "live"
    if not doc:
        return _err(404, "show not found")
    if source == "db" and _stale_show(doc):
        background.add_task(refresh_show_background, slug)
    return _cache(
        {
            "success": True,
            "data": sanitize_kartoons_doc(doc, kind="show"),
            "related": doc.get("related") or [],
            "source": source,
        },
        600,
    )


@router.get("/movies/{slug}")
def movie_detail(slug: str):
    doc = get_by_slug("movie", slug)
    source = "db"
    if not doc:
        doc = fetch_detail_once("movie", slug)
        source = "live"
    if not doc:
        return _err(404, "movie not found")
    return _cache(
        {
            "success": True,
            "data": sanitize_kartoons_doc(doc, kind="movie"),
            "related": doc.get("related") or [],
            "source": source,
        },
        600,
    )
