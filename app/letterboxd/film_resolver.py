import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import httpx
from pymongo import UpdateOne

from app.config import settings
from app.db import COLLECTIONS, get_db
from app.letterboxd.http_client import fetch_letterboxd_html
from app.letterboxd.parser import parse_letterboxd_film_page

_tmdb_client = httpx.Client(
    timeout=8.0,
    limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
)


def _fetch_tmdb_movie_metadata(tmdb_id: int) -> dict | None:
    if not settings.tmdb_bearer_token or not tmdb_id:
        return None
    try:
        res = _tmdb_client.get(
            f"{settings.tmdb_base_url}/3/movie/{tmdb_id}?language=en-US",
            headers={
                "Authorization": f"Bearer {settings.tmdb_bearer_token}",
                "Accept": "application/json",
            },
        )
        if res.status_code != 200:
            return None
        data = res.json()
        return {
            "tmdbId": data.get("id") or tmdb_id,
            "title": data.get("title") or "",
            "poster_path": data.get("poster_path") or "",
            "backdrop_path": data.get("backdrop_path") or "",
            "release_date": data.get("release_date") or "",
            "vote_average": data.get("vote_average") if isinstance(data.get("vote_average"), (int, float)) else None,
            "imdb_id": data.get("imdb_id") or "",
            "overview": data.get("overview") or "",
            "genres": [g.get("name") for g in (data.get("genres") or []) if isinstance(g, dict) and g.get("name")],
        }
    except Exception:
        return None


def _build_film_doc(clean_slug: str, film_url: str, title: str, release_year: int | None) -> dict:
    html, _, _ = fetch_letterboxd_html(film_url)
    parsed = parse_letterboxd_film_page(html, clean_slug)
    tmdb_meta = _fetch_tmdb_movie_metadata(parsed["tmdbId"]) if parsed.get("tmdbId") else None

    rel_year = parsed.get("releaseYear") or release_year
    if not rel_year and tmdb_meta and tmdb_meta.get("release_date"):
        rel_year = int(tmdb_meta["release_date"][:4])

    rel_date = (
        (tmdb_meta.get("release_date") if tmdb_meta else "")
        or (f"{parsed['releaseYear']}-01-01" if parsed.get("releaseYear") else "")
        or (f"{release_year}-01-01" if release_year else "")
    )
    vote_avg = (
        tmdb_meta.get("vote_average")
        if tmdb_meta and tmdb_meta.get("vote_average") is not None
        else (round(parsed["letterboxdRating"] * 2, 2) if parsed.get("letterboxdRating") else None)
    )

    now = datetime.now(timezone.utc)
    return {
        "slug": clean_slug,
        "filmUrl": film_url,
        "tmdbId": parsed.get("tmdbId") or (tmdb_meta.get("tmdbId") if tmdb_meta else None),
        "imdbId": parsed.get("imdbId") or (tmdb_meta.get("imdb_id") if tmdb_meta else ""),
        "title": parsed.get("title") or (tmdb_meta.get("title") if tmdb_meta else "") or title or clean_slug.replace("-", " "),
        "releaseYear": rel_year,
        "release_date": rel_date,
        "director": parsed.get("director") or "",
        "genres": parsed.get("genres") or (tmdb_meta.get("genres") if tmdb_meta else []) or [],
        "runtime": parsed.get("runtime"),
        "letterboxdRating": parsed.get("letterboxdRating"),
        "vote_average": vote_avg,
        "poster_path": (tmdb_meta.get("poster_path") if tmdb_meta else "") or parsed.get("posterUrl") or "",
        "backdrop_path": (tmdb_meta.get("backdrop_path") if tmdb_meta else "") or parsed.get("backdropUrl") or "",
        "overview": (tmdb_meta.get("overview") if tmdb_meta else "") or parsed.get("overview") or "",
        "updatedAt": now,
    }


