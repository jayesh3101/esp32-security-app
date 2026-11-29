import base64
import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass

from fastapi import HTTPException, Request, WebSocket

from . import config, db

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


@dataclass
class Principal:
    id: int  # db.ADMIN_OWNER_ID (0) for the built-in admin, else users.id
    username: str
    is_admin: bool


def check_credentials(username: str, password: str) -> Principal | None:
    """The built-in admin (from .env) or a registered user. None = wrong."""
    if config.DASHBOARD_PASSWORD and hmac.compare_digest(username.encode(), config.DASHBOARD_USER.encode()):
        if hmac.compare_digest(password.encode(), config.DASHBOARD_PASSWORD.encode()):
            return Principal(db.ADMIN_OWNER_ID, config.DASHBOARD_USER, True)
        return None
    user = db.check_user_password(username.strip().lower(), password)
    return Principal(user.id, user.username, False) if user else None


def principal_for(username: str | None) -> Principal | None:
    if not username:
        return None
    if config.DASHBOARD_PASSWORD and username == config.DASHBOARD_USER:
        return Principal(db.ADMIN_OWNER_ID, username, True)
    user = db.get_user_by_name(username)
    return Principal(user.id, user.username, False) if user else None  # deleted user = session dead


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


def require_user(request: Request) -> Principal:
    principal = principal_for(verify_token(request.cookies.get(COOKIE_NAME)))
    if not principal:
        raise HTTPException(status_code=401, detail="Not logged in")
    return principal


def require_admin(request: Request) -> Principal:
    principal = require_user(request)
    if not principal.is_admin:
        raise HTTPException(status_code=403, detail="Admin only")
    return principal


_signups: dict[str, list[float]] = {}


def signup_limited(ip: str) -> bool:
    recent = [t for t in _signups.get(ip, []) if time.time() - t < 3600]
    _signups[ip] = recent
    return len(recent) >= config.MAX_SIGNUPS_PER_IP_HOUR


def record_signup(ip: str) -> None:
    _signups.setdefault(ip, []).append(time.time())


def new_secret() -> str:
    return secrets.token_urlsafe(32)
