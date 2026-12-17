"""
Resumable Kartoons Catalog Scraper
----------------------------------
Scrapes all Kartoons movies, shows, seasons, and episodes into MongoDB (`MONGODB_URI2` / `MONGODB_URI`)
in 4 strictly sequential, checkpointed stages:
  1. Movies list pages (`/api/movies?page=P&limit=20`) -> `kartoons_movies`
  2. Shows list pages  (`/api/shows?page=P&limit=20`)  -> `kartoons_shows`
  3. Individual movie details (`/api/movies/{slug}`)   -> `kartoons_movies`
  4. Individual show details (`/api/shows/{slug}`) + every season's episode pages
     (`/api/shows/{slug}/season/{seasonSlug}/episodes?page=P&limit=30`) -> `kartoons_shows` & `kartoons_episodes`

Every completed page/item/episode-page is persisted to MongoDB BEFORE advancing the checkpoint in
`kartoons_scrape_state`, so stopping at any point (Ctrl+C, network drop, timeout) cleanly resumes
right where it left off without re-fetching completed pages or items.

Usage:
    python scripts/scrape_kartoons.py
    python scripts/scrape_kartoons.py --token "eyJ..."
    python scripts/scrape_kartoons.py --min-delay 1.5 --max-delay 3.2
    python scripts/scrape_kartoons.py --max-requests 10   # stop cleanly after N API requests (test/batch)
"""

from __future__ import annotations

import argparse
import os
import random
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from pymongo import ASCENDING, UpdateOne

# Allow running directly as `python scripts/scrape_kartoons.py` from repo root or scripts/
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.db import connect_db
from app.kartoons.token_store import get_tokens_doc, update_tokens

# Optional: paste your Bearer JWT directly here, or leave "" to auto-load from MongoDB `kartoons_auth`
BEARER_TOKEN = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJyYWtlc2hrdW1hciIsImV4cCI6MTc5OTk5MTgxNSwidHlwZSI6ImFjY2VzcyJ9.vkxLubb3t7rihIcZB2hIUpQ-WXuGjzEzU2azj7aYUIc"

HOSTS = [
    "https://api.kartoons.to",
    "https://api.kartoons.me",
]
REFRESH_URL = "https://api.kartoons.to/api/auth/refresh"

MOVIES_COL = "kartoons_movies"
SHOWS_COL = "kartoons_shows"
EPISODES_COL = "kartoons_episodes"
STATE_COL = "kartoons_scrape_state"
STATE_DOC_ID = "kartoons_full_scrape"

DEFAULT_LIST_LIMIT = 20
DEFAULT_EPISODE_LIMIT = 30
DEFAULT_MIN_DELAY_SEC = 1.2
DEFAULT_MAX_DELAY_SEC = 2.8


class MaxRequestsReached(Exception):
    """Raised cleanly when --max-requests cap is reached so checkpoint state remains intact."""


class GracefulStopRequested(Exception):
    """Raised on SIGINT/SIGTERM after finishing the current atomic DB write."""


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def init_kartoons_indexes(db) -> None:
    movies = db[MOVIES_COL]
    movies.create_index([("slug", ASCENDING)], unique=True)
    movies.create_index([("kartoonsId", ASCENDING)], unique=True, sparse=True)
    movies.create_index([("detailSynced", ASCENDING)])

    shows = db[SHOWS_COL]
    shows.create_index([("slug", ASCENDING)], unique=True)
    shows.create_index([("kartoonsId", ASCENDING)], unique=True, sparse=True)
    shows.create_index([("detailSynced", ASCENDING)])

    episodes = db[EPISODES_COL]
    episodes.create_index(
        [("showSlug", ASCENDING), ("seasonSlug", ASCENDING), ("episodeNumber", ASCENDING)],
        unique=True,
    )
    episodes.create_index([("kartoonsId", ASCENDING)], unique=True, sparse=True)
    episodes.create_index([("showId", ASCENDING), ("seasonId", ASCENDING)])


def load_or_create_state(db) -> dict:
    col = db[STATE_COL]
    doc = col.find_one({"_id": STATE_DOC_ID})
    if doc:
        return doc
    now = utc_now()
    doc = {
        "_id": STATE_DOC_ID,
        "stage": "movies_pages",
        "moviesLastPage": 0,
        "moviesTotalPages": None,
        "moviesPagesDone": False,
        "showsLastPage": 0,
        "showsTotalPages": None,
        "showsPagesDone": False,
        "seasonPages": {},
        "requestsMade": 0,
        "createdAt": now,
        "updatedAt": now,
    }
    col.insert_one(doc)
    return doc


