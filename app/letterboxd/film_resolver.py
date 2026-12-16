import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import httpx

from app.config import settings
from app.db import COLLECTIONS, get_db
from app.letterboxd.http_client import fetch_letterboxd_html
from app.letterboxd.parser import parse_letterboxd_film_page


def _fetch_tmdb_movie_metadata(tmdb_id: int) -> dict | None:
    if not settings.tmdb_bearer_token or not tmdb_id:
        return None
    try:
        with httpx.Client(timeout=8.0) as client:
            res = client.get(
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
    doc = {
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
    films_col.update_one(
        {"slug": clean_slug},
        {"$set": doc, "$setOnInsert": {"createdAt": now}},
        upsert=True,
    )
    return doc


def resolve_films_batch(items: list[dict], *, on_progress=None) -> list[dict]:
    results: list[dict | None] = [None] * len(items)
    completed = 0

    def _work(idx: int, item: dict):
        if settings.scrape_delay_ms > 0:
            time.sleep(settings.scrape_delay_ms / 1000.0)
        resolved = resolve_letterboxd_film(
            item["filmSlug"],
            title=item.get("title", ""),
            release_year=item.get("releaseYear"),
        )
        return idx, item, resolved

    with ThreadPoolExecutor(max_workers=settings.scrape_concurrency) as pool:
        futures = [pool.submit(_work, i, item) for i, item in enumerate(items)]
        for fut in as_completed(futures):
            try:
                idx, item, resolved = fut.result()
                results[idx] = {"item": item, "resolved": resolved}
            except Exception as exc:
                # Find index safely if needed
                pass
            completed += 1
            if on_progress:
                on_progress(completed, len(items))

    # Fill any failed slots
    out = []
    for i, entry in enumerate(results):
        if entry is None:
            out.append({"item": items[i], "resolved": None})
        else:
            out.append(entry)
    return out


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