def resolve_letterboxd_film(
    film_slug: str,
    *,
    title: str = "",
    release_year: int | None = None,
    refresh: bool = False,
) -> dict | None:
    clean_slug = re.sub(r"^/?film/|/+$", "", (film_slug or "").strip())
    if not clean_slug:
        return None

    films_col = get_db()[COLLECTIONS["LETTERBOXD_FILMS"]]
    if not refresh:
        cached = films_col.find_one({"slug": clean_slug})
        if cached and cached.get("tmdbId"):
            return cached

    film_url = f"https://letterboxd.com/film/{clean_slug}/"
    doc = _build_film_doc(clean_slug, film_url, title, release_year)
    films_col.update_one(
        {"slug": clean_slug},
        {"$set": doc, "$setOnInsert": {"createdAt": doc["updatedAt"]}},
        upsert=True,
    )
    return doc


def resolve_films_batch(items: list[dict], *, limit: int = 0, on_progress=None) -> list[dict]:
    """
    Resolves film metadata in batch:
    1. Single MongoDB $in query loads all cached films in 1 round-trip.
    2. Only uncached films (up to `limit` if limit > 0) are fetched concurrently.
    3. Bulk-writes all newly resolved films to MongoDB in 1 round-trip.
    """
    if not items:
        return []

    target_items = items[:limit] if limit > 0 else items
    target_slugs = [it["filmSlug"] for it in target_items]

    films_col = get_db()[COLLECTIONS["LETTERBOXD_FILMS"]]
    cached_docs = {
        doc["slug"]: doc
        for doc in films_col.find({"slug": {"$in": target_slugs}, "tmdbId": {"$ne": None}})
    }

    resolved_map: dict[str, dict] = dict(cached_docs)
    missing_items = [it for it in target_items if it["filmSlug"] not in cached_docs]

    new_docs: list[dict] = []
    completed = len(target_items) - len(missing_items)
    if on_progress and completed > 0:
        on_progress(completed, len(target_items))

    if missing_items:
        workers = min(max(settings.scrape_concurrency, 4), 6, len(missing_items))

        def _work(item: dict) -> dict:
            slug = item["filmSlug"]
            return _build_film_doc(slug, f"https://letterboxd.com/film/{slug}/", item.get("title", ""), item.get("releaseYear"))

        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_work, it): it for it in missing_items}
            for fut in as_completed(futures):
                try:
                    doc = fut.result()
                    resolved_map[doc["slug"]] = doc
                    new_docs.append(doc)
                except Exception:
                    pass
                completed += 1
                if on_progress:
                    on_progress(completed, len(target_items))

        if new_docs:
            ops = [
                UpdateOne(
                    {"slug": d["slug"]},
                    {"$set": d, "$setOnInsert": {"createdAt": d["updatedAt"]}},
                    upsert=True,
                )
                for d in new_docs
            ]
            films_col.bulk_write(ops, ordered=False)

    return [{"item": it, "resolved": resolved_map.get(it["filmSlug"])} for it in items]


def to_soulstash_movie_item(raw_item: dict, resolved_film: dict | None) -> dict:
    tmdb_id = resolved_film.get("tmdbId") if resolved_film else None
    item_id = tmdb_id or raw_item["filmSlug"]
    poster_path = (resolved_film.get("poster_path") if resolved_film else "") or ""
    backdrop_path = (resolved_film.get("backdrop_path") if resolved_film else "") or ""
    release_date = (resolved_film.get("release_date") if resolved_film else "") or (
        f"{raw_item['releaseYear']}-01-01" if raw_item.get("releaseYear") else ""
    )

    return {
        "movieId": tmdb_id,
        "seriesId": None,
        "id": item_id,
        "tmdbId": tmdb_id,
        "letterboxdSlug": raw_item["filmSlug"],
        "letterboxdUrl": raw_item["filmUrl"],
        "title": (resolved_film.get("title") if resolved_film else "") or raw_item["title"],
        "poster_path": poster_path,
        "backdrop_path": backdrop_path,
        "release_date": release_date,
        "first_air_date": "",
        "media_type": "Movie",
        "isAnime": False,
        "vote_average": resolved_film.get("vote_average") if resolved_film else None,
        "letterboxd_rating": resolved_film.get("letterboxdRating") if resolved_film else None,
        "owner_rating": raw_item.get("ownerRating"),
        "imdb_id": (resolved_film.get("imdbId") if resolved_film else "") or "",
        "imdb_rating": None,
        "position": raw_item.get("position"),
        "addedAt": datetime.now(timezone.utc).isoformat(),
    }
