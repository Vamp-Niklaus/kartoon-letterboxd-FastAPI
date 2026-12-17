"""A list is complete when nearly all of its films were scraped and matched to TMDB."""

from __future__ import annotations

import math

COMPLETE_MIN_COUNT_RATIO = 0.95
COMPLETE_MIN_RESOLVED_RATIO = 0.9


def compute_completeness(doc: dict | None) -> dict:
    doc = doc or {}
    movies = doc.get("movies") or []
    movie_count = int(doc.get("movieCount") or len(movies) or 0)
    expected = int(doc.get("expectedCount") or 0)
    resolved = sum(1 for item in movies if isinstance(item, dict) and item.get("tmdbId"))
    populated = bool(doc.get("populated"))
    count_ok = movie_count > 0 and (expected <= 0 or movie_count >= math.floor(expected * COMPLETE_MIN_COUNT_RATIO))
    resolved_ok = movie_count > 0 and resolved >= math.ceil(movie_count * COMPLETE_MIN_RESOLVED_RATIO)
    return {
        "resolvedCount": resolved,
        "isComplete": bool(populated and count_ok and resolved_ok),
    }
