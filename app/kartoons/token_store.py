import base64
import json
import os
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

from app.db import COLLECTIONS, get_db

DOC_ID = "tokens"
DEFAULT_STREMIO_TOKEN = os.getenv("KARTOONS_STREMIO_TOKEN", "")


def extract_stremio_token(raw: str | None) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    if "://" in s or "token=" in s:
        normalized = s.replace("stremio://", "https://", 1)
        try:
            parsed = urlparse(normalized)
            tok = parse_qs(parsed.query).get("token", [""])[0].strip()
            if tok:
                return tok
        except Exception:
            pass
        if "token=" in s:
            idx = s.index("token=")
            tok = parse_qs(s[idx:]).get("token", [""])[0].strip()
            if tok:
                return tok
    return s


def mask_token(token: str) -> str:
    if not token:
        return ""
    if len(token) <= 6:
        return "••••"
    return "••••••••" + token[-6:]


def decode_jwt_exp(token: str) -> datetime | None:
    parts = (token or "").split(".")
    if len(parts) != 3:
        return None
    try:
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        exp = payload.get("exp")
        if exp:
            return datetime.fromtimestamp(int(exp), tz=timezone.utc)
    except Exception:
        return None
    return None


def _iso(dt: datetime | None) -> str | None:
    if not dt:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def get_tokens_doc() -> dict:
    col = get_db()[COLLECTIONS["KARTOONS_AUTH"]]
    doc = col.find_one({"_id": DOC_ID})
    if not doc:
        now = datetime.now(timezone.utc)
        doc = {
            "_id": DOC_ID,
            "access_token": "",
            "refresh_token": "",
            "stremio_token": DEFAULT_STREMIO_TOKEN,
            "access_added_at": None,
            "refresh_added_at": None,
            "stremio_added_at": now,
            "created_at": now,
            "updated_at": now,
        }
        col.insert_one(doc)
    return doc


def update_tokens(*, access_token: str = "", refresh_token: str = "", stremio_token: str = "") -> dict:
    """
    Saves updated Kartoons tokens.
    If a submitted token matches the currently stored value, its first-seen
    (*_added_at) timestamp is preserved unchanged. Only new/different tokens
    advance their *_added_at timestamp.
    """
    col = get_db()[COLLECTIONS["KARTOONS_AUTH"]]
    current = get_tokens_doc()
    now = datetime.now(timezone.utc)

    next_access = access_token.strip() or current.get("access_token", "")
    next_refresh = refresh_token.strip() or current.get("refresh_token", "")
    extracted_stremio = extract_stremio_token(stremio_token)
    next_stremio = extracted_stremio or current.get("stremio_token", "")

    access_added_at = current.get("access_added_at")
    if next_access and next_access != current.get("access_token", ""):
        access_added_at = now

    refresh_added_at = current.get("refresh_added_at")
    if next_refresh and next_refresh != current.get("refresh_token", ""):
        refresh_added_at = now

    stremio_added_at = current.get("stremio_added_at")
    if next_stremio and next_stremio != current.get("stremio_token", ""):
        stremio_added_at = now

    update_fields = {
        "access_token": next_access,
        "refresh_token": next_refresh,
        "stremio_token": next_stremio,
        "access_added_at": access_added_at,
        "refresh_added_at": refresh_added_at,
        "stremio_added_at": stremio_added_at,
        "updated_at": now,
    }
    col.update_one({"_id": DOC_ID}, {"$set": update_fields}, upsert=True)
    return get_token_status()


def get_token_status() -> dict:
    doc = get_tokens_doc()
    access = doc.get("access_token", "")
    refresh = doc.get("refresh_token", "")
    stremio = doc.get("stremio_token", "")

    access_exp = decode_jwt_exp(access)
    refresh_exp = decode_jwt_exp(refresh)
    now = datetime.now(timezone.utc)
    days_left = round((access_exp - now).total_seconds() / 86400, 2) if access_exp else None

    configured = bool(access or refresh)
    needs_action = False
    message = "Tokens are valid."
    if not configured:
        needs_action = True
        message = "No Kartoons bearer tokens saved yet. Paste access_token and refresh_token below."
    elif days_left is not None and days_left <= 0:
        needs_action = True
        message = "Access token has expired. Paste fresh tokens from kartoons.to."
    elif days_left is not None and days_left < 3:
        needs_action = True
        message = "Access token expires in under 3 days."

    # Earliest first-seen timestamp among configured tokens
    added_candidates = [
        dt for dt in (doc.get("access_added_at"), doc.get("refresh_added_at"), doc.get("stremio_added_at")) if dt
    ]
    last_added_at = max(added_candidates) if added_candidates else None

    return {
        "configured": configured,
        "stremio_configured": bool(stremio),
        "access_token_masked": mask_token(access),
        "refresh_token_masked": mask_token(refresh),
        "stremio_token_masked": mask_token(stremio),
        "access_added_at": _iso(doc.get("access_added_at")),
        "refresh_added_at": _iso(doc.get("refresh_added_at")),
        "stremio_added_at": _iso(doc.get("stremio_added_at")),
        "last_token_added_at": _iso(last_added_at),
        "access_expires_at": _iso(access_exp),
        "refresh_expires_at": _iso(refresh_exp),
        "days_left": days_left,
        "updated_at": _iso(doc.get("updated_at")),
        "needs_action": needs_action,
        "message": message,
    }
