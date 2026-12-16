import hmac
from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Response
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from pydantic import BaseModel

from app.config import settings
from app.kartoons.token_store import get_token_status, update_tokens

router = APIRouter(prefix="/api/admin", tags=["admin"])
COOKIE_NAME = "admin_session"
SESSION_MAX_AGE = 7 * 24 * 3600


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.admin_session_secret, salt="admin-auth")


def _verify_session(
    authorization: str | None = Header(default=None),
    admin_session: str | None = Cookie(default=None),
) -> bool:
    token = ""
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    elif admin_session:
        token = admin_session.strip()
    if not token:
        raise HTTPException(status_code=401, detail="Admin login required")
    try:
        data = _serializer().loads(token, max_age=SESSION_MAX_AGE)
        if not data or not data.get("admin"):
            raise HTTPException(status_code=401, detail="Invalid admin session")
        return True
    except (BadSignature, SignatureExpired):
        raise HTTPException(status_code=401, detail="Session expired or invalid")


class LoginRequest(BaseModel):
    password: str


class TokensUpdateRequest(BaseModel):
    access_token: str = ""
    refresh_token: str = ""
    stremio_token: str = ""


@router.post("/login")
def admin_login(body: LoginRequest, response: Response):
    if not settings.admin_password:
        raise HTTPException(status_code=500, detail="ADMIN_PASSWORD is not configured")
    if not hmac.compare_digest(body.password.encode("utf-8"), settings.admin_password.encode("utf-8")):
        raise HTTPException(status_code=401, detail="Invalid password")

    token = _serializer().dumps({"admin": True})
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
    )
    return {"ok": True, "token": token}


@router.post("/logout")
def admin_logout(response: Response):
    response.delete_cookie(COOKIE_NAME)
    return {"ok": True}


@router.get("/session")
def admin_session_check(_: bool = Depends(_verify_session)):
    return {"authenticated": True}


@router.get("/kartoons-tokens")
def get_kartoons_tokens(_: bool = Depends(_verify_session)):
    return get_token_status()


@router.put("/kartoons-tokens")
def put_kartoons_tokens(body: TokensUpdateRequest, _: bool = Depends(_verify_session)):
    return update_tokens(
        access_token=body.access_token,
        refresh_token=body.refresh_token,
        stremio_token=body.stremio_token,
    )
