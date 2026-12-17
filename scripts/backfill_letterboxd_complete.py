"""One-off: mark scraped Letterboxd lists complete or not. Run locally."""

from __future__ import annotations

import sys
from pathlib import Path

from pymongo import UpdateOne

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import COLLECTIONS, connect_db
from app.letterboxd.completeness import compute_completeness


def main() -> None:
    db = connect_db()
    col = db[COLLECTIONS["LISTS_ONLY"]]
    complete = 0
    scanned = 0
    batch = []
    for doc in col.find({"movies.0": {"$exists": True}}, {"movies": 1, "movieCount": 1, "expectedCount": 1, "populated": 1}):
        scanned += 1
        stats = compute_completeness(doc)
        if stats["isComplete"]:
            complete += 1
        batch.append(UpdateOne({"_id": doc["_id"]}, {"$set": stats}))
        if len(batch) >= 200:
            col.bulk_write(batch, ordered=False)
            batch = []
    if batch:
        col.bulk_write(batch, ordered=False)
    print(f"scanned {scanned}, complete {complete}")


if __name__ == "__main__":
    main()
