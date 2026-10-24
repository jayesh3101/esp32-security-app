import base64
import hashlib
import hmac
import secrets
import time

from fastapi import HTTPException, Request, WebSocket

from . import config

COOKIE_NAME = "session"
_failed: dict[str, list[float]] = {}


def _sign(payload: str) -> str:
    digest = hmac.new(config.SESSION_SECRET.encode(), payload.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def make_token(username: str) -> str:
    payload = f"{username}|{int(time.time()) + config.SESSION_HOURS * 3600}"
    return f"{base64.urlsafe_b64encode(payload.encode()).decode()}.{_sign(payload)}"


def verify_token(token: str | None) -> str | None:
    """Returns the username if the cookie is genuine and unexpired."""
    if not token or "." not in token:
        return None
    try:
        raw, signature = token.split(".", 1)
        payload = base64.urlsafe_b64decode(raw.encode()).decode()
        username, expires = payload.rsplit("|", 1)
    except Exception:
        return None
    if not hmac.compare_digest(signature, _sign(payload)) or int(expires) < time.time():
        return None
    return username


def check_credentials(username: str, password: str) -> bool:
    if not config.DASHBOARD_PASSWORD:
        return False  # fail closed: no password configured = nobody can log in
    user_ok = hmac.compare_digest(username.encode(), config.DASHBOARD_USER.encode())
    pass_ok = hmac.compare_digest(password.encode(), config.DASHBOARD_PASSWORD.encode())
    return user_ok and pass_ok


def is_locked_out(ip: str) -> bool:
    recent = [t for t in _failed.get(ip, []) if time.time() - t < config.LOCKOUT_SECONDS]
    _failed[ip] = recent
    return len(recent) >= config.MAX_FAILED_LOGINS


def record_failure(ip: str) -> None:
    _failed.setdefault(ip, []).append(time.time())


def audit(message: str) -> None:
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')} {message}\n"
    with open(config.AUDIT_LOG, "a", encoding="utf-8") as f:
        f.write(line)


def client_ip(request: Request | WebSocket) -> str:
    # Behind a tunnel/proxy the real address is in these headers.
    forwarded = request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def require_user(request: Request) -> str:
    username = verify_token(request.cookies.get(COOKIE_NAME))
    if not username:
        raise HTTPException(status_code=401, detail="Not logged in")
    return username


def new_secret() -> str:
    return secrets.token_urlsafe(32)
