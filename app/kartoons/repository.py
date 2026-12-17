"""Mongo reads for the Kartoons catalog. Live fetches stay in live_client."""

from __future__ import annotations

import math
import re
from typing import Any

from app.db import COLLECTIONS, get_db
from app.kartoons.normalize import normalize_title, sanitize_kartoons_doc

SHOWS = "KARTOONS_SHOWS"
MOVIES = "KARTOONS_MOVIES"
EPISODES = "KARTOONS_EPISODES"


def _col(name: str):
    return get_db()[COLLECTIONS[name]]


def _has_art(doc: dict) -> bool:
    return bool((doc.get("image") or "").strip() or (doc.get("coverImage") or "").strip())


def _sort_spec(sort: str) -> list[tuple[str, int]]:
    if sort == "latest":
        return [("startYear", -1), ("releaseYear", -1), ("slug", 1)]
    return [("featured", -1), ("rating", -1), ("startYear", -1), ("releaseYear", -1), ("slug", 1)]


def list_catalog(kind: str, *, page: int, limit: int, category: str = "", sort: str = "top") -> dict:
    col_name = SHOWS if kind == "show" else MOVIES
    flt: dict[str, Any] = {}
    if category.strip():
        flt["category"] = {"$regex": f"^{re.escape(category.strip())}$", "$options": "i"}
    col = _col(col_name)
    total = col.count_documents(flt)
    docs = list(col.find(flt).sort(_sort_spec(sort)).skip((page - 1) * limit).limit(limit))
    cards = [sanitize_kartoons_doc(d, card=True, kind=kind) for d in docs if _has_art(d)]
    pages = math.ceil(total / limit) if total else 0
    return {
        "success": True,
        "data": cards,
        "pagination": {
            "page": page,
            "limit": limit,
            "total": total,
            "pages": pages,
            "totalPages": pages,
            "hasMore": page * limit < total,
        },
        "source": "db",
    }


def catalog_is_empty(kind: str, category: str = "") -> bool:
    col_name = SHOWS if kind == "show" else MOVIES
    flt: dict[str, Any] = {}
    if category.strip():
        flt["category"] = {"$regex": f"^{re.escape(category.strip())}$", "$options": "i"}
    return _col(col_name).count_documents(flt) == 0


def get_by_slug(kind: str, slug: str) -> dict | None:
    col_name = SHOWS if kind == "show" else MOVIES
    return _col(col_name).find_one({"slug": slug})


def episodes_for(slug: str, season_slug: str, season_number: int | None) -> list[dict]:
    ors: list[dict] = [{"seasonSlug": season_slug}]
    if season_number is not None:
        ors.append({"seasonNumber": season_number})
    docs = list(
        _col(EPISODES)
        .find({"showSlug": slug, "$or": ors})
        .sort([("episodeNumber", 1)])
    )
    return [sanitize_kartoons_doc(d, kind="episode") for d in docs]


def _score(search_title: str, nq: str, text_score: float) -> float:
    st = search_title or ""
    if st == nq:
        base = 100
    elif st.startswith(nq):
        base = 80
    elif nq and nq in st:
        base = 60
    else:
        base = 40 + min(text_score * 5, 10)
    return base


def search_catalog(q: str, *, kind: str = "all", limit: int = 20) -> list[dict]:
    nq = normalize_title(q)
    if len(nq) < 2:
        return []
    kinds = ["show", "movie"] if kind == "all" else [kind]
    found: dict[tuple[str, str], dict] = {}
    escaped = re.escape(nq)
    for item_kind in kinds:
        col = _col(SHOWS if item_kind == "show" else MOVIES)
        buckets = [
            list(col.find({"searchTitle": {"$regex": f"^{escaped}"}}).limit(40)),
            list(col.find({"searchTitle": {"$regex": escaped}}).limit(40)),
        ]
        try:
            buckets.append(
                list(
                    col.find(
                        {"$text": {"$search": q}},
                        {"score": {"$meta": "textScore"}},
                    )
                    .sort([("score", {"$meta": "textScore"})])
                    .limit(40)
                )
            )
        except Exception:
            pass
        for doc in (d for bucket in buckets for d in bucket):
            slug = doc.get("slug") or ""
            if not slug or not _has_art(doc):
                continue
            text_score = float(doc.get("score") or 0)
            score = _score(doc.get("searchTitle") or "", nq, text_score) + float(doc.get("rating") or 0) * 0.5
            key = (item_kind, slug)
            card = sanitize_kartoons_doc(doc, card=True, kind=item_kind)
            card["_score"] = score
            prev = found.get(key)
            if prev is None or score > prev["_score"]:
                found[key] = card
    ranked = sorted(found.values(), key=lambda c: (c["_score"], float(c.get("rating") or 0)), reverse=True)
    for card in ranked:
        card.pop("_score", None)
    return ranked[:limit]
