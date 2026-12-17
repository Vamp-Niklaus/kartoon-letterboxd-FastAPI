"""Shared Kartoons document cleanup. Never log token values from callers."""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from typing import Any

PERSONAL_KEYS = {
    "detailSynced",
    "detailSyncedAt",
    "detailPayloadFetched",
    "detailFetchedAt",
    "scrapedListAt",
    "createdInDbAt",
    "scrapedAt",
    "searchTitle",
    "watchStatus",
    "userRating",
    "watchlistStatus",
    "watchHistory",
}

CARD_KEYS = (
    "slug",
    "title",
    "image",
    "coverImage",
    "category",
    "rating",
    "startYear",
    "endYear",
    "releaseYear",
    "tags",
    "featured",
    "status",
    "episodeCount",
)

_STOP = {"the", "a", "an"}


def normalize_title(value: str | None) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = text.encode("ascii", "ignore").decode("ascii")
    text = text.lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    words = [w for w in text.split() if w not in _STOP]
    return " ".join(words).strip()


def clean_kartoons_payload(raw: dict | None) -> dict:
    """Move `_id` to `kartoonsId` and drop the scraping account's personal fields."""
    copy = dict(raw or {})
    kid = copy.pop("_id", None)
    if kid is not None:
        copy["kartoonsId"] = str(kid)
    for key in PERSONAL_KEYS:
        copy.pop(key, None)
    return copy


def _jsonify(value: Any) -> Any:
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return dt.isoformat()
    if isinstance(value, dict):
        return {k: _jsonify(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonify(v) for v in value]
    return value


def sanitize_kartoons_doc(doc: dict | None, *, card: bool = False, kind: str = "") -> dict:
    if not doc:
        return {}
    out = dict(doc)
    out.pop("_id", None)
    kid = out.pop("kartoonsId", None)
    for key in PERSONAL_KEYS:
        out.pop(key, None)
    if card:
        slim = {key: out.get(key) for key in CARD_KEYS if key in out}
        if kid is not None:
            slim["_id"] = str(kid)
        if kind:
            slim["type"] = kind
        return _jsonify(slim)
    if kid is not None:
        out["_id"] = str(kid)
    if kind and "type" not in out:
        out["type"] = kind
    return _jsonify(out)
