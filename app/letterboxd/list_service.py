import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from pymongo import ASCENDING, DESCENDING

from app.config import settings
from app.db import COLLECTIONS, get_db
from app.letterboxd.curated_seeds import CURATED_LETTERBOXD_LISTS
from app.letterboxd.events import event_bus
from app.letterboxd.film_resolver import resolve_films_batch, to_soulstash_movie_item
from app.letterboxd.http_client import CloudflareBlockedError, fetch_letterboxd_html
from app.letterboxd.parser import (
    extract_list_identity,
    parse_letterboxd_list_directory,
    parse_letterboxd_list_page,
    slugify,
)


def serialize_doc(doc: dict | None) -> dict | None:
    if doc is None:
        return None
    out = {}
    for k, v in doc.items():
        if k == "_id":
            out["_id"] = str(v)
        elif isinstance(v, datetime):
            dt = v if v.tzinfo else v.replace(tzinfo=timezone.utc)
            out[k] = dt.isoformat()
        else:
            out[k] = v
    return out


def scrape_and_store_list(
    raw_url: str,
    *,
    category: str = "",
    name_override: str = "",
    resolve_films: bool = True,
    resolve_limit: int = 0,
    max_pages: int = 100,
) -> dict:
    identity = extract_list_identity(raw_url)
    lists_col = get_db()[COLLECTIONS["LETTERBOXD_LISTS"]]
    existing = lists_col.find_one({"$or": [{"slug": identity["slug"]}, {"url": identity["url"]}]})

    current_url = identity["url"]
    page = 0
    list_meta = {
        "title": name_override or (existing.get("name") if existing else "") or "",
        "description": (existing.get("description") if existing else "") or "",
        "owner": identity["owner"],
    }
    raw_items: list[dict] = []
    seen_slugs: set[str] = set()

    while current_url and page < max_pages:
        page += 1
        html, _, _ = fetch_letterboxd_html(current_url)
        parsed = parse_letterboxd_list_page(html, current_url)

        if page == 1:
            if parsed["title"]:
                list_meta["title"] = name_override or parsed["title"]
            if parsed["description"]:
                list_meta["description"] = parsed["description"]
            if parsed["owner"]:
                list_meta["owner"] = parsed["owner"]

        for item in parsed["items"]:
            if item["filmSlug"] in seen_slugs:
                continue
            seen_slugs.add(item["filmSlug"])
            raw_items.append(item)

        event_bus.publish(
            "list:progress",
            {
                "slug": identity["slug"],
                "stage": "pages",
                "page": page,
                "totalPages": parsed["totalPages"],
                "filmsFound": len(raw_items),
            },
        )

        current_url = parsed["nextUrl"]

    if resolve_films and raw_items:
        def _on_prog(done: int, total: int):
            if done % 10 == 0 or done == total:
                event_bus.publish(
                    "list:progress",
                    {"slug": identity["slug"], "stage": "films", "resolved": done, "total": total},
                )

        resolved_batch = resolve_films_batch(raw_items, limit=resolve_limit, on_progress=_on_prog)
        movies = [to_soulstash_movie_item(b["item"], b["resolved"]) for b in resolved_batch]
    else:
        movies = [to_soulstash_movie_item(item, None) for item in raw_items]

    first_backdrop = next((m["backdrop_path"] for m in movies if m.get("backdrop_path")), "")
    banner = (
        first_backdrop
        if first_backdrop.startswith("http")
        else (f"https://image.tmdb.org/t/p/w1280{first_backdrop}" if first_backdrop else (existing.get("banner", "") if existing else ""))
    )

    prev_slugs = {m.get("letterboxdSlug") or m.get("slug") or str(m.get("id")) for m in (existing.get("movies", []) if existing else [])}
    next_slugs = {m.get("letterboxdSlug") or str(m.get("id")) for m in movies}
    added_count = len(next_slugs - prev_slugs)
    removed_count = len(prev_slugs - next_slugs)

    now = datetime.now(timezone.utc)
    final_name = list_meta["title"] or identity["listSlug"].replace("-", " ")
    from app.letterboxd.completeness import compute_completeness

    expected = int((existing or {}).get("expectedCount") or len(movies) or 0)
    completeness = compute_completeness(
        {"populated": True, "movieCount": len(movies), "expectedCount": expected, "movies": movies}
    )
    doc = {
        "slug": identity["slug"],
        "listSlug": identity["listSlug"],
        "shortSlug": slugify(final_name),
        "url": identity["url"],
        "name": final_name,
        "description": list_meta["description"] or "",
        "owner": list_meta["owner"] or identity["owner"],
        "category": category or (existing.get("category") if existing else "") or "Community Lists",
        "source": "letterboxd",
        "username": "letterboxd",
        "banner": banner,
        "movieCount": len(movies),
        "movies": movies,
        "pagesScraped": page,
        "syncStatus": "synced",
        "lastError": "",
        "lastSyncedAt": now,
        "updatedAt": now,
        "resolvedCount": completeness["resolvedCount"],
        "isComplete": completeness["isComplete"],
    }
    lists_col.update_one(
        {"slug": identity["slug"]},
        {"$set": doc, "$setOnInsert": {"createdAt": now}},
        upsert=True,
    )
    get_db()[COLLECTIONS["LISTS_ONLY"]].update_one(
        {"slug": identity["slug"]},
        {"$set": {"populated": True, "populatedAt": now, "syncStatus": "populated", "updatedAt": now}},
    )

    diff = {"addedCount": added_count, "removedCount": removed_count, "movieCount": len(movies)}
    event_bus.publish("list:updated", {"slug": identity["slug"], "name": final_name, "url": identity["url"], **diff})
    return {"list": serialize_doc(doc), "diff": diff}


