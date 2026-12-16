import argparse
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from pymongo import ASCENDING

from app.db import COLLECTIONS, close_db, connect_db
from app.letterboxd.list_service import scrape_and_store_list


def main() -> None:
    parser = argparse.ArgumentParser(description="High-speed sync of pending Letterboxd lists into MONGODB_URI2")
    parser.add_argument("--workers", type=int, default=8, help="Concurrent list workers (default: 8)")
    parser.add_argument("--resolve-limit", type=int, default=5, help="Films to resolve per list for collage posters (0 = all)")
    parser.add_argument("--limit", type=int, default=0, help="Max pending lists to process (0 = all)")
    args = parser.parse_args()

    db = connect_db()
    cursor = (
        db[COLLECTIONS["LETTERBOXD_LISTS"]]
        .find({"$or": [{"syncStatus": "pending"}, {"movieCount": 0}]}, {"url": 1, "category": 1, "name": 1})
        .sort([("popularityRank", ASCENDING), ("createdAt", ASCENDING)])
    )
    if args.limit > 0:
        cursor = cursor.limit(args.limit)
    targets = list(cursor)

    total = len(targets)
    print(f"Found {total} pending lists. Starting fast sync (workers={args.workers}, resolve_limit={args.resolve_limit})...")
    if not total:
        close_db()
        return

    t0 = time.time()
    ok = 0
    err = 0

    def _work(t: dict) -> str:
        res = scrape_and_store_list(
            t["url"],
            category=t.get("category", ""),
            name_override=t.get("name", ""),
            resolve_films=True,
            resolve_limit=args.resolve_limit,
        )
        return f"{res['list']['name']} ({res['list']['movieCount']} films)"

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(_work, t): t for t in targets}
        for i, fut in enumerate(as_completed(futures), 1):
            t = futures[fut]
            try:
                msg = fut.result()
                ok += 1
                if i % 10 == 0 or i == total:
                    elapsed = round(time.time() - t0, 1)
                    print(f"[{i}/{total}] ok={ok} err={err} ({elapsed}s) -> {msg}")
            except Exception as exc:
                err += 1
                print(f"[{i}/{total}] FAILED {t['url']}: {exc}")

    print(f"Done in {round(time.time() - t0, 1)}s: ok={ok}, err={err}")
    close_db()


if __name__ == "__main__":
    main()
