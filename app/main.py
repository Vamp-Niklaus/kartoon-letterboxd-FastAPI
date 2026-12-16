import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.db import COLLECTIONS, close_db, connect_db, get_db
from app.kartoons.token_store import get_token_status
from app.letterboxd.list_service import ensure_curated_seeds, start_auto_sync_scheduler
from app.routes.admin_routes import router as admin_router
from app.routes.letterboxd_routes import router as letterboxd_router

PUBLIC_DIR = Path(__file__).resolve().parent.parent / "public"
START_TIME = time.time()


@asynccontextmanager
async def lifespan(_: FastAPI):
    connect_db()
    ensure_curated_seeds(scrape_missing=False)
    start_auto_sync_scheduler()
    yield
    close_db()


app = FastAPI(
    title="Kartoon & Letterboxd API Backend",
    version="1.0.0",
    docs_url=None,
    redoc_url=None,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(letterboxd_router)
app.include_router(admin_router)


def _format_uptime(seconds: float) -> str:
    s = int(seconds)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    if h > 0:
        return f"{h}h {m}m {sec}s"
    if m > 0:
        return f"{m}m {sec}s"
    return f"{sec}s"


@app.api_route("/health", methods=["GET", "HEAD"])
@app.api_route("/healthz", methods=["GET", "HEAD"])
def health(request: Request):
    uptime = time.time() - START_TIME
    db_ok = True
    lists_count = 0
    synced_count = 0
    films_count = 0
    kartoons_status = {}
    try:
        db = get_db()
        lists_count = db[COLLECTIONS["LETTERBOXD_LISTS"]].count_documents({})
        synced_count = db[COLLECTIONS["LETTERBOXD_LISTS"]].count_documents({"syncStatus": "synced", "movieCount": {"$gt": 0}})
        films_count = db[COLLECTIONS["LETTERBOXD_FILMS"]].count_documents({})
        kartoons_status = get_token_status()
    except Exception:
        db_ok = False

    if request.method == "HEAD":
        return HTMLResponse(status_code=200 if db_ok else 503, content="")

    accept = request.headers.get("accept", "")
    if "text/html" in accept and "application/json" not in accept:
        badge_bg = "#064e3b" if db_ok else "#7f1d1d"
        badge_fg = "#34d399" if db_ok else "#fca5a5"
        badge_txt = "LIVE & HEALTHY" if db_ok else "DEGRADED (DB)"
        html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>API Backend Health</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #0a0d12; color: #f1f5f9; display: flex; justify-content: center; align-items: center; min-height: 100vh; margin: 0; padding: 20px; }}
    .card {{ background: #111620; border: 1px solid rgba(255,255,255,0.1); border-radius: 14px; padding: 28px; max-width: 560px; width: 100%; box-shadow: 0 20px 50px rgba(0,0,0,0.6); }}
    .badge {{ display: inline-flex; align-items: center; gap: 8px; background: {badge_bg}; color: {badge_fg}; padding: 6px 14px; border-radius: 999px; font-weight: 700; font-size: 12px; margin-bottom: 14px; }}
    .pulse {{ width: 8px; height: 8px; border-radius: 50%; background: {badge_fg}; box-shadow: 0 0 10px {badge_fg}; }}
    h1 {{ margin: 0 0 6px 0; font-size: 22px; }}
    p.sub {{ margin: 0 0 20px 0; color: #94a3b8; font-size: 13px; }}
    .grid {{ display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px; margin-bottom: 18px; }}
    .stat {{ background: #0a0d12; border: 1px solid rgba(255,255,255,0.07); border-radius: 10px; padding: 12px; }}
    .label {{ font-size: 11px; color: #64748b; text-transform: uppercase; letter-spacing: 0.06em; }}
    .val {{ font-size: 16px; font-weight: 600; margin-top: 4px; font-family: ui-monospace, monospace; }}
    .links {{ display: flex; gap: 10px; flex-wrap: wrap; border-top: 1px solid rgba(255,255,255,0.08); padding-top: 14px; }}
    a {{ color: #40bcf4; text-decoration: none; font-size: 13px; font-weight: 600; }}
    a:hover {{ text-decoration: underline; }}
  </style>
</head>
<body>
  <div class="card">
    <div class="badge"><span class="pulse"></span> {badge_txt}</div>
    <h1>Kartoon & Letterboxd FastAPI</h1>
    <p class="sub">Render Health Check & Runtime Telemetry · {datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")}</p>
    <div class="grid">
      <div class="stat"><div class="label">Uptime</div><div class="val">{_format_uptime(uptime)}</div></div>
      <div class="stat"><div class="label">Cloud MongoDB</div><div class="val">{"Connected" if db_ok else "Error"}</div></div>
      <div class="stat"><div class="label">Letterboxd Lists</div><div class="val">{synced_count} / {lists_count} synced</div></div>
      <div class="stat"><div class="label">Mapped Films</div><div class="val">{films_count}</div></div>
      <div class="stat"><div class="label">Kartoons Bearer</div><div class="val">{"Configured" if kartoons_status.get("configured") else "Not Set"}</div></div>
      <div class="stat"><div class="label">Stremio Token</div><div class="val">{"Ready" if kartoons_status.get("stremio_configured") else "Not Set"}</div></div>
    </div>
    <div class="links">
      <a href="/">Explorer UI (/)</a>
      <a href="/docs">API Studio (/docs)</a>
      <a href="/admin">Admin Portal (/admin)</a>
    </div>
  </div>
</body>
</html>"""
        return HTMLResponse(content=html, status_code=200 if db_ok else 503)

    return JSONResponse(
        status_code=200 if db_ok else 503,
        content={
            "status": "ok" if db_ok else "degraded",
            "service": "kartoon-letterboxd-fastapi",
            "uptime": _format_uptime(uptime),
            "uptime_seconds": int(uptime),
            "mongodb_connected": db_ok,
            "letterboxd": {"lists": lists_count, "synced": synced_count, "films": films_count},
            "kartoons": kartoons_status,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
    )


@app.get("/")
def serve_home():
    return FileResponse(PUBLIC_DIR / "index.html")


@app.get("/docs")
def serve_docs():
    return FileResponse(PUBLIC_DIR / "docs.html")


@app.get("/admin")
def serve_admin():
    return FileResponse(PUBLIC_DIR / "admin.html")


@app.get("/client/letterboxd-client.js")
def serve_client_sdk():
    return FileResponse(PUBLIC_DIR / "letterboxd-client.js")


app.mount("/", StaticFiles(directory=str(PUBLIC_DIR)), name="static")
