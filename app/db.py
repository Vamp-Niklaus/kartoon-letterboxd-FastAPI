from pymongo import ASCENDING, DESCENDING, MongoClient, TEXT
from pymongo.database import Database

from app.config import settings

COLLECTIONS = {
    "LISTS_ONLY": "lists-only",
    "KARTOONS_AUTH": "kartoons_auth",
    # Aliases kept only for legacy callers; do not auto-create separate collections.
    "LETTERBOXD_LISTS": "lists-only",
    "LETTERBOXD_FILMS": "letterboxd_films",
    "LETTERBOXD_JOBS": "letterboxd_jobs",
}

_client: MongoClient | None = None
_db: Database | None = None


def connect_db() -> Database:
    global _client, _db
    if _db is not None:
        return _db
    uri = settings.active_mongodb_uri
    _client = MongoClient(uri, serverSelectionTimeoutMS=10000, maxPoolSize=20)
    _client.admin.command("ping")
    _db = _client[settings.mongodb_db_name]
    init_indexes(_db)
    return _db


def get_db() -> Database:
    if _db is None:
        return connect_db()
    return _db


def close_db() -> None:
    global _client, _db
    if _client is not None:
        _client.close()
        _client = None
        _db = None


def init_indexes(database: Database) -> None:
    lists_only = database[COLLECTIONS["LISTS_ONLY"]]
    lists_only.create_index([("slug", ASCENDING)], unique=True)
    lists_only.create_index([("url", ASCENDING)], unique=True, sparse=True)
    lists_only.create_index([("directoryUser", ASCENDING), ("expectedCount", DESCENDING)])
    lists_only.create_index([("category", ASCENDING), ("expectedCount", DESCENDING)])
    lists_only.create_index(
        [("name", TEXT), ("description", TEXT), ("owner", TEXT), ("directoryUser", TEXT)],
        name="lists_only_text",
    )