def ensure_curated_seeds(*, scrape_missing: bool = False, scrape_limit: int = 0, resolve_limit: int = 0) -> dict:
    lists_col = get_db()[COLLECTIONS["LETTERBOXD_LISTS"]]
    now = datetime.now(timezone.utc)
    inserted = 0

    for idx, seed in enumerate(CURATED_LETTERBOXD_LISTS):
        identity = extract_list_identity(seed["url"])
        res = lists_col.update_one(
            {"slug": identity["slug"]},
            {
                "$setOnInsert": {
                    "slug": identity["slug"],
                    "listSlug": identity["listSlug"],
                    "shortSlug": slugify(seed["name"]),
                    "url": identity["url"],
                    "name": seed["name"],
                    "description": "",
                    "owner": seed.get("owner") or identity["owner"],
                    "category": seed["category"],
                    "source": "letterboxd",
                    "username": "letterboxd",
                    "banner": "",
                    "expectedCount": seed.get("expectedCount", 0),
                    "movieCount": 0,
                    "movies": [],
                    "popularityRank": idx + 1,
                    "syncStatus": "pending",
                    "lastSyncedAt": None,
                    "createdAt": now,
                    "updatedAt": now,
                }
            },
            upsert=True,
        )
        if res.upserted_id is not None:
            inserted += 1

    job = None
    if scrape_missing:
        cursor = (
            lists_col.find({"$or": [{"syncStatus": "pending"}, {"movieCount": 0}]}, {"url": 1, "category": 1, "name": 1})
            .sort("popularityRank", ASCENDING)
        )
        if scrape_limit > 0:
            cursor = cursor.limit(scrape_limit)
        targets = list(cursor)
        if targets:
            job = start_bulk_scrape_job(targets, label="curated-seed-sync", resolve_limit=resolve_limit)

    return {"totalCurated": len(CURATED_LETTERBOXD_LISTS), "inserted": inserted, "job": job}


_JOB_SEMAPHORE = threading.Semaphore(1)


