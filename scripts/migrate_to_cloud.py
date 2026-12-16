from pymongo import MongoClient, UpdateOne

from app.config import settings
from app.db import init_indexes


def main() -> None:
    if not settings.mongodb_uri2:
        raise RuntimeError("MONGODB_URI2 is not set in .env")

    src = MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=5000)[settings.mongodb_db_name]
    dst_client = MongoClient(settings.mongodb_uri2, serverSelectionTimeoutMS=10000)
    dst_client.admin.command("ping")
    dst = dst_client[settings.mongodb_db_name]
    init_indexes(dst)

    for name in ["letterboxd_lists", "letterboxd_films", "letterboxd_jobs"]:
        docs = list(src[name].find({}))
        if not docs:
            print(f"{name}: 0 docs to copy")
            continue
        key_field = "jobId" if name == "letterboxd_jobs" else "slug"
        ops = []
        for d in docs:
            d_clean = {k: v for k, v in d.items() if k != "_id"}
            ops.append(UpdateOne({key_field: d_clean[key_field]}, {"$set": d_clean}, upsert=True))
        res = dst[name].bulk_write(ops, ordered=False)
        print(
            f"{name}: copied={len(docs)} upserted={res.upserted_count} "
            f"modified={res.modified_count} total_in_cloud={dst[name].count_documents({})}"
        )


if __name__ == "__main__":
    main()
