"""One live Kartoons fetch per missing item, then write-through into Mongo."""

from __future__ import annotations

import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import httpx

from app.db import COLLECTIONS, get_db
from app.kartoons.normalize import clean_kartoons_payload, normalize_title
from app.kartoons.token_store import get_tokens_doc, update_tokens

log = logging.getLogger("kartoons.live")

HOSTS = ("https://api.kartoons.to", "https://api.kartoons.me")
REFRESH_URL = "https://api.kartoons.to/api/auth/refresh"
NEG_TTL = timedelta(minutes=10)

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()
_negative: dict[str, datetime] = {}


class KartoonsLiveError(Exception):
    def __init__(self, status: int, message: str = ""):
        super().__init__(message or f"kartoons live {status}")
        self.status = status


def _lock_for(key: str) -> threading.Lock:
    with _locks_guard:
        lock = _locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _locks[key] = lock
        return lock


def _headers(token: str) -> dict[str, str]:
    return {
        "Accept": "application/json",
        "Accept-Language": "en-US,en;q=0.9",
        "Origin": "https://kartoons.to",
        "Referer": "https://kartoons.to/",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Authorization": f"Bearer {token}",
    }


def _refresh(client: httpx.Client, refresh_token: str) -> str:
    if not refresh_token:
        return ""
    try:
        res = client.post(
            REFRESH_URL,
            headers={"Authorization": f"Bearer {refresh_token}", "Content-Type": "application/json"},
            json={"refresh_token": refresh_token},
            timeout=8.0,
        )
        if res.status_code != 200:
            return ""
        body = res.json()
        data = body.get("data") if isinstance(body.get("data"), dict) else body
        access = (data.get("access_token") or "").strip()
        new_refresh = (data.get("refresh_token") or refresh_token).strip()
        if not access:
            return ""
        update_tokens(access_token=access, refresh_token=new_refresh)
        return access
    except Exception:
        log.info("kartoons token refresh failed")
        return ""


def fetch_live(path: str, params: dict | None = None) -> dict:
    """GET a Kartoons path such as `/api/shows/{slug}`. Raises KartoonsLiveError."""
    doc = get_tokens_doc() or {}
    token = (doc.get("access_token") or "").strip()
    if not token:
        raise KartoonsLiveError(401, "no kartoons token")
    refreshed = False
    with httpx.Client(timeout=8.0, follow_redirects=True) as client:
        last_status = 502
        for host in HOSTS:
            try:
                res = client.get(f"{host}{path}", params=params, headers=_headers(token))
            except httpx.HTTPError:
                last_status = 502
                continue
            if res.status_code == 401 and not refreshed:
                refreshed = True
                token = _refresh(client, (doc.get("refresh_token") or "").strip())
                if not token:
                    raise KartoonsLiveError(401, "kartoons token expired")
                try:
                    res = client.get(f"{host}{path}", params=params, headers=_headers(token))
                except httpx.HTTPError:
                    last_status = 502
                    continue
            if res.status_code == 404:
                raise KartoonsLiveError(404, "not found")
            if res.status_code >= 400:
                last_status = res.status_code
                continue
            body = res.json()
            if not isinstance(body, dict) or body.get("success") is False:
                raise KartoonsLiveError(502, "kartoons rejected the request")
            return body
    raise KartoonsLiveError(last_status, "kartoons unreachable")


def _negative_hit(key: str) -> bool:
    until = _negative.get(key)
    if until and until > datetime.now(timezone.utc):
        return True
    if until:
        _negative.pop(key, None)
    return False


def _remember_miss(key: str) -> None:
    _negative[key] = datetime.now(timezone.utc) + NEG_TTL


def fetch_detail_once(kind: str, slug: str, *, force: bool = False) -> dict | None:
    key = f"detail:{kind}:{slug}"
    if _negative_hit(key) and not force:
        return None
    with _lock_for(key):
        from app.kartoons.repository import get_by_slug

        existing = get_by_slug(kind, slug)
        if existing and not force:
            return existing
        if _negative_hit(key):
            return None
        path = f"/api/{'shows' if kind == 'show' else 'movies'}/{slug}"
        try:
            payload = fetch_live(path)
        except KartoonsLiveError as exc:
            if exc.status == 404:
                _remember_miss(key)
            return None
        data = clean_kartoons_payload(payload.get("data") or {})
        if not data.get("slug") and not data.get("title"):
            _remember_miss(key)
            return None
        data["slug"] = data.get("slug") or slug
        data["related"] = payload.get("related") or data.get("related") or []
        data["searchTitle"] = normalize_title(data.get("title") or "")
        now = datetime.now(timezone.utc)
        data["detailSynced"] = True
        data["detailSyncedAt"] = now
        col_name = COLLECTIONS["KARTOONS_SHOWS" if kind == "show" else "KARTOONS_MOVIES"]
        get_db()[col_name].update_one({"slug": data["slug"]}, {"$set": data}, upsert=True)
        return get_db()[col_name].find_one({"slug": data["slug"]})


def fetch_episodes_once(slug: str, season_slug: str) -> list[dict]:
    key = f"eps:{slug}:{season_slug}"
    if _negative_hit(key):
        return []
    with _lock_for(key):
        from app.kartoons.repository import episodes_for

        season_number = None
        match = re.search(r"season-(\d+)", season_slug or "")
        if match:
            season_number = int(match.group(1))
        existing = episodes_for(slug, season_slug, season_number)
        if existing:
            return existing
        if _negative_hit(key):
            return []
        try:
            payload = fetch_live(f"/api/shows/{slug}/season/{season_slug}/all-episodes")
            items = payload.get("data") or []
        except KartoonsLiveError:
            items = _page_episodes(slug, season_slug)
        if not items:
            _remember_miss(key)
            return []
        _store_episodes(slug, season_slug, season_number, items)
        return episodes_for(slug, season_slug, season_number)


