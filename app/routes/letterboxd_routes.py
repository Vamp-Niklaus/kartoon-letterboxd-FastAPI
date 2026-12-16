import asyncio
import json
import re
from datetime import datetime, timezone
from urllib.parse import unquote

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.db import COLLECTIONS, get_db
from app.letterboxd.curated_seeds import DIRECTORY_TARGETS
from app.letterboxd.events import event_bus
from app.letterboxd.film_resolver import resolve_letterboxd_film
from app.letterboxd.http_client import CloudflareBlockedError, fetch_letterboxd_html
from app.letterboxd.list_service import (
    crawl_directory_pages,
    ensure_curated_seeds,
    ingest_directory_html,
    ingest_discovered_lists,
    ingest_lists_only_html,
    ingest_lists_only_items,
    populate_from_lists_only,
    scrape_and_store_list,
    search_lists,
    serialize_doc,
    start_bulk_scrape_job,
    sync_pending_lists,
    to_soulstash_collection_entry,
)
from app.letterboxd.parser import (
    extract_list_identity,
    parse_letterboxd_film_page,
    parse_letterboxd_list_page,
    slugify,
)

router = APIRouter(prefix="/api", tags=["letterboxd"])


class ScrapeListRequest(BaseModel):
    url: str
    category: str = ""
    name: str = ""
    resolveFilms: bool = True
    resolveLimit: int = 0
    maxPages: int = 100


class SyncCuratedRequest(BaseModel):
    scrapeMissing: bool = True
    limit: int = 0
    resolveLimit: int = 5


class BulkSyncRequest(BaseModel):
    urls: list = Field(default_factory=list)
    label: str = "manual-bulk"
    resolveFilms: bool = True
    resolveLimit: int = 5
    maxPages: int = 100


class IngestHtmlRequest(BaseModel):
    html: str
    url: str = ""
    kind: str = "directory"
    category: str = "Discovered Lists"
    autoScrape: bool = False
    resolveLimit: int = 5


class IngestJsonRequest(BaseModel):
    lists: list[dict] = Field(default_factory=list)
    category: str = "Discovered Lists"
    autoScrape: bool = True
    resolveLimit: int = 5


class CrawlDirectoryRequest(BaseModel):
    baseUrl: str
    startPage: int = 1
    endPage: int = 10
    category: str = "Directory Lists"
    autoScrape: bool = True
    resolveLimit: int = 5
    cookie: str = ""
    userAgent: str = ""


class CrawlPresetsRequest(BaseModel):
    autoScrape: bool = True
    resolveLimit: int = 5
    cookie: str = ""
    userAgent: str = ""


class ListsOnlyIngestRequest(BaseModel):
    html: str = ""
    items: list[dict] = Field(default_factory=list)
    directoryUser: str = ""
    category: str = ""
    sourceUrl: str = ""


class ListsOnlyPopulateRequest(BaseModel):
    directoryUser: str = ""
    limit: int = 0
    resolveLimit: int = 5


class TmdbMapRequest(BaseModel):
    tmdbId: int | None = None
    letterboxdSlug: str = ""
    letterboxdUrl: str = ""


class ImportLetterboxdRequest(BaseModel):
    url: str
    name: str = ""
    description: str = ""
    category: str = "Imported Lists"


def _find_list_by_identifier(identifier: str) -> dict | None:
    raw = unquote(identifier or "").strip()
    if not raw:
        return None
    return get_db()[COLLECTIONS["LISTS_ONLY"]].find_one(
        {
            "$or": [
                {"slug": raw},
                {"listSlug": raw},
                {"shortSlug": raw},
                {"shortSlug": slugify(raw)},
                {"name": {"$regex": f"^{re.escape(raw)}$", "$options": "i"}},
            ]
        }
    )


