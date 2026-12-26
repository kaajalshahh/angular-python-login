import time
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from database import get_db
from models import RefreshToken, User
from schemas.all import LoginRequest
from services.auth_service import (
    REFRESH_COOKIE_NAME,
    clear_auth_cookies,
    clear_rate_hits,
    create_access_token,
    create_csrf_token,
    create_refresh_token_record,
    enforce_rate_limit,
    get_current_user,
    hash_token,
    record_rate_hit,
    set_auth_cookies,
    verify_csrf,
    verify_password,
    verify_turnstile_token,
)

router = APIRouter(prefix="/api/auth", tags=["Auth"])


@router.post("/login")
def login(payload: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    client_ip = request.client.host if request.client else "unknown"
    email = payload.email.strip().lower()
    rate_key = f"login:{client_ip}:{email}"
    enforce_rate_limit(db, rate_key, max_attempts=5, window_seconds=60)

    if not verify_turnstile_token(payload.turnstile_token, client_ip):
        raise HTTPException(status_code=400, detail="CAPTCHA verification failed. Please try again.")

    user = db.query(User).filter(User.email == email, User.role == "staff").first()
    if not user or not verify_password(payload.password, user.password_hash):
        record_rate_hit(db, rate_key)
        raise HTTPException(status_code=401, detail="Invalid staff email or password.")

    clear_rate_hits(db, rate_key)
    access_token = create_access_token(user)
    refresh_token = create_refresh_token_record(db, user.id)
    csrf_token = create_csrf_token()
    db.commit()

    set_auth_cookies(response, access_token, refresh_token, csrf_token, request=request)
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "email": user.email,
            "role": user.role,
            "full_name": user.full_name,
        },
    }


@router.post("/refresh")
def refresh_tokens(request: Request, response: Response, db: Session = Depends(get_db)):
    verify_csrf(request)
    raw_refresh = request.cookies.get(REFRESH_COOKIE_NAME)
    if not raw_refresh:
        raise HTTPException(status_code=401, detail="Refresh token missing.")

    t_hash = hash_token(raw_refresh)
    rt = db.query(RefreshToken).filter(RefreshToken.token_hash == t_hash).first()
    if not rt or rt.revoked or int(time.time()) > rt.expires_at:
        clear_auth_cookies(response)
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token.")

    # Rotate: revoke old refresh token and issue a fresh pair
    rt.revoked = True
    user = db.query(User).filter(User.id == rt.user_id).first()
    if not user:
        clear_auth_cookies(response)
        raise HTTPException(status_code=401, detail="User not found.")

    new_access = create_access_token(user)
    new_refresh = create_refresh_token_record(db, user.id)
    new_csrf = create_csrf_token()
    db.commit()

    set_auth_cookies(response, new_access, new_refresh, new_csrf, request=request)
    return {"refreshed": True, "access_token": new_access}


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    raw_refresh = request.cookies.get(REFRESH_COOKIE_NAME)
    if raw_refresh:
        t_hash = hash_token(raw_refresh)
        rt = db.query(RefreshToken).filter(RefreshToken.token_hash == t_hash).first()
        if rt:
            rt.revoked = True
            db.commit()
    clear_auth_cookies(response)
    return {"message": "Signed out."}


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return {
        "id": user.id,
        "email": user.email,
        "role": user.role,
        "full_name": user.full_name,
    }
