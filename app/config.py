import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


def _clean(val: str | None, default: str = "") -> str:
    if not val:
        return default
    return val.strip().strip('"').strip("'")


@dataclass(frozen=True)
class Settings:
    port: int = int(_clean(os.getenv("PORT"), "4000") or "4000")
    mongodb_uri2: str = _clean(os.getenv("MONGODB_URI2"), "")
    mongodb_uri: str = _clean(os.getenv("MONGODB_URI"), "mongodb://localhost:27017")
    mongodb_db_name: str = _clean(os.getenv("MONGODB_DB_NAME"), "api_backend")

    admin_password: str = _clean(os.getenv("ADMIN_PASSWORD"), "admin123")
    admin_session_secret: str = _clean(os.getenv("ADMIN_SESSION_SECRET"), "change-me-in-production")

    tmdb_bearer_token: str = _clean(os.getenv("TMDB_BEARER_TOKEN"), "")
    tmdb_base_url: str = _clean(os.getenv("TMDB_BASE_URL"), "https://api.tmdb.org").rstrip("/")

    letterboxd_cookie: str = _clean(os.getenv("LETTERBOXD_COOKIE"), "")
    letterboxd_user_agent: str = _clean(
        os.getenv("LETTERBOXD_USER_AGENT"),
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    )

    scrape_concurrency: int = max(1, int(_clean(os.getenv("SCRAPE_CONCURRENCY"), "4") or "4"))
    scrape_delay_ms: int = max(0, int(_clean(os.getenv("SCRAPE_DELAY_MS"), "250") or "250"))
    auto_sync_interval_hours: float = float(_clean(os.getenv("AUTO_SYNC_INTERVAL_HOURS"), "24") or "24")
    stale_list_hours: float = float(_clean(os.getenv("STALE_LIST_HOURS"), "24") or "24")

    @property
    def active_mongodb_uri(self) -> str:
        # Cloud MONGODB_URI2 is always primary when configured
        return self.mongodb_uri2 or self.mongodb_uri


settings = Settings()