@router.get("/letterboxd/events")
async def sse_events():
    event_bus.register_loop(asyncio.get_running_loop())
    q = event_bus.subscribe()

    async def generator():
        try:
            hello = json.dumps({"ok": True, "timestamp": datetime.now(timezone.utc).isoformat()})
            yield f"event: connected\ndata: {hello}\n\n"
            while True:
                try:
                    frame = await asyncio.wait_for(q.get(), timeout=25.0)
                    yield frame
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            event_bus.unsubscribe(q)

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@router.get("/letterboxd/lists-only")
def get_lists_only(
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=200),
    directoryUser: str = "",
    populated: str = "",
):
    col = get_db()[COLLECTIONS["LISTS_ONLY"]]
    flt: dict = {}
    if directoryUser.strip():
        flt["directoryUser"] = directoryUser.strip()
    if populated.lower() in {"true", "false"}:
        flt["populated"] = populated.lower() == "true"

    offset = (page - 1) * limit
    total = col.count_documents(flt)
    docs = list(col.find(flt).sort("updatedAt", -1).skip(offset).limit(limit))
    by_user = list(
        col.aggregate(
            [
                {
                    "$group": {
                        "_id": "$directoryUser",
                        "total": {"$sum": 1},
                        "populated": {"$sum": {"$cond": [{"$eq": ["$populated", True]}, 1, 0]}},
                    }
                },
                {"$sort": {"total": -1}},
            ]
        )
    )
    return {
        "collection": COLLECTIONS["LISTS_ONLY"],
        "page": page,
        "limit": limit,
        "total": total,
        "populatedTotal": col.count_documents({"populated": True}),
        "pendingTotal": col.count_documents({"populated": {"$ne": True}}),
        "users": [{"user": u.get("_id") or "unknown", "total": u["total"], "populated": u["populated"]} for u in by_user],
        "hasMore": offset + len(docs) < total,
        "lists": [serialize_doc(d) for d in docs],
    }


@router.post("/letterboxd/lists-only/ingest")
def ingest_lists_only(body: ListsOnlyIngestRequest):
    if body.html.strip():
        return ingest_lists_only_html(
            body.html,
            directory_user=body.directoryUser,
            category=body.category,
            source_page_url=body.sourceUrl,
        )
    if body.items:
        return ingest_lists_only_items(
            body.items,
            directory_user=body.directoryUser,
            category=body.category,
            source_page_url=body.sourceUrl,
        )
    raise HTTPException(status_code=400, detail="Either html or items array is required")


@router.post("/letterboxd/lists-only/populate")
def populate_lists_only_endpoint(body: ListsOnlyPopulateRequest):
    return populate_from_lists_only(
        directory_user=body.directoryUser,
        limit=body.limit,
        resolve_limit=body.resolveLimit,
    )


@router.get("/letterboxd/categories")
def get_categories():
    agg = list(
        get_db()[COLLECTIONS["LISTS_ONLY"]].aggregate(
            [
                {
                    "$group": {
                        "_id": "$directoryUser",
                        "totalLists": {"$sum": 1},
                        "renderedLists": {
                            "$sum": {"$cond": [{"$gt": [{"$size": {"$ifNull": ["$previewImages", []]}}, 0]}, 1, 0]}
                        },
                        "syncedLists": {"$sum": {"$cond": [{"$gt": ["$expectedCount", 0]}, 1, 0]}},
                        "totalFilms": {"$sum": "$expectedCount"},
                    }
                },
                {"$sort": {"renderedLists": -1, "totalLists": -1}},
            ]
        )
    )
    return {
        "categories": [
            {
                "category": c.get("_id") or "other",
                "totalLists": c.get("totalLists", 0),
                "renderedLists": c.get("renderedLists", 0),
                "syncedLists": c.get("syncedLists", 0),
                "totalFilms": c.get("totalFilms", 0),
            }
            for c in agg
        ]
    }


@router.get("/letterboxd/lists")
def list_collections(
    page: int = Query(1, ge=1),
    limit: int = Query(24, ge=1, le=50),
    q: str = "",
    category: str = "",
    directoryUser: str = "",
    onlyRendered: bool = False,
    live: bool = False,
    x_letterboxd_cookie: str = Header(default=""),
    x_letterboxd_ua: str = Header(default=""),
):
    return search_lists(
        q=q,
        category=category,
        directory_user=directoryUser,
        only_rendered=onlyRendered,
        page=page,
        limit=limit,
        live=live,
        cookie_override=x_letterboxd_cookie,
        user_agent_override=x_letterboxd_ua,
    )


@router.get("/letterboxd/search")
def search_collections(
    q: str = "",
    query: str = "",
    page: int = Query(1, ge=1),
    limit: int = Query(24, ge=1, le=50),
    live: bool = True,
    x_letterboxd_cookie: str = Header(default=""),
    x_letterboxd_ua: str = Header(default=""),
):
    term = (q or query or "").strip()
    return search_lists(
        q=term,
        page=page,
        limit=limit,
        live=live,
        cookie_override=x_letterboxd_cookie,
        user_agent_override=x_letterboxd_ua,
    )