def sync_pending_lists(*, limit: int = 0, resolve_limit: int = 5) -> dict:
    lists_col = get_db()[COLLECTIONS["LETTERBOXD_LISTS"]]
    cursor = (
        lists_col.find({"$or": [{"syncStatus": "pending"}, {"movieCount": 0}]}, {"url": 1, "category": 1, "name": 1})
        .sort([("popularityRank", ASCENDING), ("createdAt", ASCENDING)])
    )
    if limit > 0:
        cursor = cursor.limit(limit)
    targets = list(cursor)
    if not targets:
        return {"pending": 0, "job": None}
    job = start_bulk_scrape_job(targets, label="pending-lists-sync", resolve_limit=resolve_limit)
    return {"pending": len(targets), "job": job}


def start_bulk_scrape_job(
    targets: list,
    *,
    label: str = "bulk-scrape",
    resolve_films: bool = True,
    resolve_limit: int = 0,
    max_pages: int = 100,
) -> dict:
    job_id = str(uuid.uuid4())
    jobs_col = get_db()[COLLECTIONS["LETTERBOXD_JOBS"]]
    now = datetime.now(timezone.utc)
    job_doc = {
        "jobId": job_id,
        "label": label,
        "status": "running",
        "total": len(targets),
        "completed": 0,
        "succeeded": 0,
        "failed": 0,
        "errors": [],
        "startedAt": now,
        "finishedAt": None,
    }
    jobs_col.insert_one(dict(job_doc))
    lock = threading.Lock()

    def _scrape_one(target):
        url = target if isinstance(target, str) else target["url"]
        cat = "" if isinstance(target, str) else target.get("category", "")
        name = "" if isinstance(target, str) else target.get("name", "")
        scrape_and_store_list(
            url,
            category=cat,
            name_override=name,
            resolve_films=resolve_films,
            resolve_limit=resolve_limit,
            max_pages=max_pages,
        )
        return url

    def _runner():
        with _JOB_SEMAPHORE:
            event_bus.publish("job:started", {"jobId": job_id, "label": label, "total": len(targets)})
            workers = min(2, max(1, len(targets)))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = {pool.submit(_scrape_one, t): t for t in targets}
                for fut in as_completed(futures):
                    t = futures[fut]
                    url = t if isinstance(t, str) else t["url"]
                    try:
                        fut.result()
                        with lock:
                            job_doc["succeeded"] += 1
                    except Exception as exc:
                        with lock:
                            job_doc["failed"] += 1
                            job_doc["errors"].append({"url": url, "error": str(exc)})
                    with lock:
                        job_doc["completed"] += 1
                        snap = {
                            "completed": job_doc["completed"],
                            "succeeded": job_doc["succeeded"],
                            "failed": job_doc["failed"],
                            "errors": job_doc["errors"][-20:],
                        }
                    if snap["completed"] % 2 == 0 or snap["completed"] == job_doc["total"]:
                        jobs_col.update_one({"jobId": job_id}, {"$set": snap})
                    event_bus.publish(
                        "job:progress",
                        {
                            "jobId": job_id,
                            "completed": snap["completed"],
                            "total": job_doc["total"],
                            "succeeded": snap["succeeded"],
                            "failed": snap["failed"],
                        },
                    )

            job_doc["status"] = "completed"
            job_doc["finishedAt"] = datetime.now(timezone.utc)
            jobs_col.update_one({"jobId": job_id}, {"$set": {"status": "completed", "finishedAt": job_doc["finishedAt"]}})
            event_bus.publish(
                "job:completed",
                {
                    "jobId": job_id,
                    "label": label,
                    "total": job_doc["total"],
                    "succeeded": job_doc["succeeded"],
                    "failed": job_doc["failed"],
                },
            )

    threading.Thread(target=_runner, daemon=True).start()
    return serialize_doc(job_doc)


