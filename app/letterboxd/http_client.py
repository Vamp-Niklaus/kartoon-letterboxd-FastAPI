import httpx

from app.config import settings


class CloudflareBlockedError(Exception):
    def __init__(self, url: str, status: int = 403) -> None:
        super().__init__(f"Cloudflare challenge blocked automated access to {url} (HTTP {status})")
        self.url = url
        self.status = status
        self.is_cloudflare_blocked = True


_shared_client = httpx.Client(
    follow_redirects=True,
    timeout=15.0,
    limits=httpx.Limits(max_connections=40, max_keepalive_connections=20),
)


def fetch_letterboxd_html(
    url: str,
    *,
    cookie_override: str = "",
    user_agent_override: str = "",
    timeout_sec: float = 15.0,
) -> tuple[str, str, int]:
    headers = {
        "User-Agent": user_agent_override or settings.letterboxd_user_agent,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    cookie = (cookie_override or settings.letterboxd_cookie or "").strip()
    if cookie:
        headers["Cookie"] = cookie

    res = _shared_client.get(url, headers=headers, timeout=timeout_sec)
    cf_mitigated = res.headers.get("cf-mitigated")
    if res.status_code == 403 and cf_mitigated == "challenge":
        raise CloudflareBlockedError(url, res.status_code)
    text = res.text
    if res.status_code == 403 and ("Just a moment..." in text or "cf-turnstile" in text):
        raise CloudflareBlockedError(url, res.status_code)
    res.raise_for_status()
    return text, str(res.url), res.status_code
