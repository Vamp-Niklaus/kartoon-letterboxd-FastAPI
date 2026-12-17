"""One-off: fill searchTitle and drop the scraper's personal fields. Run locally."""

from __future__ import annotations

import sys
from pathlib import Path

from pymongo import UpdateOne

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import COLLECTIONS, connect_db
from app.kartoons.normalize import PERSONAL_KEYS, normalize_title


def main() -> None:
    db = connect_db()
    unset = {key: "" for key in PERSONAL_KEYS if key != "searchTitle"}
    for key in ("KARTOONS_MOVIES", "KARTOONS_SHOWS"):
        col = db[COLLECTIONS[key]]
        pending = col.count_documents({"searchTitle": {"$exists": False}})
        print(key, "missing searchTitle", pending)
        while True:
            docs = list(col.find({"searchTitle": {"$exists": False}}, {"title": 1}).limit(500))
            if not docs:
                break
            ops = [
                UpdateOne(
                    {"_id": doc["_id"]},
                    {"$set": {"searchTitle": normalize_title(doc.get("title") or "")}, "$unset": unset},
                )
                for doc in docs
            ]
            col.bulk_write(ops, ordered=False)
            print("  updated", len(ops))


if __name__ == "__main__":
    main()