def save_state(db, updates: dict[str, Any]) -> None:
    db[STATE_COL].update_one(
        {"_id": STATE_DOC_ID},
        {"$set": {**updates, "updatedAt": utc_now()}},
        upsert=True,
    )


def clean_kartoons_payload(raw: dict) -> dict:
    """Copies API object while moving immutable `_id` to `kartoonsId` for safe Mongo upserts."""
    copy = dict(raw)
    kid = copy.pop("_id", None)
    if kid is not None:
        copy["kartoonsId"] = str(kid)
    return copy


class KartoonsClient:
    def __init__(
        self,
        *,
        explicit_token: str = "",
        min_delay: float = DEFAULT_MIN_DELAY_SEC,
        max_delay: float = DEFAULT_MAX_DELAY_SEC,
        max_requests: int = 0,
    ) -> None:
        self.min_delay = max(0.2, min_delay)
        self.max_delay = max(self.min_delay, max_delay)
        self.max_requests = max(0, max_requests)
        self.request_count = 0
        self.stop_requested = False

        tok_doc = get_tokens_doc()
        self.access_token = (
            explicit_token.strip()
            or BEARER_TOKEN.strip()
            or os.getenv("KARTOONS_BEARER_TOKEN", "").strip()
            or (tok_doc.get("access_token") or "").strip()
        )
        self.refresh_token = (tok_doc.get("refresh_token") or "").strip()

        if not self.access_token:
            raise RuntimeError(
                "No Kartoons Bearer token found. Set BEARER_TOKEN in the script, pass --token, "
                "or update access_token in MongoDB `kartoons_auth`."
            )

        self.http = httpx.Client(
            timeout=25.0,
            follow_redirects=True,
            headers={
                "Accept": "application/json",
                "Accept-Language": "en-US,en;q=0.9",
                "Origin": "https://kartoons.to",
                "Referer": "https://kartoons.to/",
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                ),
            },
        )

    def close(self) -> None:
        self.http.close()

    def _check_stop(self) -> None:
        if self.stop_requested:
            raise GracefulStopRequested()
        if self.max_requests > 0 and self.request_count >= self.max_requests:
            raise MaxRequestsReached()

    def _pace(self) -> None:
        self._check_stop()
        if self.request_count > 0:
            delay = random.uniform(self.min_delay, self.max_delay)
            if self.request_count % 25 == 0:
                extra = random.uniform(3.5, 6.5)
                print(f"  [pace] brief human pause ({delay + extra:.1f}s) after {self.request_count} requests...")
                delay += extra
            # Sleep in small chunks so Ctrl+C reacts immediately
            end = time.monotonic() + delay
            while time.monotonic() < end:
                if self.stop_requested:
                    raise GracefulStopRequested()
                time.sleep(min(0.25, max(0.0, end - time.monotonic())))

    def _try_refresh_token(self) -> bool:
        if not self.refresh_token:
            return False
        try:
            r = self.http.post(
                REFRESH_URL,
                headers={"Authorization": f"Bearer {self.refresh_token}", "Content-Type": "application/json"},
                json={"refresh_token": self.refresh_token},
            )
            if r.status_code != 200:
                return False
            body = r.json()
            data = body.get("data") if isinstance(body.get("data"), dict) else body
            new_access = (data.get("access_token") or "").strip()
            new_refresh = (data.get("refresh_token") or self.refresh_token).strip()
            if not new_access:
                return False
            self.access_token = new_access
            self.refresh_token = new_refresh
            update_tokens(access_token=new_access, refresh_token=new_refresh)
            print("  [auth] Refreshed Kartoons access_token and saved to MongoDB `kartoons_auth`.")
            return True
        except Exception as exc:
            print(f"  [auth] Refresh attempt failed: {exc}")
            return False

    def get_json(self, path: str, params: dict[str, Any] | None = None) -> dict:
        self._pace()

        last_err: Exception | None = None
        refreshed_once = False

        for attempt in range(1, 5):
            for host in HOSTS:
                url = f"{host}{path}"
                try:
                    self.request_count += 1
                    r = self.http.get(
                        url,
                        params=params,
                        headers={"Authorization": f"Bearer {self.access_token}"},
                    )
                    if r.status_code == 401 and not refreshed_once:
                        refreshed_once = True
                        if self._try_refresh_token():
                            continue
                        raise RuntimeError("HTTP 401 Unauthorized — update your Kartoons Bearer token.")

                    if r.status_code == 429 or r.status_code >= 500:
                        retry_after = r.headers.get("Retry-After")
                        wait_s = float(retry_after) if (retry_after and retry_after.isdigit()) else min(90.0, 8.0 * (2 ** (attempt - 1)))
                        print(f"  [backoff] HTTP {r.status_code} on {url} — sleeping {wait_s:.1f}s (attempt {attempt}/4)")
                        time.sleep(wait_s)
                        last_err = RuntimeError(f"HTTP {r.status_code} on {url}")
                        continue

                    r.raise_for_status()
                    data = r.json()
                    if not isinstance(data, dict) or data.get("success") is False:
                        raise RuntimeError(f"API error on {url}: {data}")
                    return data
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    last_err = exc
                    print(f"  [network] {exc} on {url} — trying fallback/backoff...")
                    time.sleep(min(20.0, 3.0 * attempt))

        raise RuntimeError(f"Failed after retries for {path}: {last_err}")