@router.get("/letterboxd/live/list")
def live_parse_list(
    url: str,
    page: int = Query(1, ge=1),
    x_letterboxd_cookie: str = Header(default=""),
    x_letterboxd_ua: str = Header(default=""),
):
    clean_url = (url or "").strip().rstrip("/") + "/"
    if not clean_url.startswith("https://letterboxd.com/") or "/list/" not in clean_url:
        raise HTTPException(status_code=400, detail="Valid Letterboxd list URL is required")
    target = clean_url if page == 1 else f"{re.sub(r'/page/\\d+/?$', '/', clean_url)}page/{page}/"
    try:
        html, _, _ = fetch_letterboxd_html(
            target,
            cookie_override=x_letterboxd_cookie,
            user_agent_override=x_letterboxd_ua,
        )
        parsed = parse_letterboxd_list_page(html, target)
        return {"ok": True, "url": clean_url, "page": page, **parsed}
    except CloudflareBlockedError as exc:
        return {"ok": False, "challengeRequired": True, "challengeUrl": target, "error": str(exc), "items": []}


@router.get("/letterboxd/live/film")
def live_parse_film(
    slug: str = "",
    url: str = "",
    x_letterboxd_cookie: str = Header(default=""),
    x_letterboxd_ua: str = Header(default=""),
):
    clean_slug = (slug or "").strip()
    if not clean_slug and url:
        m = re.search(r"/film/([^/]+)/?", url)
        clean_slug = m.group(1) if m else ""
    if not clean_slug:
        raise HTTPException(status_code=400, detail="slug or film url is required")
    target = f"https://letterboxd.com/film/{clean_slug}/"
    try:
        html, _, _ = fetch_letterboxd_html(
            target,
            cookie_override=x_letterboxd_cookie,
            user_agent_override=x_letterboxd_ua,
        )
        return {"ok": True, **parse_letterboxd_film_page(html, clean_slug)}
    except CloudflareBlockedError as exc:
        return {"ok": False, "challengeRequired": True, "challengeUrl": target, "error": str(exc)}


@router.get("/letterboxd/lists/{slug}")
def get_single_list(slug: str):
    doc = _find_list_by_identifier(slug)
    if not doc:
        raise HTTPException(status_code=404, detail="Letterboxd list not found")
    return serialize_doc(doc)


@router.post("/letterboxd/lists/scrape")
def scrape_list_endpoint(body: ScrapeListRequest):
    try:
        res = scrape_and_store_list(
            body.url,
            category=body.category,
            name_override=body.name,
            resolve_films=body.resolveFilms,
            resolve_limit=body.resolveLimit,
            max_pages=body.maxPages,
        )
        return {"ok": True, **res}
    except CloudflareBlockedError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.post("/letterboxd/lists/{slug}/refresh")
def refresh_list_endpoint(slug: str):
    doc = _find_list_by_identifier(slug)
    if not doc or not doc.get("url"):
        raise HTTPException(status_code=404, detail="Letterboxd list not found or missing URL")
    res = scrape_and_store_list(doc["url"], category=doc.get("category", ""), name_override=doc.get("name", ""))
    return {"ok": True, **res}


@router.post("/letterboxd/sync/curated")
def sync_curated(body: SyncCuratedRequest):
    return ensure_curated_seeds(scrape_missing=body.scrapeMissing, scrape_limit=body.limit, resolve_limit=body.resolveLimit)


@router.post("/letterboxd/sync/pending")
def sync_pending(body: SyncCuratedRequest):
    return sync_pending_lists(limit=body.limit, resolve_limit=body.resolveLimit)


@router.post("/letterboxd/sync/bulk", status_code=202)
def sync_bulk(body: BulkSyncRequest):
    if not body.urls:
        raise HTTPException(status_code=400, detail="urls array is required")
    job = start_bulk_scrape_job(
        body.urls,
        label=body.label,
        resolve_films=body.resolveFilms,
        resolve_limit=body.resolveLimit,
        max_pages=body.maxPages,
    )
    return {"ok": True, "job": job}


@router.get("/letterboxd/jobs/{job_id}")
def get_job(job_id: str):
    doc = get_db()[COLLECTIONS["LETTERBOXD_JOBS"]].find_one({"jobId": job_id})
    if not doc:
        raise HTTPException(status_code=404, detail="Job not found")
    return serialize_doc(doc)


