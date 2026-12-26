from contextlib import asynccontextmanager
import secrets
import sqlite3
import time

import jwt
from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from auth import (
    ACCESS_TOKEN_MINUTES,
    COOKIE_SECURE,
    REFRESH_TOKEN_DAYS,
    create_access_token,
    create_csrf_token,
    create_refresh_token,
    decode_access_token,
    hash_password,
    hash_token,
    verify_password,
)
from captcha import create_captcha, verify_captcha
from database import get_connection, init_db
from mailer import send_verification_email
from schemas import (
    AuthResponse,
    CaptchaResponse,
    DashboardResponse,
    LoginHistoryItem,
    LoginRequest,
    ResendVerificationRequest,
    SignupRequest,
    SignupResponse,
    UserResponse,
    VerifyEmailRequest,
)

VERIFICATION_TTL_SECONDS = 900
ACCESS_COOKIE = "access_token"
REFRESH_COOKIE = "refresh_token"
CSRF_COOKIE = "csrf_token"

bearer_scheme = HTTPBearer(auto_error=False)


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _enforce_rate_limit(
    rate_key: str,
    max_attempts: int,
    window_seconds: int,
    record_immediately: bool = False,
) -> None:
    now = time.time()
    cutoff = now - window_seconds
    with get_connection() as conn:
        conn.execute("DELETE FROM rate_limits WHERE created_at < ?", (cutoff,))
        count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM rate_limits WHERE rate_key = ?",
            (rate_key,),
        ).fetchone()["cnt"]
        if count >= max_attempts:
            conn.commit()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many requests. Please try again in {window_seconds} seconds.",
            )
        if record_immediately:
            conn.execute(
                "INSERT INTO rate_limits (rate_key, created_at) VALUES (?, ?)",
                (rate_key, now),
            )
        conn.commit()


def _record_rate_limit_hit(rate_key: str) -> None:
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO rate_limits (rate_key, created_at) VALUES (?, ?)",
            (rate_key, time.time()),
        )
        conn.commit()


def _clear_rate_limit(rate_key: str) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM rate_limits WHERE rate_key = ?", (rate_key,))
        conn.commit()


def _verify_csrf(request: Request) -> None:
    cookie_token = request.cookies.get(CSRF_COOKIE)
    header_token = request.headers.get("X-CSRF-Token")
    if not cookie_token or not header_token or not secrets.compare_digest(cookie_token, header_token):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or missing CSRF token.",
        )


def _issue_session_cookies(response: Response, user: UserResponse) -> None:
    access_token = create_access_token(user.id, user.email)
    raw_refresh, refresh_hash, refresh_exp = create_refresh_token()
    csrf_token = create_csrf_token()

    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO refresh_tokens (user_id, token_hash, expires_at)
            VALUES (?, ?, ?)
            """,
            (user.id, refresh_hash, refresh_exp),
        )
        conn.commit()

    response.set_cookie(
        key=ACCESS_COOKIE,
        value=access_token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        max_age=ACCESS_TOKEN_MINUTES * 60,
        path="/",
    )
    response.set_cookie(
        key=REFRESH_COOKIE,
        value=raw_refresh,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        max_age=REFRESH_TOKEN_DAYS * 86400,
        path="/api/auth",
    )
    response.set_cookie(
        key=CSRF_COOKIE,
        value=csrf_token,
        httponly=False,
        secure=COOKIE_SECURE,
        samesite="lax",
        max_age=REFRESH_TOKEN_DAYS * 86400,
        path="/",
    )


def _clear_session_cookies(response: Response) -> None:
    response.delete_cookie(key=ACCESS_COOKIE, path="/")
    response.delete_cookie(key=REFRESH_COOKIE, path="/api/auth")
    response.delete_cookie(key=CSRF_COOKIE, path="/")


def _create_verification_code(user_id: int, email: str) -> str | None:
    code = f"{secrets.randbelow(1000000):06d}"
    code_hash = hash_token(code)
    expires_at = time.time() + VERIFICATION_TTL_SECONDS
    with get_connection() as conn:
        conn.execute(
            "UPDATE email_verifications SET used = 1 WHERE user_id = ? AND used = 0",
            (user_id,),
        )
        conn.execute(
            """
            INSERT INTO email_verifications (user_id, code_hash, expires_at)
            VALUES (?, ?, ?)
            """,
            (user_id, code_hash, expires_at),
        )
        conn.commit()
    return send_verification_email(email, code)


def _row_to_user(row: sqlite3.Row) -> UserResponse:
    return UserResponse(
        id=row["id"],
        name=row["name"],
        email=row["email"],
        is_verified=bool(row["is_verified"]),
        login_count=row["login_count"],
        last_login_at=row["last_login_at"],
        created_at=row["created_at"],
    )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Secure Auth API", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://localhost:4200",
        "https://127.0.0.1:4200",
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-CSRF-Token"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    if not request.url.path.startswith("/docs") and not request.url.path.startswith("/openapi.json"):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; "
            "style-src 'self' 'unsafe-inline'; script-src 'self'; frame-ancestors 'none'"
        )
    if COOKIE_SECURE:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if request.url.path.startswith("/api/auth"):
        response.headers["Cache-Control"] = "no-store"
    return response


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> UserResponse:
    token = request.cookies.get(ACCESS_COOKIE)
    if not token and credentials and credentials.scheme.lower() == "bearer":
        token = credentials.credentials

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )

    try:
        payload = decode_access_token(token)
        user_id = int(payload["sub"])
    except (jwt.InvalidTokenError, KeyError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token.",
        ) from exc

    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT id, name, email, is_verified, login_count, last_login_at, created_at
            FROM users WHERE id = ?
            """,
            (user_id,),
        ).fetchone()

    if row is None or not row["is_verified"]:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or unverified.",
        )

    return _row_to_user(row)