def stage_1_movies_pages(db, client: KartoonsClient, state: dict) -> None:
    if state.get("moviesPagesDone"):
        print("[Stage 1/4] Movies pages already completed — skipping.")
        return

    col = db[MOVIES_COL]
    page = int(state.get("moviesLastPage") or 0) + 1
    save_state(db, {"stage": "movies_pages"})
    print(f"[Stage 1/4] Resuming movies list pages from page {page}...")

    while True:
        payload = client.get_json("/api/movies", {"page": page, "limit": DEFAULT_LIST_LIMIT})
        items = payload.get("data") or []
        pag = payload.get("pagination") or {}
        total_pages = int(pag.get("pages") or page)
        total_count = int(pag.get("total") or 0)

        now = utc_now()
        ops = []
        for raw in items:
            cleaned = clean_kartoons_payload(raw)
            slug = cleaned.get("slug") or cleaned.get("kartoonsId")
            if not slug:
                continue
            cleaned["slug"] = slug
            cleaned["scrapedListAt"] = now
            ops.append(
                UpdateOne(
                    {"slug": slug},
                    {
                        "$set": cleaned,
                        "$setOnInsert": {"detailSynced": False, "createdInDbAt": now},
                    },
                    upsert=True,
                )
            )
        if ops:
            col.bulk_write(ops, ordered=False)

        done = (len(items) == 0) or (page >= total_pages)
        save_state(
            db,
            {
                "stage": "shows_pages" if done else "movies_pages",
                "moviesLastPage": page,
                "moviesTotalPages": total_pages,
                "moviesTotalExpected": total_count,
                "moviesPagesDone": done,
            },
        )
        print(f"  [movies-list] page {page}/{total_pages} -> stored {len(ops)} movies (checkpoint saved)")
        if done:
            break
        page += 1


def stage_2_shows_pages(db, client: KartoonsClient, state: dict) -> None:
    if state.get("showsPagesDone"):
        print("[Stage 2/4] Shows pages already completed — skipping.")
        return

    col = db[SHOWS_COL]
    page = int(state.get("showsLastPage") or 0) + 1
    save_state(db, {"stage": "shows_pages"})
    print(f"[Stage 2/4] Resuming shows list pages from page {page}...")

    while True:
        payload = client.get_json("/api/shows", {"page": page, "limit": DEFAULT_LIST_LIMIT})
        items = payload.get("data") or []
        pag = payload.get("pagination") or {}
        total_pages = int(pag.get("pages") or page)
        total_count = int(pag.get("total") or 0)

        now = utc_now()
        ops = []
        for raw in items:
            cleaned = clean_kartoons_payload(raw)
            slug = cleaned.get("slug") or cleaned.get("kartoonsId")
            if not slug:
                continue
            cleaned["slug"] = slug
            cleaned["scrapedListAt"] = now
            ops.append(
                UpdateOne(
                    {"slug": slug},
                    {
                        "$set": cleaned,
                        "$setOnInsert": {"detailSynced": False, "detailPayloadFetched": False, "createdInDbAt": now},
                    },
                    upsert=True,
                )
            )
        if ops:
            col.bulk_write(ops, ordered=False)

        done = (len(items) == 0) or (page >= total_pages)
        save_state(
            db,
            {
                "stage": "movie_details" if done else "shows_pages",
                "showsLastPage": page,
                "showsTotalPages": total_pages,
                "showsTotalExpected": total_count,
                "showsPagesDone": done,
            },
        )
        print(f"  [shows-list] page {page}/{total_pages} -> stored {len(ops)} shows (checkpoint saved)")
        if done:
            break
        page += 1