def ingest_lists_only_items(
    items: list[dict],
    *,
    directory_user: str = "",
    category: str = "",
    source_page_url: str = "",
) -> dict:
    """
    Stores discovered list links and their 5 card preview poster images into the
    dedicated `lists-only` collection without populating individual film lists yet.
    """
    from pymongo import UpdateOne

    col = get_db()[COLLECTIONS["LISTS_ONLY"]]
    synced_slugs = {
        doc["slug"]
        for doc in get_db()[COLLECTIONS["LETTERBOXD_LISTS"]].find(
            {"syncStatus": "synced", "movieCount": {"$gt": 0}}, {"slug": 1}
        )
    }
    now = datetime.now(timezone.utc)
    ops = []
    seen: set[str] = set()

    for raw in items:
        raw_url = (raw.get("url") or "").strip()
        if not raw_url or "/list/" not in raw_url:
            continue
        identity = extract_list_identity(raw_url)
        if identity["slug"] in seen:
            continue
        seen.add(identity["slug"])

        name = (raw.get("name") or "").strip() or identity["listSlug"].replace("-", " ")
        owner = (raw.get("owner") or "").strip() or identity["owner"]
        dir_user = (raw.get("directoryUser") or directory_user or owner or "").strip()
        cat = (raw.get("category") or category or f"user:{dir_user}").strip()
        expected = int(raw.get("movieCount") or raw.get("expectedCount") or 0)
        desc = (raw.get("description") or "").strip()

        raw_imgs = raw.get("previewImages") or []
        preview_posters = raw.get("previewPosters") or []
        if not raw_imgs and preview_posters:
            raw_imgs = [p.get("posterUrl") or p.get("poster_path") or "" for p in preview_posters]
        preview_images = [str(u).strip() for u in raw_imgs if str(u).strip()][:5]
        if not preview_posters and preview_images:
            preview_posters = [{"title": "", "filmSlug": "", "posterUrl": u} for u in preview_images]

        is_populated = identity["slug"] in synced_slugs
        ops.append(
            UpdateOne(
                {"slug": identity["slug"]},
                {
                    "$set": {
                        "slug": identity["slug"],
                        "listSlug": identity["listSlug"],
                        "url": identity["url"],
                        "name": name,
                        "owner": owner,
                        "directoryUser": dir_user,
                        "category": cat,
                        "expectedCount": expected,
                        "description": desc,
                        "previewImages": preview_images,
                        "previewPosters": preview_posters[:5],
                        "sourcePageUrl": raw.get("sourcePageUrl") or source_page_url,
                        "updatedAt": now,
                    },
                    "$setOnInsert": {
                        "populated": is_populated,
                        "populatedAt": now if is_populated else None,
                        "syncStatus": "populated" if is_populated else "lists-only",
                        "createdAt": now,
                    },
                },
                upsert=True,
            )
        )

    upserted = 0
    if ops:
        res = col.bulk_write(ops, ordered=False)
        upserted = res.upserted_count

    return {
        "discovered": len(seen),
        "upserted": upserted,
        "collection": COLLECTIONS["LISTS_ONLY"],
        "totalStored": col.count_documents({}),
    }


def ingest_lists_only_html(
    html: str,
    *,
    directory_user: str = "",
    category: str = "",
    source_page_url: str = "",
) -> dict:
    parsed = parse_letterboxd_list_directory(html)
    res = ingest_lists_only_items(
        parsed["results"],
        directory_user=directory_user,
        category=category,
        source_page_url=source_page_url,
    )
    return {
        **res,
        "lists": parsed["results"],
        "nextUrl": parsed["nextUrl"],
    }


def populate_from_lists_only(*, directory_user: str = "", limit: int = 0, resolve_limit: int = 5) -> dict:
    """
    Populates individual lists from `lists-only` into `letterboxd_lists` + `letterboxd_films`.
    """
    col = get_db()[COLLECTIONS["LISTS_ONLY"]]
    flt: dict = {"populated": {"$ne": True}}
    if directory_user.strip():
        flt["directoryUser"] = directory_user.strip()
    cursor = col.find(flt, {"url": 1, "category": 1, "name": 1}).sort("createdAt", ASCENDING)
    if limit > 0:
        cursor = cursor.limit(limit)
    targets = list(cursor)
    if not targets:
        return {"pending": 0, "job": None}
    job = start_bulk_scrape_job(targets, label="populate-lists-only", resolve_limit=resolve_limit)
    return {"pending": len(targets), "job": job}