@app.get("/")
def root():
    return {
        "message": "Secure FastAPI Auth API is running.",
        "docs": "/docs",
        "health": "/api/health",
    }


@app.get("/api/health")
def health_check():
    return {"status": "ok"}


@app.get("/api/auth/captcha", response_model=CaptchaResponse)
def get_captcha(request: Request):
    _enforce_rate_limit(
        f"captcha:{_client_ip(request)}",
        max_attempts=30,
        window_seconds=60,
        record_immediately=True,
    )
    captcha_id, image_data_url = create_captcha()
    return CaptchaResponse(captcha_id=captcha_id, image_data_url=image_data_url)


@app.post("/api/auth/signup", response_model=SignupResponse, status_code=status.HTTP_202_ACCEPTED)
def signup(payload: SignupRequest, request: Request):
    _enforce_rate_limit(
        f"signup:{_client_ip(request)}",
        max_attempts=10,
        window_seconds=60,
        record_immediately=True,
    )

    if not verify_captcha(payload.captcha_id, payload.captcha_answer):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired CAPTCHA. Please try again.",
        )

    name = payload.name.strip()
    email = payload.email.strip().lower()
    if len(name) < 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Name must be at least 2 characters.",
        )

    password_hash = hash_password(payload.password)
    dev_code: str | None = None

    with get_connection() as conn:
        existing = conn.execute(
            "SELECT id, is_verified FROM users WHERE email = ?",
            (email,),
        ).fetchone()

        if existing is None:
            cursor = conn.execute(
                """
                INSERT INTO users (name, email, password_hash, is_verified, login_count)
                VALUES (?, ?, ?, 0, 0)
                """,
                (name, email, password_hash),
            )
            user_id = cursor.lastrowid
            conn.commit()
            dev_code = _create_verification_code(user_id, email)
        elif not existing["is_verified"]:
            # Allow re-sending verification for an unverified account without leaking state
            dev_code = _create_verification_code(existing["id"], email)

    return SignupResponse(
        message="If this email is eligible, a 6-digit verification code has been sent.",
        verification_required=True,
        dev_verification_code=dev_code,
    )


