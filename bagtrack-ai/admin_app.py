from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
import jwt
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from config import get_settings
from database import SessionLocal, get_db
from models import User, WorkspaceFile
from seed import seed_database
from services.auth_service import (
    ADMIN_COOKIE_NAME,
    create_access_token,
    decode_token,
    enforce_rate_limit,
    hash_password,
    record_rate_hit,
    clear_rate_hits,
    verify_password,
)
from services.migration_service import run_migrations

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
settings = get_settings()


class AdminLoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1)


def _ensure_admin_user() -> None:
    db = SessionLocal()
    try:
        if not db.query(User).filter(User.email == "admin@bagbeacon.app").first():
            db.add(
                User(
                    email="admin@bagbeacon.app",
                    password_hash=hash_password("Admin1234!"),
                    role="admin",
                    full_name="Database Administrator",
                )
            )
            db.commit()
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    run_migrations()
    seed_database(reset=False)
    _ensure_admin_user()
    yield


admin_app = FastAPI(title="Bag Beacon — Database Admin Dashboard", version="1.0.0", lifespan=lifespan)
admin_app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


def get_admin_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    token = request.cookies.get(ADMIN_COOKIE_NAME)
    if not token:
        return None
    try:
        claims = decode_token(token)
        if claims.get("role") != "admin":
            return None
        return db.query(User).filter(User.id == int(claims["sub"]), User.role == "admin").first()
    except (jwt.InvalidTokenError, KeyError, ValueError):
        return None


def require_admin(admin: User | None = Depends(get_admin_user)) -> User:
    if admin is None:
        raise HTTPException(status_code=401, detail="Admin authentication required.")
    return admin


@admin_app.get("/health")
def admin_health():
    return {"status": "ok", "service": "Bag Beacon Admin Dashboard"}


@admin_app.post("/api/admin/login")
def admin_login(payload: AdminLoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else "unknown"
    email = payload.email.strip().lower()
    rate_key = f"admin_login:{ip}:{email}"
    enforce_rate_limit(db, rate_key, max_attempts=5, window_seconds=60)

    admin = db.query(User).filter(User.email == email, User.role == "admin").first()
    if not admin or not verify_password(payload.password, admin.password_hash):
        record_rate_hit(db, rate_key)
        raise HTTPException(status_code=401, detail="Invalid admin credentials.")

    clear_rate_hits(db, rate_key)
    token = create_access_token(admin)
    response.set_cookie(
        key=ADMIN_COOKIE_NAME,
        value=token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="lax",
        max_age=settings.ACCESS_TOKEN_MINUTES * 60,
        path="/",
    )
    return {"authenticated": True, "admin": {"email": admin.email, "full_name": admin.full_name}}


@admin_app.post("/api/admin/logout")
def admin_logout(response: Response):
    response.delete_cookie(key=ADMIN_COOKIE_NAME, path="/")
    return {"authenticated": False}


@admin_app.get("/api/admin/records")
def list_safe_records(
    q: str = Query(default="", max_length=100),
    status_filter: str = Query(default=""),
    airline_filter: str = Query(default=""),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Return ONLY non-sensitive operational summary fields. Passport, phone, email are hidden."""
    query = db.query(WorkspaceFile)
    if q.strip():
        term = f"%{q.strip()}%"
        query = query.filter(
            or_(
                WorkspaceFile.file_reference.ilike(term),
                WorkspaceFile.first_name.ilike(term),
                WorkspaceFile.last_name.ilike(term),
                WorkspaceFile.pnr.ilike(term),
                WorkspaceFile.flight_number.ilike(term),
                WorkspaceFile.bag_tag.ilike(term),
                WorkspaceFile.airline.ilike(term),
            )
        )
    if status_filter.strip():
        query = query.filter(WorkspaceFile.file_status == status_filter.strip())
    if airline_filter.strip():
        query = query.filter(WorkspaceFile.airline == airline_filter.strip())

    rows = query.order_by(WorkspaceFile.updated_at.desc()).all()
    return [
        {
            "file_reference": r.file_reference,
            "customer_name": " ".join(p for p in [r.first_name, r.middle_name, r.last_name] if p).strip(),
            "airline": r.airline,
            "flight_number": r.flight_number,
            "pnr": r.pnr,
            "bag_tag": r.bag_tag,
            "delivery_type": r.delivery_mode,
            "status": r.file_status,
            "updated_at": r.updated_at.isoformat(),
        }
        for r in rows
    ]


@admin_app.get("/", response_class=HTMLResponse)
def admin_home(request: Request, admin: User | None = Depends(get_admin_user)):
    return templates.TemplateResponse(
        request,
        "admin_dashboard.html",
        {"request": request, "admin": admin},
    )
