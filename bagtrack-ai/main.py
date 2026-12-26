import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Set

from fastapi import Depends, FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from config import get_settings
from database import SessionLocal
from models import User
from routers import agent, auth, bags, cases, desk, desk_agent, files, passengers, staff, workspace
from seed import seed_database
from services.auth_service import get_optional_user
from services.i18n_service import LANGUAGE_CODES, SUPPORTED_LANGUAGES, get_translations, is_rtl
from services.logging_service import configure_safe_logging
from services.migration_service import backup_sqlite_db, run_migrations
from services.tracking_service import advance_bag_simulator_step

logger = configure_safe_logging()

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


class TrackingConnectionManager:
    def __init__(self) -> None:
        self.active: Set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.active.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self.active.discard(ws)

    async def broadcast(self, payload: dict) -> None:
        dead: list[WebSocket] = []
        for ws in list(self.active):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


ws_manager = TrackingConnectionManager()


async def _simulator_loop() -> None:
    while True:
        await asyncio.sleep(12)
        if not ws_manager.active:
            continue
        db = SessionLocal()
        try:
            updates = advance_bag_simulator_step(db)
            if updates:
                await ws_manager.broadcast({"type": "scan_updates", "updates": updates})
        finally:
            db.close()


def _validate_startup_settings() -> None:
    cfg = get_settings()
    if not cfg.DATABASE_URL:
        raise RuntimeError("Missing DATABASE_URL in .env or environment.")
    if not cfg.JWT_SECRET or len(cfg.JWT_SECRET) < 12:
        logger.warning("JWT_SECRET is weak or default; set a strong secret in .env for production.")
    if cfg.MONTREAL_LIABILITY_SDR <= 0 or cfg.MAX_UPLOAD_MB <= 0:
        raise RuntimeError("MONTREAL_LIABILITY_SDR and MAX_UPLOAD_MB must be positive.")
    if not cfg.GEMINI_API_KEY:
        logger.info("GEMINI_API_KEY not set — running with deterministic rule-based Flight Agent fallback.")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _validate_startup_settings()
    backup_sqlite_db(settings.DATABASE_URL)
    run_migrations()
    seed_database(reset=False)
    task = asyncio.create_task(_simulator_loop())
    yield
    task.cancel()


settings = get_settings()
app = FastAPI(title=settings.APP_NAME, version="1.0.0", lifespan=lifespan)

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

app.include_router(auth.router)
app.include_router(passengers.router)
app.include_router(bags.router)
app.include_router(cases.router)
app.include_router(staff.router)
app.include_router(agent.router)
app.include_router(desk.router)
app.include_router(desk_agent.router)
app.include_router(workspace.router)
app.include_router(files.router)


@app.get("/health")
@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "app": settings.APP_NAME,
        "montreal_limit_sdr": settings.MONTREAL_LIABILITY_SDR,
        "montreal_limit_usd": settings.max_liability_usd,
    }


@app.websocket("/ws/tracking")
async def websocket_tracking(ws: WebSocket):
    await ws_manager.connect(ws)
    try:
        while True:
            msg = await ws.receive_text()
            if msg == "step":
                db = SessionLocal()
                try:
                    updates = advance_bag_simulator_step(db)
                    await ws_manager.broadcast({"type": "scan_updates", "updates": updates})
                finally:
                    db.close()
    except WebSocketDisconnect:
        ws_manager.disconnect(ws)


def _page_ctx(request: Request, user: User | None, page_title: str) -> dict:
    q_lang = request.query_params.get("lang")
    c_lang = request.cookies.get("bagtrack_lang")
    lang = q_lang if q_lang in LANGUAGE_CODES else (c_lang if c_lang in LANGUAGE_CODES else "en")
    translations = get_translations(lang)
    return {
        "request": request,
        "user": user,
        "page_title": page_title,
        "settings": settings,
        "lang": lang,
        "dir": "rtl" if is_rtl(lang) else "ltr",
        "T": translations,
        "languages": SUPPORTED_LANGUAGES,
    }


WORKSPACE_PAGES = [
    (1, "file-information", "File information"),
    (2, "remarks", "Remarks"),
    (3, "customer-information", "Customer information"),
    (4, "flight-information", "Flight information"),
    (5, "baggage-information", "Baggage information"),
    (6, "delivery-information", "Delivery information"),
    (7, "cost-and-compensation", "Cost and compensation"),
    (8, "history", "History"),
    (9, "review-and-submit", "Review and submit"),
]


@app.get("/", response_class=HTMLResponse)
def home_page(request: Request):
    return templates.TemplateResponse(request, "login_only.html", _page_ctx(request, None, "Staff Sign In"))


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse(request, "login_only.html", _page_ctx(request, None, "Staff Sign In"))


@app.get("/station", response_class=HTMLResponse)
def station_page(request: Request, user: User | None = Depends(get_optional_user)):
    if not user or user.role != "staff":
        return RedirectResponse(url="/login", status_code=302)
    return templates.TemplateResponse(request, "station.html", _page_ctx(request, user, "Select Station & Role"))


@app.get("/files", response_class=HTMLResponse)
def files_page(request: Request, user: User | None = Depends(get_optional_user)):
    if not user or user.role != "staff":
        return RedirectResponse(url="/login", status_code=302)
    return templates.TemplateResponse(request, "files.html", _page_ctx(request, user, "Case Files"))