@app.post("/api/auth/verify-email", response_model=AuthResponse)
def verify_email(payload: VerifyEmailRequest, request: Request, response: Response):
    email = payload.email.strip().lower()
    rate_key = f"verify:{_client_ip(request)}:{email}"
    _enforce_rate_limit(rate_key, max_attempts=5, window_seconds=60)

    code_hash = hash_token(payload.code.strip())
    now = time.time()

    with get_connection() as conn:
        user_row = conn.execute(
            "SELECT id FROM users WHERE email = ?",
            (email,),
        ).fetchone()

        if user_row is None:
            _record_rate_limit_hit(rate_key)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or expired verification code.",
            )

        ver_row = conn.execute(
            """
            SELECT id, code_hash, expires_at
            FROM email_verifications
            WHERE user_id = ? AND used = 0
            ORDER BY id DESC
            LIMIT 1
            """,
            (user_row["id"],),
        ).fetchone()

        if (
            ver_row is None
            or now > ver_row["expires_at"]
            or not secrets.compare_digest(code_hash, ver_row["code_hash"])
        ):
            _record_rate_limit_hit(rate_key)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or expired verification code.",
            )

        _clear_rate_limit(rate_key)
        conn.execute("UPDATE email_verifications SET used = 1 WHERE id = ?", (ver_row["id"],))
        conn.execute(
            """
            UPDATE users
            SET is_verified = 1, login_count = login_count + 1, last_login_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (user_row["id"],),
        )
        conn.execute(
            "INSERT INTO login_history (user_id, ip_address) VALUES (?, ?)",
            (user_row["id"], _client_ip(request)),
        )
        conn.commit()
        updated = conn.execute(
            """
            SELECT id, name, email, is_verified, login_count, last_login_at, created_at
            FROM users WHERE id = ?
            """,
            (user_row["id"],),
        ).fetchone()

    user = _row_to_user(updated)
    _issue_session_cookies(response, user)
    return AuthResponse(user=user)


@app.post("/api/auth/resend-verification", response_model=SignupResponse)
def resend_verification(payload: ResendVerificationRequest, request: Request):
    _enforce_rate_limit(
        f"resend:{_client_ip(request)}",
        max_attempts=5,
        window_seconds=60,
        record_immediately=True,
    )
    if not verify_captcha(payload.captcha_id, payload.captcha_answer):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired CAPTCHA. Please try again.",
        )

    email = payload.email.strip().lower()
    dev_code: str | None = None
    with get_connection() as conn:
        row = conn.execute(
            "SELECT id, is_verified FROM users WHERE email = ?",
            (email,),
        ).fetchone()
        if row is not None and not row["is_verified"]:
            dev_code = _create_verification_code(row["id"], email)

    return SignupResponse(
        message="If this email is eligible, a 6-digit verification code has been sent.",
        verification_required=True,
        dev_verification_code=dev_code,
    )


@app.post("/api/auth/login", response_model=AuthResponse)
def login(payload: LoginRequest, request: Request, response: Response):
    if not verify_captcha(payload.captcha_id, payload.captcha_answer):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired CAPTCHA. Please try again.",
        )

    email = payload.email.strip().lower()
    rate_key = f"login:{_client_ip(request)}:{email}"
    _enforce_rate_limit(rate_key, max_attempts=5, window_seconds=60)

    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT id, name, email, password_hash, is_verified, login_count, last_login_at, created_at
            FROM users WHERE email = ?
            """,
            (email,),
        ).fetchone()

        if row is None or not verify_password(payload.password, row["password_hash"]):
            _record_rate_limit_hit(rate_key)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password.",
            )

        if not row["is_verified"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Please verify your email before signing in.",
            )

        _clear_rate_limit(rate_key)
        conn.execute(
            """
            UPDATE users
            SET login_count = login_count + 1, last_login_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (row["id"],),
        )
        conn.execute(
            "INSERT INTO login_history (user_id, ip_address) VALUES (?, ?)",
            (row["id"], _client_ip(request)),
        )
        conn.commit()
        updated = conn.execute(
            """
            SELECT id, name, email, is_verified, login_count, last_login_at, created_at
            FROM users WHERE id = ?
            """,
            (row["id"],),
        ).fetchone()

    user = _row_to_user(updated)
    _issue_session_cookies(response, user)
    return AuthResponse(user=user)


@app.post("/api/auth/refresh", response_model=AuthResponse)
def refresh_session(request: Request, response: Response):
    _verify_csrf(request)
    raw_refresh = request.cookies.get(REFRESH_COOKIE)
    if not raw_refresh:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token missing.",
        )

    token_hash = hash_token(raw_refresh)
    now = time.time()

    with get_connection() as conn:
        rt_row = conn.execute(
            """
            SELECT id, user_id, expires_at, revoked
            FROM refresh_tokens
            WHERE token_hash = ?
            """,
            (token_hash,),
        ).fetchone()

        if rt_row is None or rt_row["revoked"] or now > rt_row["expires_at"]:
            _clear_session_cookies(response)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired refresh token.",
            )

        conn.execute(
            "UPDATE refresh_tokens SET revoked = 1 WHERE id = ?",
            (rt_row["id"],),
        )
        conn.commit()

        user_row = conn.execute(
            """
            SELECT id, name, email, is_verified, login_count, last_login_at, created_at
            FROM users WHERE id = ?
            """,
            (rt_row["user_id"],),
        ).fetchone()

    if user_row is None or not user_row["is_verified"]:
        _clear_session_cookies(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found.",
        )

    user = _row_to_user(user_row)
    _issue_session_cookies(response, user)
    return AuthResponse(user=user)


@app.post("/api/auth/logout")
def logout(request: Request, response: Response):
    _verify_csrf(request)
    raw_refresh = request.cookies.get(REFRESH_COOKIE)
    if raw_refresh:
        with get_connection() as conn:
            conn.execute(
                "UPDATE refresh_tokens SET revoked = 1 WHERE token_hash = ?",
                (hash_token(raw_refresh),),
            )
            conn.commit()
    _clear_session_cookies(response)
    return {"message": "Logged out."}


@app.get("/api/auth/me", response_model=UserResponse)
def get_me(current_user: UserResponse = Depends(get_current_user)):
    return current_user


@app.get("/api/auth/dashboard", response_model=DashboardResponse)
def get_dashboard(current_user: UserResponse = Depends(get_current_user)):
    with get_connection() as conn:
        total_users = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"]
        history_rows = conn.execute(
            """
            SELECT ip_address, logged_in_at
            FROM login_history
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT 5
            """,
            (current_user.id,),
        ).fetchall()

    recent_logins = [LoginHistoryItem(**dict(r)) for r in history_rows]
    return DashboardResponse(
        user=current_user,
        total_users=total_users,
        recent_logins=recent_logins,
    )
