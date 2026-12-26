from datetime import datetime, timedelta, timezone
import hashlib
import secrets
import time
from typing import Optional

import bcrypt
import httpx
import jwt
from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from config import get_settings
from database import get_db
from models import RateLimitHit, RefreshToken, User

bearer_scheme = HTTPBearer(auto_error=False)
ACCESS_COOKIE_NAME = "access_token"
REFRESH_COOKIE_NAME = "refresh_token"
CSRF_COOKIE_NAME = "bagbeacon_csrf"
ADMIN_COOKIE_NAME = "bagbeacon_admin"

TURNSTILE_TEST_SECRET = "1x0000000000000000000000000000000AA"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def create_access_token(user: User) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "email": user.email,
        "role": user.role,
        "name": user.full_name,
        "jti": secrets.token_hex(12),
        "iat": now,
        "exp": now + timedelta(minutes=settings.ACCESS_TOKEN_MINUTES),
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def create_refresh_token_record(db: Session, user_id: int) -> str:
    settings = get_settings()
    raw = secrets.token_urlsafe(48)
    exp = int(time.time()) + settings.REFRESH_TOKEN_DAYS * 86400
    db.add(RefreshToken(user_id=user_id, token_hash=hash_token(raw), expires_at=exp, revoked=False))
    db.flush()
    return raw


def create_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def set_auth_cookies(
    response: Response,
    access_token: str,
    refresh_token: str,
    csrf_token: str,
    request: Optional[Request] = None,
) -> None:
    settings = get_settings()
    sec = bool(settings.COOKIE_SECURE or (request is not None and request.url.scheme == "https"))
    response.set_cookie(
        key=ACCESS_COOKIE_NAME,
        value=access_token,
        httponly=True,
        secure=sec,
        samesite="lax",
        max_age=settings.ACCESS_TOKEN_MINUTES * 60,
        path="/",
    )
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=sec,
        samesite="lax",
        max_age=settings.REFRESH_TOKEN_DAYS * 86400,
        path="/",
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=False,
        secure=sec,
        samesite="lax",
        max_age=settings.REFRESH_TOKEN_DAYS * 86400,
        path="/",
    )


def clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(key=ACCESS_COOKIE_NAME, path="/")
    response.delete_cookie(key=REFRESH_COOKIE_NAME, path="/")
    response.delete_cookie(key=CSRF_COOKIE_NAME, path="/")


def verify_csrf(request: Request) -> None:
    cookie_val = request.cookies.get(CSRF_COOKIE_NAME)
    header_val = request.headers.get("X-CSRF-Token")
    if not cookie_val or not header_val or not secrets.compare_digest(cookie_val, header_val):
        raise HTTPException(status_code=403, detail="Invalid or missing CSRF token.")


def verify_turnstile_token(token: str, remote_ip: str | None = None) -> bool:
    settings = get_settings()
    tok = (token or "").strip()
    if not tok or tok == "FAIL":
        return False
    # Official Cloudflare test secret key: accept non-empty test tokens locally
    if settings.TURNSTILE_SECRET_KEY == TURNSTILE_TEST_SECRET:
        return True
    try:
        with httpx.Client(timeout=5.0) as client:
            resp = client.post(
                "https://challenges.cloudflare.com/turnstile/v0/siteverify",
                data={
                    "secret": settings.TURNSTILE_SECRET_KEY,
                    "response": tok,
                    "remoteip": remote_ip or "",
                },
            )
            resp.raise_for_status()
            return bool(resp.json().get("success"))
    except Exception:
        return False


def enforce_rate_limit(
    db: Session,
    rate_key: str,
    max_attempts: int = 5,
    window_seconds: int = 60,
    record_hit: bool = False,
) -> None:
    now = int(time.time())
    cutoff = now - window_seconds
    db.query(RateLimitHit).filter(RateLimitHit.created_at < cutoff).delete()
    count = db.query(RateLimitHit).filter(RateLimitHit.rate_key == rate_key).count()
    if count >= max_attempts:
        db.commit()
        raise HTTPException(
            status_code=429,
            detail=f"Too many attempts. Please wait {window_seconds} seconds.",
        )
    if record_hit:
        db.add(RateLimitHit(rate_key=rate_key, created_at=now))
    db.commit()


def record_rate_hit(db: Session, rate_key: str) -> None:
    db.add(RateLimitHit(rate_key=rate_key, created_at=int(time.time())))
    db.commit()


def clear_rate_hits(db: Session, rate_key: str) -> None:
    db.query(RateLimitHit).filter(RateLimitHit.rate_key == rate_key).delete()
    db.commit()


def decode_token(token: str) -> dict:
    settings = get_settings()
    return jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])


def get_optional_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> Optional[User]:
    token = credentials.credentials if (credentials and credentials.scheme.lower() == "bearer") else None
    if not token:
        token = request.cookies.get(ACCESS_COOKIE_NAME)
    if not token:
        return None
    try:
        payload = decode_token(token)
        user_id = int(payload["sub"])
    except (jwt.InvalidTokenError, KeyError, ValueError):
        return None
    return db.query(User).filter(User.id == user_id).first()


def get_current_user(
    user: Optional[User] = Depends(get_optional_user),
) -> User:
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    return user


def require_staff(user: User = Depends(get_current_user)) -> User:
    if user.role != "staff":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Airline staff access required.",
        )
    return user