@app.get("/case/new/{file_type}", response_class=HTMLResponse)
@app.get("/case/new/{file_type}/{step_key}", response_class=HTMLResponse)
def new_case_workspace_page(
    file_type: str,
    step_key: str = "file",
    request: Request = None,
    user: User | None = Depends(get_optional_user),
):
    if not user or user.role != "staff":
        return RedirectResponse(url="/login", status_code=302)
    if file_type not in ("delivery", "damaged", "missing"):
        file_type = "missing"
    ctx = _page_ctx(request, user, "New Case Workspace")
    ctx["file_id"] = 0
    ctx["new_file_type"] = file_type
    ctx["step_key"] = step_key
    return templates.TemplateResponse(request, "case_workspace.html", ctx)


@app.get("/case/{file_id}", response_class=HTMLResponse)
@app.get("/case/{file_id}/{step_key}", response_class=HTMLResponse)
def case_workspace_page(
    file_id: int,
    step_key: str = "file",
    request: Request = None,
    user: User | None = Depends(get_optional_user),
):
    if not user or user.role != "staff":
        return RedirectResponse(url="/login", status_code=302)
    ctx = _page_ctx(request, user, "Case Workspace")
    ctx["file_id"] = file_id
    ctx["new_file_type"] = ""
    ctx["step_key"] = step_key
    return templates.TemplateResponse(request, "case_workspace.html", ctx)


def _render_workspace_step(request: Request, user: User | None, step_num: int):
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    ctx = _page_ctx(request, user, "")
    T = ctx["T"]
    ctx["page_title"] = T[f"step_{step_num}"]
    ctx["step_num"] = step_num
    ctx["workspace_pages"] = [(num, slug, T[f"step_{num}"], T[f"stop_{num}"]) for num, slug, _lbl in WORKSPACE_PAGES]
    return templates.TemplateResponse(request, "workspace.html", ctx)


@app.get("/file-information", response_class=HTMLResponse)
def page_1(request: Request, user: User | None = Depends(get_optional_user)):
    return _render_workspace_step(request, user, 1)


@app.get("/remarks", response_class=HTMLResponse)
def page_2(request: Request, user: User | None = Depends(get_optional_user)):
    return _render_workspace_step(request, user, 2)


@app.get("/customer-information", response_class=HTMLResponse)
def page_3(request: Request, user: User | None = Depends(get_optional_user)):
    return _render_workspace_step(request, user, 3)


@app.get("/flight-information", response_class=HTMLResponse)
def page_4(request: Request, user: User | None = Depends(get_optional_user)):
    return _render_workspace_step(request, user, 4)


@app.get("/baggage-information", response_class=HTMLResponse)
def page_5(request: Request, user: User | None = Depends(get_optional_user)):
    return _render_workspace_step(request, user, 5)


@app.get("/delivery-information", response_class=HTMLResponse)
def page_6(request: Request, user: User | None = Depends(get_optional_user)):
    return _render_workspace_step(request, user, 6)


@app.get("/cost-and-compensation", response_class=HTMLResponse)
def page_7(request: Request, user: User | None = Depends(get_optional_user)):
    return _render_workspace_step(request, user, 7)


@app.get("/history", response_class=HTMLResponse)
def page_8(request: Request, user: User | None = Depends(get_optional_user)):
    return _render_workspace_step(request, user, 8)


@app.get("/review-and-submit", response_class=HTMLResponse)
def page_9(request: Request, user: User | None = Depends(get_optional_user)):
    return _render_workspace_step(request, user, 9)


@app.get("/customer-details", response_class=HTMLResponse)
def customer_details_page(request: Request, user: User | None = Depends(get_optional_user)):
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return templates.TemplateResponse(request, "customer_details.html", _page_ctx(request, user, "Customer & Flight Details"))


@app.get("/staff/customers", response_class=HTMLResponse)
def staff_customers_page(request: Request, user: User | None = Depends(get_optional_user)):
    if not user or user.role != "staff":
        return RedirectResponse(url="/login", status_code=302)
    return templates.TemplateResponse(request, "staff_customers.html", _page_ctx(request, user, "Customer Directory & Remarks"))


@app.get("/report-lost", response_class=HTMLResponse)
def report_lost_page(request: Request, user: User | None = Depends(get_optional_user)):
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return templates.TemplateResponse(request, "report_lost.html", _page_ctx(request, user, "Report Lost Luggage"))


@app.get("/tracking", response_class=HTMLResponse)
def tracking_page(request: Request, user: User | None = Depends(get_optional_user)):
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return templates.TemplateResponse(request, "tracking.html", _page_ctx(request, user, "Live Bag Tracking"))


@app.get("/report-damaged", response_class=HTMLResponse)
def report_damaged_page(request: Request, user: User | None = Depends(get_optional_user)):
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return templates.TemplateResponse(request, "report_damaged.html", _page_ctx(request, user, "Report Damaged Luggage"))


@app.get("/agent", response_class=HTMLResponse)
def agent_page(request: Request, user: User | None = Depends(get_optional_user)):
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return templates.TemplateResponse(request, "agent_chat.html", _page_ctx(request, user, "SkyCare Baggage Concierge"))


@app.get("/staff/dashboard", response_class=HTMLResponse)
def staff_dashboard_page(request: Request, user: User | None = Depends(get_optional_user)):
    if not user or user.role != "staff":
        return RedirectResponse(url="/login", status_code=302)
    return templates.TemplateResponse(request, "staff_dashboard.html", _page_ctx(request, user, "Staff Operations Dashboard"))


@app.get("/staff/raw-data", response_class=HTMLResponse)
def staff_raw_data_page(request: Request, user: User | None = Depends(get_optional_user)):
    if not user or user.role != "staff":
        return RedirectResponse(url="/login", status_code=302)
    return templates.TemplateResponse(request, "raw_data.html", _page_ctx(request, user, "Raw Database Explorer"))