def ingest_discovered_lists(items: list[dict], *, default_category: str = "Discovered Lists", auto_scrape: bool = True, resolve_limit: int = 5) -> dict:
    from pymongo import UpdateOne

    lists_col = get_db()[COLLECTIONS["LETTERBOXD_LISTS"]]
    now = datetime.now(timezone.utc)
    ops = []
    to_scrape = []
    seen: set[str] = set()

    for raw in items:
        raw_url = (raw.get("url") or "").strip()
        if not raw_url or "/list/" not in raw_url:
            continue
        identity = extract_list_identity(raw_url)
        if identity["slug"] in seen:
            continue
        seen.add(identity["slug"])

        name = (raw.get("name") or "").strip() or identity["listSlug"].replace("-", " ")
        owner = (raw.get("owner") or "").strip() or identity["owner"]
        cat = (raw.get("category") or "").strip() or default_category
        expected = int(raw.get("movieCount") or raw.get("expectedCount") or 0)
        desc = (raw.get("description") or "").strip()

        ops.append(
            UpdateOne(
                {"slug": identity["slug"]},
                {
                    "$set": {
                        "name": name,
                        "owner": owner,
                        "description": desc,
                        "expectedCount": expected,
                        "updatedAt": now,
                    },
                    "$setOnInsert": {
                        "slug": identity["slug"],
                        "listSlug": identity["listSlug"],
                        "shortSlug": slugify(name),
                        "url": identity["url"],
                        "category": cat,
                        "source": "letterboxd",
                        "username": "letterboxd",
                        "banner": "",
                        "movieCount": 0,
                        "movies": [],
                        "syncStatus": "pending",
                        "lastSyncedAt": None,
                        "createdAt": now,
                    },
                },
                upsert=True,
            )
        )
        if auto_scrape:
            to_scrape.append({"url": identity["url"], "category": cat, "name": name})

    upserted = 0
    if ops:
        res = lists_col.bulk_write(ops, ordered=False)
        upserted = res.upserted_count

    job = start_bulk_scrape_job(to_scrape, label=f"ingest-{slugify(default_category)}", resolve_limit=resolve_limit) if (auto_scrape and to_scrape) else None
    return {"discovered": len(seen), "upserted": upserted, "job": job}


def ingest_directory_html(html: str, *, category: str = "Discovered Lists", auto_scrape: bool = False, resolve_limit: int = 5) -> dict:
    parsed = parse_letterboxd_list_directory(html)
    lists_col = get_db()[COLLECTIONS["LETTERBOXD_LISTS"]]
    now = datetime.now(timezone.utc)
    upserted = 0
    to_scrape = []

    for item in parsed["results"]:
        res = lists_col.update_one(
            {"slug": item["slug"]},
            {
                "$set": {
                    "name": item["name"],
                    "owner": item["owner"],
                    "description": item["description"],
                    "expectedCount": item["movieCount"],
                    "updatedAt": now,
                },
                "$setOnInsert": {
                    "slug": item["slug"],
                    "listSlug": item["listSlug"],
                    "shortSlug": slugify(item["name"]),
                    "url": item["url"],
                    "category": category,
                    "source": "letterboxd",
                    "username": "letterboxd",
                    "banner": "",
                    "movieCount": 0,
                    "movies": [],
                    "syncStatus": "pending",
                    "lastSyncedAt": None,
                    "createdAt": now,
                },
            },
            upsert=True,
        )
        if res.upserted_id is not None:
            upserted += 1
        if auto_scrape:
            to_scrape.append({"url": item["url"], "category": category, "name": item["name"]})

    job = start_bulk_scrape_job(to_scrape, label=f"ingest-{slugify(category)}", resolve_limit=resolve_limit) if (auto_scrape and to_scrape) else None
    return {
        "discovered": len(parsed["results"]),
        "upserted": upserted,
        "lists": parsed["results"],
        "nextUrl": parsed["nextUrl"],
        "job": job,
    }


