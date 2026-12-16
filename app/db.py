from pymongo import ASCENDING, DESCENDING, MongoClient, TEXT
from pymongo.database import Database

from app.config import settings

COLLECTIONS = {
    "LETTERBOXD_LISTS": "letterboxd_lists",
    "LISTS_ONLY": "lists-only",
    "LETTERBOXD_FILMS": "letterboxd_films",
    "LETTERBOXD_JOBS": "letterboxd_jobs",
    "KARTOONS_AUTH": "kartoons_auth",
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
    lists = database[COLLECTIONS["LETTERBOXD_LISTS"]]
    lists.create_index([("slug", ASCENDING)], unique=True)
    lists.create_index([("url", ASCENDING)], unique=True, sparse=True)
    lists.create_index([("category", ASCENDING), ("popularityRank", ASCENDING)])
    lists.create_index([("updatedAt", DESCENDING)])
    lists.create_index(
        [("name", TEXT), ("description", TEXT), ("owner", TEXT), ("movies.title", TEXT)],
        name="letterboxd_lists_text",
    )

    films = database[COLLECTIONS["LETTERBOXD_FILMS"]]
    films.create_index([("slug", ASCENDING)], unique=True)
    films.create_index([("tmdbId", ASCENDING)], sparse=True)
    films.create_index([("imdbId", ASCENDING)], sparse=True)

    jobs = database[COLLECTIONS["LETTERBOXD_JOBS"]]
    jobs.create_index([("jobId", ASCENDING)], unique=True)

    lists_only = database[COLLECTIONS["LISTS_ONLY"]]
    lists_only.create_index([("slug", ASCENDING)], unique=True)
    lists_only.create_index([("url", ASCENDING)], unique=True, sparse=True)
    lists_only.create_index([("directoryUser", ASCENDING), ("populated", ASCENDING)])