def stage_3_movie_details(db, client: KartoonsClient) -> None:
    col = db[MOVIES_COL]
    remaining = col.count_documents({"detailSynced": {"$ne": True}})
    total = col.count_documents({})
    if remaining == 0:
        print(f"[Stage 3/4] All {total} movie details already synced — skipping.")
        return

    save_state(db, {"stage": "movie_details"})
    print(f"[Stage 3/4] Syncing {remaining} remaining movie details (of {total})...")

    items = list(col.find({"detailSynced": {"$ne": True}}, {"slug": 1, "title": 1}).sort([("_id", ASCENDING)]))
    done_now = 0
    for item in items:
        slug = item["slug"]
        payload = client.get_json(f"/api/movies/{quote(slug, safe='')}")
        data = clean_kartoons_payload(payload.get("data") or {})
        data["slug"] = data.get("slug") or slug
        data["related"] = payload.get("related") or []
        data["watchStatus"] = payload.get("watchStatus")
        data["userRating"] = payload.get("userRating")
        data["totalRatings"] = payload.get("totalRatings")
        data["watchlistStatus"] = payload.get("watchlistStatus")
        data["detailSynced"] = True
        data["detailSyncedAt"] = utc_now()

        col.update_one({"slug": slug}, {"$set": data}, upsert=True)
        done_now += 1
        save_state(db, {"stage": "movie_details", "lastMovieSlug": slug})
        print(f"  [movie-detail] ({done_now}/{remaining}) {data.get('title') or slug}")


def stage_4_show_details_and_episodes(db, client: KartoonsClient, state: dict) -> None:
    shows_col = db[SHOWS_COL]
    eps_col = db[EPISODES_COL]
    season_pages: dict[str, dict] = dict(state.get("seasonPages") or {})

    remaining = shows_col.count_documents({"detailSynced": {"$ne": True}})
    total = shows_col.count_documents({})
    if remaining == 0:
        save_state(db, {"stage": "completed"})
        print(f"[Stage 4/4] All {total} shows & episodes already synced — complete!")
        return

    save_state(db, {"stage": "show_details"})
    print(f"[Stage 4/4] Syncing {remaining} remaining shows + all seasons/episodes (of {total})...")

    shows = list(
        shows_col.find(
            {"detailSynced": {"$ne": True}},
            {"slug": 1, "title": 1, "seasons": 1, "detailPayloadFetched": 1, "kartoonsId": 1},
        ).sort([("_id", ASCENDING)])
    )

    done_shows = 0
    for show in shows:
        show_slug = show["slug"]
        show_title = show.get("title") or show_slug
        show_kid = show.get("kartoonsId") or ""

        if not show.get("detailPayloadFetched"):
            payload = client.get_json(f"/api/shows/{quote(show_slug, safe='')}")
            data = clean_kartoons_payload(payload.get("data") or {})
            data["slug"] = data.get("slug") or show_slug
            data["related"] = payload.get("related") or []
            data["watchHistory"] = payload.get("watchHistory") or []
            data["userRating"] = payload.get("userRating")
            data["totalRatings"] = payload.get("totalRatings")
            data["watchlistStatus"] = payload.get("watchlistStatus")
            data["detailPayloadFetched"] = True
            data["detailFetchedAt"] = utc_now()
            shows_col.update_one({"slug": show_slug}, {"$set": data}, upsert=True)
            seasons = data.get("seasons") or []
            show_title = data.get("title") or show_title
            show_kid = data.get("kartoonsId") or show_kid
            print(f"  [show-detail] {show_title} ({len(seasons)} seasons)")
        else:
            seasons = show.get("seasons") or []

        for season in seasons:
            season_slug = season.get("slug") or f"season-{season.get('seasonNumber', 1)}"
            season_num = season.get("seasonNumber")
            season_id = str(season.get("_id") or season.get("kartoonsId") or "")
            skey = f"{show_slug}::{season_slug}".replace(".", "__DOT__")
            s_state = season_pages.get(skey) or {}
            if s_state.get("done"):
                continue

            ep_page = int(s_state.get("lastPage") or 0) + 1
            while True:
                ep_payload = client.get_json(
                    f"/api/shows/{quote(show_slug, safe='')}/season/{quote(season_slug, safe='')}/episodes",
                    {"page": ep_page, "limit": DEFAULT_EPISODE_LIMIT},
                )
                ep_items = ep_payload.get("data") or []
                pag = ep_payload.get("pagination") or {}
                total_ep_pages = int(pag.get("pages") or ep_page)
                has_more = bool(pag.get("hasMore", ep_page < total_ep_pages))

                now = utc_now()
                ops = []
                for idx, raw_ep in enumerate(ep_items):
                    cleaned_ep = clean_kartoons_payload(raw_ep)
                    ep_num = cleaned_ep.get("episodeNumber")
                    if ep_num is None:
                        ep_num = (ep_page - 1) * DEFAULT_EPISODE_LIMIT + idx + 1
                    cleaned_ep.update(
                        {
                            "showSlug": show_slug,
                            "showId": show_kid,
                            "showTitle": show_title,
                            "seasonSlug": season_slug,
                            "seasonNumber": season_num,
                            "seasonId": str(cleaned_ep.get("seasonId") or season_id),
                            "episodeNumber": int(ep_num),
                            "scrapedAt": now,
                        }
                    )
                    ops.append(
                        UpdateOne(
                            {
                                "showSlug": show_slug,
                                "seasonSlug": season_slug,
                                "episodeNumber": int(ep_num),
                            },
                            {"$set": cleaned_ep, "$setOnInsert": {"createdInDbAt": now}},
                            upsert=True,
                        )
                    )
                if ops:
                    eps_col.bulk_write(ops, ordered=False)

                ep_done = (len(ep_items) == 0) or (not has_more) or (ep_page >= total_ep_pages)
                season_pages[skey] = {
                    "lastPage": ep_page,
                    "totalPages": total_ep_pages,
                    "done": ep_done,
                }
                save_state(
                    db,
                    {
                        "stage": "show_details",
                        "lastShowSlug": show_slug,
                        "lastSeasonSlug": season_slug,
                        f"seasonPages.{skey}": season_pages[skey],
                    },
                )
                print(
                    f"    [episodes] {show_slug} / {season_slug} p{ep_page}/{total_ep_pages} "
                    f"-> saved {len(ops)} eps (checkpoint saved)"
                )
                if ep_done:
                    break
                ep_page += 1

        shows_col.update_one(
            {"slug": show_slug},
            {"$set": {"detailSynced": True, "detailSyncedAt": utc_now()}},
        )
        done_shows += 1
        print(f"  [show-complete] ({done_shows}/{remaining}) {show_title}")

    save_state(db, {"stage": "completed"})
    print("[Stage 4/4] ALL Kartoons movies, shows, seasons, and episodes completed!")