def _page_episodes(slug: str, season_slug: str) -> list[dict]:
    items: list[dict] = []
    page = 1
    while page <= 40:
        try:
            payload = fetch_live(
                f"/api/shows/{slug}/season/{season_slug}/episodes",
                {"page": page, "limit": 30},
            )
        except KartoonsLiveError:
            break
        batch = payload.get("data") or []
        items.extend(batch)
        pag = payload.get("pagination") or {}
        if not batch or not pag.get("hasMore", False):
            break
        page += 1
    return items


def _store_episodes(slug: str, season_slug: str, season_number: int | None, items: list[dict]) -> None:
    col = get_db()[COLLECTIONS["KARTOONS_EPISODES"]]
    now = datetime.now(timezone.utc)
    for idx, raw in enumerate(items):
        cleaned = clean_kartoons_payload(raw)
        ep_num = cleaned.get("episodeNumber")
        if ep_num is None:
            ep_num = idx + 1
        cleaned.update(
            {
                "showSlug": slug,
                "seasonSlug": season_slug,
                "seasonNumber": cleaned.get("seasonNumber") if cleaned.get("seasonNumber") is not None else season_number,
                "episodeNumber": int(ep_num),
                "scrapedAt": now,
            }
        )
        col.update_one(
            {"showSlug": slug, "seasonSlug": season_slug, "episodeNumber": int(ep_num)},
            {"$set": cleaned},
            upsert=True,
        )


def refresh_show_background(slug: str) -> None:
    try:
        fetch_detail_once("show", slug, force=True)
    except Exception:
        log.info("background show refresh skipped for %s", slug)


_LABEL_SUFFIX = re.compile(r"(?i)\s*-\s*S\d+E\d+\s*$")
_HOP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    "Origin": "https://web.stremio.com",
    "Referer": "https://web.stremio.com/",
}


def parse_hop(body: bytes) -> str:
    """Return the redirect target when body is a single http(s) URL, else ''."""
    text = body.decode("utf-8", "replace").lstrip("\ufeff").strip()
    if not text or "#EXT" in text or text.startswith("{") or text.startswith("<"):
        return ""
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if (line.startswith("https://") or line.startswith("http://")) and " " not in line and "\t" not in line:
            return line
        return ""
    return ""


def follow_hop(url: str) -> str:
    try:
        with httpx.Client(timeout=3.0, follow_redirects=True) as client:
            res = client.get(url, headers=_HOP_HEADERS)
            if res.status_code != 200:
                return url
            hop = parse_hop(res.content[: 64 * 1024])
            return hop or url
    except httpx.HTTPError:
        return url


def _stream_entries(body):
    if isinstance(body, list):
        return body
    if not isinstance(body, dict):
        return []
    for key in ("streams", "stream", "sources"):
        value = body.get(key)
        if isinstance(value, list):
            return value
    data = body.get("data")
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("streams", "stream", "sources"):
            value = data.get(key)
            if isinstance(value, list):
                return value
    return []


def _stream_url(item: dict) -> str:
    return str(item.get("url") or item.get("externalUrl") or item.get("external_url") or "").strip()


def resolve_streams(kind: str, target_id: str) -> list[dict]:
    """Resolve playable URLs with the stored Stremio token. The token is never logged."""
    from app.kartoons.token_store import get_tokens_doc

    token = ((get_tokens_doc() or {}).get("stremio_token") or "").strip()
    if not token:
        raise KartoonsLiveError(401, "no stremio token")
    media = "series" if kind in {"series", "tv", "show"} else "movie"
    streams: list[dict] = []
    status = 502
    used_host = HOSTS[0]

    def read(res):
        try:
            body = res.json()
        except Exception:
            body = {}
        return _stream_entries(body)

    with httpx.Client(timeout=8.0, follow_redirects=True) as client:
        for host in HOSTS:
            url = f"{host}/api/stremio/stream/{media}/{target_id}.json"
            try:
                res = client.get(url, params={"token": token}, timeout=6.0)
            except httpx.HTTPError:
                status = 502
                continue
            status = res.status_code
            found = read(res)
            if not found and status in (200, 401, 403):
                try:
                    res = client.get(
                        url,
                        headers={"Accept": "application/json", "Authorization": f"Bearer {token}"},
                        timeout=6.0,
                    )
                    status = res.status_code
                    found = read(res)
                except httpx.HTTPError:
                    found = []
            if status == 200 and found:
                streams = found
                used_host = host
                break
    if not streams:
        log.info("kartoons stremio returned no streams status=%s id=%s", status, target_id)
        raise KartoonsLiveError(502 if status < 400 else status, "no streams")

    chosen: list[tuple[str, str]] = []
    seen: set[str] = set()
    for item in streams:
        if not isinstance(item, dict):
            continue
        url = _stream_url(item)
        if url.startswith("/"):
            url = used_host + url
        if not url or url in seen or len(chosen) >= 6:
            continue
        seen.add(url)
        label = str(item.get("title") or item.get("name") or "Kartoon Stream")
        label = _LABEL_SUFFIX.sub("", label).strip() or "Kartoon Stream"
        chosen.append((url, label))
    if not chosen:
        raise KartoonsLiveError(502, "no streams")
    with ThreadPoolExecutor(max_workers=len(chosen)) as pool:
        urls = list(pool.map(follow_hop, [url for url, _label in chosen]))
    log.info("kartoons stremio resolved id=%s count=%s", target_id, len(urls))
    return [{"url": url, "label": label} for url, (_raw, label) in zip(urls, chosen)]