@router.post("/letterboxd/ingest/html")
def ingest_html(body: IngestHtmlRequest):
    if body.kind == "list" and body.url:
        parsed = parse_letterboxd_list_page(body.html, body.url)
        identity = extract_list_identity(body.url)
        now = datetime.now(timezone.utc)
        get_db()[COLLECTIONS["LETTERBOXD_LISTS"]].update_one(
            {"slug": identity["slug"]},
            {
                "$set": {
                    "name": parsed["title"] or identity["listSlug"],
                    "description": parsed["description"],
                    "owner": parsed["owner"],
                    "category": body.category,
                    "url": identity["url"],
                    "updatedAt": now,
                },
                "$setOnInsert": {
                    "slug": identity["slug"],
                    "listSlug": identity["listSlug"],
                    "shortSlug": slugify(parsed["title"] or identity["listSlug"]),
                    "source": "letterboxd",
                    "username": "letterboxd",
                    "movieCount": 0,
                    "movies": [],
                    "syncStatus": "pending",
                    "createdAt": now,
                },
            },
            upsert=True,
        )
        return {"ok": True, "kind": "list", "parsedCount": len(parsed["items"]), "slug": identity["slug"]}

    ingested = ingest_directory_html(body.html, category=body.category, auto_scrape=body.autoScrape, resolve_limit=body.resolveLimit)
    return {"ok": True, "kind": "directory", **ingested}


@router.post("/letterboxd/ingest/json")
def ingest_json(body: IngestJsonRequest):
    if not body.lists:
        raise HTTPException(status_code=400, detail="lists array is required")
    res = ingest_discovered_lists(
        body.lists,
        default_category=body.category,
        auto_scrape=body.autoScrape,
        resolve_limit=body.resolveLimit,
    )
    return {"ok": True, **res}


@router.get("/letterboxd/directories")
def get_directory_presets():
    return {"directories": DIRECTORY_TARGETS}


@router.post("/letterboxd/crawl/directory")
def crawl_directory(body: CrawlDirectoryRequest):
    return crawl_directory_pages(
        body.baseUrl,
        start_page=body.startPage,
        end_page=body.endPage,
        category=body.category,
        auto_scrape=body.autoScrape,
        resolve_limit=body.resolveLimit,
        cookie_override=body.cookie,
        user_agent_override=body.userAgent,
    )


@router.post("/letterboxd/crawl/presets")
def crawl_preset_directories(body: CrawlPresetsRequest):
    results = []
    for target in DIRECTORY_TARGETS:
        res = crawl_directory_pages(
            target["baseUrl"],
            start_page=target["startPage"],
            end_page=target["endPage"],
            category=target["category"],
            auto_scrape=body.autoScrape,
            resolve_limit=body.resolveLimit,
            cookie_override=body.cookie,
            user_agent_override=body.userAgent,
        )
        results.append({"name": target["name"], **res})
    return {"ok": True, "results": results}


@router.get("/letterboxd/films")
def list_films(page: int = Query(1, ge=1), limit: int = Query(24, ge=1, le=100), q: str = ""):
    offset = (page - 1) * limit
    clean_q = (q or "").strip()
    flt = {}
    if clean_q:
        rx = {"$regex": re.escape(clean_q), "$options": "i"}
        flt = {"$or": [{"title": rx}, {"slug": rx}, {"director": rx}]}
    col = get_db()[COLLECTIONS["LETTERBOXD_FILMS"]]
    total = col.count_documents(flt)
    docs = list(col.find(flt).sort("updatedAt", -1).skip(offset).limit(limit))
    return {"page": page, "limit": limit, "total": total, "hasMore": offset + len(docs) < total, "films": [serialize_doc(d) for d in docs]}


@router.get("/letterboxd/films/{slug}")
def get_film(slug: str, refresh: bool = False):
    clean_slug = unquote(slug or "").strip()
    if refresh:
        film = resolve_letterboxd_film(clean_slug, refresh=True)
        return serialize_doc(film)
    doc = get_db()[COLLECTIONS["LETTERBOXD_FILMS"]].find_one({"slug": clean_slug})
    if not doc:
        doc = resolve_letterboxd_film(clean_slug, refresh=False)
        if not doc:
            raise HTTPException(status_code=404, detail="Film not found")
    return serialize_doc(doc)


@router.get("/letterboxd/tmdb/{tmdb_id}")
def lookup_tmdb(tmdb_id: int, resolve: bool = True):
    if tmdb_id <= 0:
        raise HTTPException(status_code=400, detail="Valid numeric tmdbId is required")
    film = get_db()[COLLECTIONS["LETTERBOXD_FILMS"]].find_one({"tmdbId": tmdb_id})
    if not film and resolve:
        # Attempt server-side redirect resolution via https://letterboxd.com/tmdb/<id>
        try:
            import httpx
            from app.config import settings
            with httpx.Client(follow_redirects=False, timeout=8.0) as client:
                r = client.get(
                    f"https://letterboxd.com/tmdb/{tmdb_id}",
                    headers={"User-Agent": settings.letterboxd_user_agent},
                )
                loc = r.headers.get("location", "")
                m = re.search(r"/film/([^/]+)/?", loc)
                if m:
                    film = resolve_letterboxd_film(m.group(1), refresh=False)
        except Exception:
            pass
    return {
        "tmdbId": tmdb_id,
        "mapped": bool(film),
        "letterboxdSlug": film.get("slug") if film else None,
        "letterboxdUrl": film.get("filmUrl") if film else None,
        "clientLookupUrl": f"https://letterboxd.com/tmdb/{tmdb_id}",
        "film": serialize_doc(film),
    }