def main() -> int:
    parser = argparse.ArgumentParser(description="Resumable Kartoons scraper into MongoDB")
    parser.add_argument("--token", default="", help="Direct Bearer JWT token (overrides BEARER_TOKEN / MongoDB)")
    parser.add_argument("--min-delay", type=float, default=DEFAULT_MIN_DELAY_SEC, help="Min seconds between API requests")
    parser.add_argument("--max-delay", type=float, default=DEFAULT_MAX_DELAY_SEC, help="Max seconds between API requests")
    parser.add_argument("--max-requests", type=int, default=0, help="Stop cleanly after N requests (0 = unlimited)")
    parser.add_argument("--reset-state", action="store_true", help="Reset checkpoint state (keeps existing docs)")
    args = parser.parse_args()

    db = connect_db()
    init_kartoons_indexes(db)

    if args.reset_state:
        db[STATE_COL].delete_one({"_id": STATE_DOC_ID})
        print("[state] Checkpoint state reset.")

    state = load_or_create_state(db)
    client = KartoonsClient(
        explicit_token=args.token,
        min_delay=args.min_delay,
        max_delay=args.max_delay,
        max_requests=args.max_requests,
    )

    def _on_signal(signum, _frame):
        print(f"\n[signal] Received {signum} — finishing current DB write and saving checkpoint...")
        client.stop_requested = True

    signal.signal(signal.SIGINT, _on_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _on_signal)

    try:
        stage_1_movies_pages(db, client, state)
        state = load_or_create_state(db)
        stage_2_shows_pages(db, client, state)
        stage_3_movie_details(db, client)
        state = load_or_create_state(db)
        stage_4_show_details_and_episodes(db, client, state)
        return 0
    except MaxRequestsReached:
        print(f"\n[paused] Reached --max-requests={args.max_requests}. Re-run to resume seamlessly from checkpoint.")
        return 0
    except GracefulStopRequested:
        print("\n[paused] Stopped cleanly by user signal. Re-run to resume seamlessly from checkpoint.")
        return 0
    except Exception as exc:
        print(f"\n[error] Stopped with checkpoint preserved: {exc}")
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