def crawl_directory_pages(
    base_url: str,
    *,
    start_page: int = 1,
    end_page: int = 10,
    category: str = "Directory Lists",
    auto_scrape: bool = True,
    resolve_limit: int = 5,
    cookie_override: str = "",
    user_agent_override: str = "",
) -> dict:
    """
    Walks directory pages (e.g. https://letterboxd.com/official/lists/page/1/ .. page/45/),
    discovers every collection, stores them in MongoDB, and optionally queues fast scraping.
    """
    clean_base = base_url.rstrip("/")
    clean_base = re.sub(r"/page/\d+$", "", clean_base, flags=re.IGNORECASE) + "/"

    pages_crawled = 0
    total_discovered = 0
    total_upserted = 0
    discovered_targets: list[dict] = []
    seen_urls: set[str] = set()
    blocked = False
    block_error = ""

    for p in range(max(1, start_page), max(start_page, end_page) + 1):
        page_url = clean_base if p == 1 else f"{clean_base}page/{p}/"
        try:
            html, _, _ = fetch_letterboxd_html(
                page_url,
                cookie_override=cookie_override,
                user_agent_override=user_agent_override,
            )
        except CloudflareBlockedError as exc:
            blocked = True
            block_error = str(exc)
            break

        pages_crawled += 1
        ing = ingest_directory_html(html, category=category, auto_scrape=False)
        total_discovered += ing["discovered"]
        total_upserted += ing["upserted"]

        for lst in ing["lists"]:
            if lst["url"] not in seen_urls:
                seen_urls.add(lst["url"])
                discovered_targets.append({"url": lst["url"], "category": category, "name": lst["name"]})

        event_bus.publish(
            "directory:progress",
            {"baseUrl": clean_base, "page": p, "endPage": end_page, "discovered": total_discovered},
        )

        if not ing["nextUrl"] or ing["discovered"] == 0:
            break

    job = None
    if auto_scrape and discovered_targets:
        job = start_bulk_scrape_job(discovered_targets, label=f"directory-{slugify(category)}", resolve_limit=resolve_limit)

    return {
        "baseUrl": clean_base,
        "pagesCrawled": pages_crawled,
        "totalDiscovered": total_discovered,
        "totalUpserted": total_upserted,
        "cloudflareBlocked": blocked,
        "error": block_error,
        "job": job,
    }