@router.post("/letterboxd/tmdb/map")
def map_tmdb(body: TmdbMapRequest):
    m = re.search(r"/film/([^/]+)/?", body.letterboxdUrl or "")
    clean_slug = (body.letterboxdSlug or (m.group(1) if m else "")).strip()
    if not clean_slug:
        raise HTTPException(status_code=400, detail="letterboxdSlug or letterboxdUrl is required")
    film = resolve_letterboxd_film(clean_slug, refresh=False)
    if body.tmdbId and film and not film.get("tmdbId"):
        get_db()[COLLECTIONS["LETTERBOXD_FILMS"]].update_one(
            {"slug": clean_slug}, {"$set": {"tmdbId": int(body.tmdbId), "updatedAt": datetime.now(timezone.utc)}}
        )
        film["tmdbId"] = int(body.tmdbId)
    return {"ok": True, "film": serialize_doc(film)}


# ============================================================================
# Soulstash-compatible endpoints
# ============================================================================


@router.get("/collections/letterboxd")
@router.get("/letterboxd-collections")
def soulstash_list_collections(q: str = "", page: int = Query(1, ge=1), limit: int = Query(10, ge=1, le=50)):
    res = search_lists(q=q, page=page, limit=limit, live=False)
    return [to_soulstash_collection_entry(doc) for doc in res["lists"]]


@router.get("/letterboxd-collection/{slug}")
def soulstash_single_collection(slug: str):
    doc = _find_list_by_identifier(slug)
    if not doc:
        raise HTTPException(status_code=404, detail="Letterboxd collection not found")
    if (doc.get("syncStatus") == "pending" or doc.get("movieCount", 0) == 0) and doc.get("url"):
        res = scrape_and_store_list(doc["url"], category=doc.get("category", ""), name_override=doc.get("name", ""))
        return to_soulstash_collection_entry(res["list"])
    return to_soulstash_collection_entry(serialize_doc(doc))


@router.get("/collection/letterboxd/{collection_name}")
def soulstash_public_collection(collection_name: str):
    doc = _find_list_by_identifier(collection_name)
    if not doc:
        raise HTTPException(status_code=404, detail="Letterboxd collection not found")
    if (doc.get("syncStatus") == "pending" or doc.get("movieCount", 0) == 0) and doc.get("url"):
        active = scrape_and_store_list(doc["url"], category=doc.get("category", ""), name_override=doc.get("name", ""))["list"]
    else:
        active = serialize_doc(doc)
    return [
        {
            "_id": active.get("slug"),
            "name": active.get("name"),
            "isDeletable": False,
            "isPublic": True,
            "isPublished": True,
            "description": active.get("description") or "",
            "banner": active.get("banner") or "https://cdn.imgchest.com/files/b23d0bfcaa8b.jpg",
            "movieCount": active.get("movieCount") or 0,
            "movies": active.get("movies") or [],
            "source": "letterboxd",
        }
    ]


@router.get("/search/collections")
def soulstash_search_collections(q: str = ""):
    clean_q = (q or "").strip()
    if len(clean_q) < 2:
        return {"query": clean_q, "results": []}
    res = search_lists(q=clean_q, page=1, limit=20, live=False)
    return {
        "query": clean_q,
        "results": [
            {
                "id": f"letterboxd-{doc['slug']}",
                "slug": doc["slug"],
                "name": doc["name"],
                "title": doc["name"],
                "overview": doc.get("description") or "",
                "description": doc.get("description") or "",
                "poster_path": doc.get("banner") or "",
                "backdrop_path": doc.get("banner") or "",
                "item_count": doc.get("movieCount") or 0,
                "source": "letterboxd",
                "publisher": "Letterboxd",
                "media_type": "Collection",
            }
            for doc in res["lists"]
        ],
    }


@router.post("/collections/letterboxd/import")
def soulstash_import_collection(body: ImportLetterboxdRequest):
    res = scrape_and_store_list(body.url, category=body.category, name_override=body.name)
    lst = res["list"]
    if body.description and not lst.get("description"):
        get_db()[COLLECTIONS["LETTERBOXD_LISTS"]].update_one(
            {"slug": lst["slug"]}, {"$set": {"description": body.description}}
        )
        lst["description"] = body.description
    return to_soulstash_collection_entry(lst)