def search_lists(
    *,
    q: str = "",
    category: str = "",
    directory_user: str = "",
    only_rendered: bool = False,
    page: int = 1,
    limit: int = 24,
    live: bool = False,
    cookie_override: str = "",
    user_agent_override: str = "",
) -> dict:
    lists_col = get_db()[COLLECTIONS["LISTS_ONLY"]]
    clean_q = (q or "").strip()
    clean_user = (directory_user or "").strip()
    offset = (page - 1) * limit

    flt: dict = {}
    if only_rendered:
        flt["previewImages.0"] = {"$exists": True}
    if clean_user:
        flt["directoryUser"] = clean_user
    if category:
        flt["category"] = {"$regex": f"^{re.escape(category)}$", "$options": "i"}
    if clean_q:
        rx = {"$regex": re.escape(clean_q), "$options": "i"}
        flt["$or"] = [
            {"name": rx},
            {"description": rx},
            {"owner": rx},
            {"directoryUser": rx},
            {"slug": rx},
            {"category": rx},
        ]

    total = lists_col.count_documents(flt)
    db_docs = list(
        lists_col.find(flt)
        .sort([("expectedCount", DESCENDING), ("updatedAt", DESCENDING)])
        .skip(offset)
        .limit(limit)
    )
    serialized_db = [serialize_doc(d) for d in db_docs]

    live_blocked = False
    live_discovered: list[dict] = []
    live_has_next = False

    if live and clean_q:
        encoded_q = quote(clean_q, safe="")
        search_url = f"https://letterboxd.com/search/lists/{encoded_q}/page/{page}/" if page > 1 else f"https://letterboxd.com/search/lists/{encoded_q}/"
        try:
            html, _, _ = fetch_letterboxd_html(
                search_url,
                cookie_override=cookie_override,
                user_agent_override=user_agent_override,
            )
            parsed = parse_letterboxd_list_directory(html)
            live_discovered = [
                {
                    **item,
                    "expectedCount": item.get("movieCount", 0),
                    "directoryUser": item.get("owner", ""),
                    "category": "Live Letterboxd Search",
                    "source": "letterboxd-live",
                }
                for item in parsed["results"]
            ]
            live_has_next = bool(parsed["nextUrl"])
            if live_discovered:
                merged: list[dict] = []
                seen_urls: set[str] = set()
                for item in [*serialized_db, *live_discovered]:
                    u = item.get("url") or item.get("slug")
                    if not u or u in seen_urls:
                        continue
                    seen_urls.add(u)
                    merged.append(item)
                return {
                    "query": clean_q,
                    "page": page,
                    "limit": limit,
                    "total": max(total, len(merged)),
                    "hasMore": (offset + len(db_docs) < total) or live_has_next,
                    "liveSearchBlocked": False,
                    "clientSearchUrl": search_url,
                    "liveDiscoveredCount": len(live_discovered),
                    "lists": merged,
                }
        except CloudflareBlockedError:
            live_blocked = True
        except Exception as exc:
            print(f"[LiveSearch] Error querying {search_url}: {exc}")

    return {
        "query": clean_q,
        "page": page,
        "limit": limit,
        "total": total,
        "hasMore": (offset + len(db_docs) < total) or live_has_next,
        "liveSearchBlocked": live_blocked,
        "clientSearchUrl": (
            f"https://letterboxd.com/search/lists/{quote(clean_q, safe='')}/page/{page}/"
            if (clean_q and page > 1)
            else (f"https://letterboxd.com/search/lists/{quote(clean_q, safe='')}/" if clean_q else None)
        ),
        "liveDiscoveredCount": len(live_discovered),
        "lists": serialized_db,
    }


def to_soulstash_collection_entry(doc: dict) -> dict:
    movies = doc.get("movies") or []
    return {
        "username": "letterboxd",
        "source": "letterboxd",
        "slug": doc.get("slug"),
        "category": doc.get("category") or "Letterboxd",
        "url": doc.get("url"),
        "lastSyncedAt": doc.get("lastSyncedAt"),
        "collection": {
            "name": doc.get("name"),
            "slug": doc.get("slug"),
            "description": doc.get("description") or "",
            "banner": doc.get("banner") or "",
            "movieCount": doc.get("movieCount") or len(movies),
            "movies": movies,
        },
    }


def start_auto_sync_scheduler() -> None:
    if settings.auto_sync_interval_hours <= 0:
        return

    def _loop():
        interval_sec = settings.auto_sync_interval_hours * 3600
        while True:
            time.sleep(interval_sec)
            try:
                cutoff = datetime.now(timezone.utc) - timedelta(hours=settings.stale_list_hours)
                stale = list(
                    get_db()[COLLECTIONS["LETTERBOXD_LISTS"]]
                    .find({"$or": [{"lastSyncedAt": {"$lt": cutoff}}, {"lastSyncedAt": None}]}, {"url": 1, "category": 1, "name": 1})
                    .sort("popularityRank", ASCENDING)
                    .limit(10)
                )
                if stale:
                    start_bulk_scrape_job(stale, label="scheduled-auto-sync")
            except Exception:
                pass

    threading.Thread(target=_loop, daemon=True).start()
