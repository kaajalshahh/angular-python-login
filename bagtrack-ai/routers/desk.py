from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import secrets
from typing import Literal, Optional

import jwt
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from config import get_settings
from database import get_db
from models import (
    AgentActionLog,
    Bag,
    ClaimOrExpense,
    CustomerRemark,
    DamagedCase,
    Enquiry,
    Flight,
    LostCase,
    Notification,
    Passenger,
    ScanEvent,
    UploadedFile,
    User,
)
from services.auth_service import ACCESS_COOKIE_NAME, decode_token, get_optional_user
from services.courier_service import book_courier_delivery
from services.damage_service import recommend_damage_resolution
from services.matching_service import find_and_store_matches
from services.montreal_service import cap_at_montreal_limit, check_damage_window, check_delay_window
from services.notification_service import send_notification
from services.tracking_service import get_bag_tracking_payload, get_return_options

router = APIRouter(prefix="/api/desk", tags=["Service Desk"])
PRIVATE_UPLOAD_DIR = Path(__file__).resolve().parent.parent / "private_uploads"
DESK_COOKIE = "bagtrack_desk_session"
STAFF_PIN_COOKIE = "bagtrack_staff_pin"

ALLOWED_MIME_TO_EXT = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "application/pdf": ".pdf",
}


class VerifyPassengerRequest(BaseModel):
    pnr: str = Field(..., min_length=3, max_length=16)
    last_name: str = Field(..., min_length=2, max_length=64)


class StaffPinLoginRequest(BaseModel):
    pin: str = Field(..., min_length=2, max_length=32)


class DeskSaveRequest(BaseModel):
    full_name: Optional[str] = None
    phone: Optional[str] = None
    alternate_phone: Optional[str] = None
    email: Optional[str] = None
    passport_or_id: Optional[str] = None
    delivery_address: Optional[str] = None
    emergency_contact: Optional[str] = None
    preferred_language: Optional[str] = None
    preferred_contact_method: Optional[str] = None
    pnr: Optional[str] = None
    airline: Optional[str] = None
    flight_number: Optional[str] = None
    flight_date: Optional[str] = None
    origin_airport: Optional[str] = None
    destination_airport: Optional[str] = None
    transfer_airport: Optional[str] = None
    seat_number: Optional[str] = None
    bag_tag: Optional[str] = None
    bag_type: Optional[str] = None
    bag_color: Optional[str] = None
    bag_size: Optional[str] = None
    bag_brand: Optional[str] = None
    bag_weight_kg: Optional[float] = None
    bag_contents: Optional[str] = None
    bag_value_usd: Optional[float] = None
    issue_type: Optional[Literal["lost", "damaged"]] = None
    received_bag_at: Optional[str] = None
    delivery_date: Optional[str] = None
    delivery_time_slot: Optional[str] = None
    receiver_name: Optional[str] = None
    receiver_phone: Optional[str] = None
    customer_remark: Optional[str] = None


class DeskEnquiryRequest(BaseModel):
    subject: str = Field(..., min_length=3, max_length=160)
    description: str = Field(..., min_length=3, max_length=1000)
    priority: Literal["Low", "Normal", "High", "Urgent"] = "Normal"


def _create_session_jwt(claims: dict) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {**claims, "iat": now, "exp": now + timedelta(minutes=s.ACCESS_TOKEN_MINUTES)}
    return jwt.encode(payload, s.JWT_SECRET, algorithm=s.JWT_ALGORITHM)


def _decode_session_jwt(token: str | None) -> dict | None:
    if not token:
        return None
    s = get_settings()
    try:
        return jwt.decode(token, s.JWT_SECRET, algorithms=[s.JWT_ALGORITHM])
    except jwt.InvalidTokenError:
        return None


def get_verified_passenger(request: Request, db: Session = Depends(get_db)) -> Passenger | None:
    # 1. Check logged-in passenger JWT cookie
    auth_token = request.cookies.get(ACCESS_COOKIE_NAME)
    if auth_token:
        try:
            auth_claims = decode_token(auth_token)
            if auth_claims.get("role") == "passenger":
                p = db.query(Passenger).filter(Passenger.user_id == int(auth_claims["sub"])).first()
                if p:
                    return p
        except Exception:
            pass

    # 2. Fallback to desk session cookie
    claims = _decode_session_jwt(request.cookies.get(DESK_COOKIE))
    if not claims or "passenger_id" not in claims:
        return None
    return db.query(Passenger).filter(Passenger.id == int(claims["passenger_id"])).first()


def is_staff_pin_verified(request: Request) -> bool:
    auth_token = request.cookies.get(ACCESS_COOKIE_NAME)
    if auth_token:
        try:
            auth_claims = decode_token(auth_token)
            if auth_claims.get("role") == "staff":
                return True
        except Exception:
            pass
    claims = _decode_session_jwt(request.cookies.get(STAFF_PIN_COOKIE))
    return bool(claims and claims.get("staff_pin_ok") is True)


def require_staff_pin(request: Request) -> None:
    if not is_staff_pin_verified(request):
        raise HTTPException(status_code=401, detail="Staff PIN authentication required.")


def build_desk_state(db: Session, p: Passenger, include_staff_remarks: bool = False) -> dict:
    flight = db.query(Flight).filter(Flight.flight_number == p.flight_number).first()
    bag = p.bags[0] if p.bags else None
    lost_case = (
        db.query(LostCase)
        .filter(LostCase.passenger_id == p.id)
        .order_by(LostCase.id.desc())
        .first()
    )
    dmg_case = (
        db.query(DamagedCase)
        .filter(DamagedCase.passenger_id == p.id)
        .order_by(DamagedCase.id.desc())
        .first()
    )
    enquiries = (
        db.query(Enquiry)
        .filter(Enquiry.passenger_id == p.id)
        .order_by(Enquiry.id.desc())
        .all()
    )
    files = (
        db.query(UploadedFile)
        .filter(UploadedFile.passenger_id == p.id)
        .order_by(UploadedFile.id.desc())
        .all()
    )

    remark_query = db.query(CustomerRemark).filter(CustomerRemark.passenger_id == p.id)
    if not include_staff_remarks:
        remark_query = remark_query.filter(CustomerRemark.author_role != "staff")
    remarks = remark_query.order_by(CustomerRemark.created_at.desc()).all()

    history: list[dict] = []
    for lc in db.query(LostCase).filter(LostCase.passenger_id == p.id).all():
        history.append({"kind": "Lost Case", "title": f"{lc.case_code} — {lc.status}", "detail": f"Last airport: {lc.last_known_airport}", "timestamp": lc.updated_at.isoformat()})
    for dc in db.query(DamagedCase).filter(DamagedCase.passenger_id == p.id).all():
        history.append({"kind": "Damaged Case", "title": f"{dc.case_code} — {dc.damage_type} ({dc.approval_status})", "detail": f"Option: {dc.selected_option}", "timestamp": dc.created_at.isoformat()})
    if bag:
        for sc in db.query(ScanEvent).filter(ScanEvent.bag_id == bag.id).all():
            history.append({"kind": "Bag Scan", "title": f"{sc.airport_code} · {sc.stage}", "detail": sc.notes, "timestamp": sc.scanned_at.isoformat()})
    if p.user_id:
        for lg in db.query(AgentActionLog).filter(AgentActionLog.user_id == p.user_id).order_by(AgentActionLog.id.desc()).limit(10).all():
            history.append({"kind": "Agent Action", "title": lg.tool_name, "detail": lg.result_summary, "timestamp": lg.created_at.isoformat()})
    history.sort(key=lambda x: x["timestamp"], reverse=True)

    tracking = get_bag_tracking_payload(db, bag) if bag else None

    return {
        "verified": True,
        "customer": {
            "id": p.id,
            "full_name": p.full_name,
            "phone": p.phone,
            "alternate_phone": p.alternate_phone,
            "email": p.email,
            "passport_or_id": p.passport_or_id,
            "delivery_address": p.delivery_address,
            "emergency_contact": p.emergency_contact,
            "preferred_language": p.preferred_language,
            "preferred_contact_method": p.preferred_contact_method,
        },
        "flight": {
            "pnr": p.pnr,
            "airline": flight.airline if flight else p.airline,
            "flight_number": p.flight_number,
            "date": p.flight_date,
            "from_airport": p.origin_airport,
            "to_airport": p.destination_airport,
            "transit_airport": p.transfer_airport,
            "seat": p.seat_number,
            "status": flight.status if flight else p.booking_status,
        },
        "baggage": {
            "id": bag.id if bag else None,
            "bag_tag": bag.tag_number if bag else "",
            "bag_type": bag.bag_type if bag else "Hard-shell Spinner",
            "color": bag.color if bag else "",
            "size": bag.size if bag else "Medium",
            "brand": bag.brand if bag else "",
            "weight_kg": bag.weight_kg if bag else 18.0,
            "contents": bag.contents_summary if bag else "",
            "value_usd": bag.estimated_value_usd if bag else 400.0,
            "photo_url": bag.photo_url if bag else "/static/img/sample-bag.svg",
            "issue_type": "damaged" if (dmg_case or (bag and bag.status == "damaged")) else "lost",
            "date_received": bag.received_bag_at.strftime("%Y-%m-%d") if (bag and bag.received_bag_at) else "",
            "status": bag.status if bag else "searching",
        },
        "delivery": {
            "address": (lost_case.delivery_address if lost_case and lost_case.delivery_address else p.delivery_address),
            "date": lost_case.delivery_date if lost_case else "",
            "time_slot": lost_case.delivery_time_slot if lost_case else "18:00 - 21:00",
            "receiver_name": (lost_case.receiver_name if lost_case and lost_case.receiver_name else p.full_name),
            "receiver_phone": (lost_case.receiver_phone if lost_case and lost_case.receiver_phone else p.phone),
            "courier_partner": lost_case.courier_partner if lost_case else "BagTrack Express Courier",
            "cost_usd": lost_case.estimated_cost_usd if lost_case else 0.0,
            "tracking_number": lost_case.courier_tracking_id if lost_case else "",
            "status": lost_case.delivery_status if lost_case else "Not Scheduled",
        },
        "files": [
            {
                "id": f.id,
                "file_kind": f.file_kind,
                "original_filename": f.original_filename,
                "mime_type": f.mime_type,
                "size_bytes": f.size_bytes,
                "download_url": f"/api/desk/files/{f.id}",
                "created_at": f.created_at.isoformat(),
            }
            for f in files
        ],
        "enquiries": [
            {
                "id": e.id,
                "enquiry_number": e.enquiry_number,
                "subject": e.subject,
                "description": e.description,
                "priority": e.priority,
                "status": e.status,
                "created_at": e.created_at.isoformat(),
            }
            for e in enquiries
        ],
        "customer_remarks": [
            {
                "id": r.id,
                "author_name": r.author_name,
                "category": r.category,
                "remark_text": r.remark_text,
                "created_at": r.created_at.isoformat(),
            }
            for r in remarks if r.author_role != "staff"
        ],
        "staff_remarks": [
            {
                "id": r.id,
                "author_name": r.author_name,
                "category": r.category,
                "remark_text": r.remark_text,
                "created_at": r.created_at.isoformat(),
            }
            for r in remarks if r.author_role == "staff"
        ] if include_staff_remarks else [],
        "history": history,
        "tracking": tracking,
        "active_lost_case": {
            "id": lost_case.id,
            "case_code": lost_case.case_code,
            "status": lost_case.status,
            "last_known_airport": lost_case.last_known_airport,
            "missed_at_airport": lost_case.missed_at_airport,
            "marked_lost_after_21d": lost_case.marked_lost_after_21d,
            "return_options": get_return_options(lost_case),
        } if lost_case else None,
        "active_damaged_case": {
            "id": dmg_case.id,
            "case_code": dmg_case.case_code,
            "damage_type": dmg_case.damage_type,
            "severity": dmg_case.severity,
            "recommended_option": dmg_case.recommended_option,
            "selected_option": dmg_case.selected_option,
            "repair_status": dmg_case.repair_status,
            "approval_status": dmg_case.approval_status,
            "compensation_usd": dmg_case.compensation_usd,
            "compensation_sdr": dmg_case.compensation_sdr,
        } if dmg_case else None,
    }


@router.post("/verify")
def verify_pnr_and_last_name(
    payload: VerifyPassengerRequest,
    response: Response,
    db: Session = Depends(get_db),
):
    pnr = payload.pnr.strip().upper()
    last_name = payload.last_name.strip().lower()
    p = db.query(Passenger).filter(Passenger.pnr == pnr).first()
    if not p or p.full_name.strip().split()[-1].lower() != last_name:
        raise HTTPException(status_code=401, detail="PNR and last name do not match any saved record.")

    token = _create_session_jwt({"passenger_id": p.id, "pnr": p.pnr})
    response.set_cookie(key=DESK_COOKIE, value=token, httponly=True, samesite="lax", max_age=10800)
    return build_desk_state(db, p, include_staff_remarks=False)


@router.post("/reset-session")
def reset_desk_session(response: Response):
    response.delete_cookie(key=DESK_COOKIE)
    return {"verified": False}


@router.get("/state")
def get_desk_state(
    p: Passenger | None = Depends(get_verified_passenger),
    db: Session = Depends(get_db),
):
    if not p:
        return {"verified": False}
    return build_desk_state(db, p, include_staff_remarks=False)


@router.put("/save")
def save_desk_form(
    payload: DeskSaveRequest,
    p: Passenger | None = Depends(get_verified_passenger),
    db: Session = Depends(get_db),
):
    if not p:
        raise HTTPException(status_code=401, detail="Verify PNR and last name first.")

    for src, dst in [
        ("full_name", "full_name"),
        ("phone", "phone"),
        ("alternate_phone", "alternate_phone"),
        ("email", "email"),
        ("passport_or_id", "passport_or_id"),
        ("delivery_address", "delivery_address"),
        ("emergency_contact", "emergency_contact"),
        ("preferred_language", "preferred_language"),
        ("preferred_contact_method", "preferred_contact_method"),
        ("airline", "airline"),
        ("flight_number", "flight_number"),
        ("flight_date", "flight_date"),
        ("origin_airport", "origin_airport"),
        ("destination_airport", "destination_airport"),
        ("transfer_airport", "transfer_airport"),
        ("seat_number", "seat_number"),
    ]:
        val = getattr(payload, src)
        if val is not None:
            setattr(p, dst, val)

    bag = p.bags[0] if p.bags else None
    if bag:
        if payload.bag_tag is not None:
            bag.tag_number = payload.bag_tag.strip().upper() or bag.tag_number
        if payload.bag_type is not None:
            bag.bag_type = payload.bag_type
        if payload.bag_color is not None:
            bag.color = payload.bag_color
        if payload.bag_size is not None:
            bag.size = payload.bag_size
        if payload.bag_brand is not None:
            bag.brand = payload.bag_brand
        if payload.bag_weight_kg is not None:
            bag.weight_kg = payload.bag_weight_kg
        if payload.bag_contents is not None:
            bag.contents_summary = payload.bag_contents
        if payload.bag_value_usd is not None:
            bag.estimated_value_usd = payload.bag_value_usd
        if payload.received_bag_at:
            try:
                bag.received_bag_at = datetime.fromisoformat(payload.received_bag_at)
            except ValueError:
                pass

    lc = db.query(LostCase).filter(LostCase.passenger_id == p.id).order_by(LostCase.id.desc()).first()
    if lc:
        if payload.delivery_address is not None:
            lc.delivery_address = payload.delivery_address
        if payload.delivery_date is not None:
            lc.delivery_date = payload.delivery_date
        if payload.delivery_time_slot is not None:
            lc.delivery_time_slot = payload.delivery_time_slot
        if payload.receiver_name is not None:
            lc.receiver_name = payload.receiver_name
        if payload.receiver_phone is not None:
            lc.receiver_phone = payload.receiver_phone

    if payload.customer_remark and payload.customer_remark.strip():
        db.add(
            CustomerRemark(
                passenger_id=p.id,
                author_name=p.full_name,
                author_role="passenger",
                category="Customer Note",
                remark_text=payload.customer_remark.strip(),
            )
        )

    db.commit()
    db.refresh(p)
    return build_desk_state(db, p, include_staff_remarks=False)


@router.post("/enquiries", status_code=status.HTTP_201_CREATED)
def create_enquiry(
    payload: DeskEnquiryRequest,
    p: Passenger | None = Depends(get_verified_passenger),
    db: Session = Depends(get_db),
):
    if not p:
        raise HTTPException(status_code=401, detail="Verify PNR and last name first.")
    enq_num = f"ENQ-{secrets.randbelow(9000) + 1000}"
    enq = Enquiry(
        enquiry_number=enq_num,
        passenger_id=p.id,
        subject=payload.subject.strip(),
        description=payload.description.strip(),
        priority=payload.priority,
        status="Open",
    )
    db.add(enq)
    db.commit()
    db.refresh(enq)
    return {
        "id": enq.id,
        "enquiry_number": enq.enquiry_number,
        "subject": enq.subject,
        "priority": enq.priority,
        "status": enq.status,
    }


@router.post("/files", status_code=status.HTTP_201_CREATED)
async def upload_private_file(
    file_kind: str = Form(...),
    file: UploadFile = File(...),
    p: Passenger | None = Depends(get_verified_passenger),
    db: Session = Depends(get_db),
):
    if not p:
        raise HTTPException(status_code=401, detail="Verify PNR and last name first.")
    if file_kind not in ("boarding_pass", "bag_tag", "id_doc", "receipt", "damage_photo"):
        raise HTTPException(status_code=400, detail="Invalid file category.")
    if file.content_type not in ALLOWED_MIME_TO_EXT:
        raise HTTPException(status_code=400, detail="Only PNG, JPEG, WEBP images and PDF files are allowed.")

    data = await file.read()
    settings = get_settings()
    if len(data) == 0 or len(data) > settings.max_upload_bytes:
        raise HTTPException(status_code=400, detail=f"File size must be between 1 byte and {settings.MAX_UPLOAD_MB} MB.")

    PRIVATE_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    ext = ALLOWED_MIME_TO_EXT[file.content_type]
    stored_name = f"p{p.id}_{secrets.token_hex(12)}{ext}"
    (PRIVATE_UPLOAD_DIR / stored_name).write_bytes(data)

    rec = UploadedFile(
        passenger_id=p.id,
        file_kind=file_kind,
        original_filename=file.filename or f"upload{ext}",
        stored_filename=stored_name,
        mime_type=file.content_type,
        size_bytes=len(data),
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return {
        "id": rec.id,
        "file_kind": rec.file_kind,
        "original_filename": rec.original_filename,
        "size_bytes": rec.size_bytes,
        "download_url": f"/api/desk/files/{rec.id}",
    }


@router.get("/files/{file_id}")
def download_private_file(
    file_id: int,
    request: Request,
    p: Passenger | None = Depends(get_verified_passenger),
    db: Session = Depends(get_db),
):
    rec = db.query(UploadedFile).filter(UploadedFile.id == file_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="File not found.")
    if not is_staff_pin_verified(request):
        if not p or rec.passenger_id != p.id:
            raise HTTPException(status_code=403, detail="Access denied to private file.")

    path = PRIVATE_UPLOAD_DIR / rec.stored_filename
    if not path.exists():
        raise HTTPException(status_code=404, detail="File missing on disk.")
    return FileResponse(path, media_type=rec.mime_type, filename=rec.original_filename)


@router.post("/staff/pin-login")
def staff_pin_login(payload: StaffPinLoginRequest, response: Response):
    settings = get_settings()
    if not secrets.compare_digest(payload.pin.strip(), settings.STAFF_PIN):
        raise HTTPException(status_code=401, detail="Invalid Staff PIN.")
    token = _create_session_jwt({"staff_pin_ok": True})
    response.set_cookie(key=STAFF_PIN_COOKIE, value=token, httponly=True, samesite="lax", max_age=10800)
    return {"authenticated": True}


@router.post("/staff/pin-logout")
def staff_pin_logout(response: Response):
    response.delete_cookie(key=STAFF_PIN_COOKIE)
    return {"authenticated": False}


@router.get("/staff/overview")
def staff_pin_overview(request: Request, db: Session = Depends(get_db)):
    require_staff_pin(request)
    passengers = db.query(Passenger).order_by(Passenger.id.asc()).all()
    pending_claims = db.query(ClaimOrExpense).filter(ClaimOrExpense.approval_status == "pending_staff").all()
    enquiries = db.query(Enquiry).order_by(Enquiry.id.desc()).all()
    logs = db.query(AgentActionLog).order_by(AgentActionLog.id.desc()).limit(30).all()
    return {
        "passengers": [
            {
                "id": p.id,
                "full_name": p.full_name,
                "pnr": p.pnr,
                "flight_number": p.flight_number,
                "email": p.email,
                "phone": p.phone,
                "staff_remarks": [
                    {"id": r.id, "author_name": r.author_name, "remark_text": r.remark_text, "created_at": r.created_at.isoformat()}
                    for r in p.remark_entries if r.author_role == "staff"
                ],
            }
            for p in passengers
        ],
        "pending_claims": [
            {
                "id": cl.id,
                "passenger_name": cl.passenger.full_name if cl.passenger else "",
                "claim_kind": cl.claim_kind,
                "amount_usd": cl.amount_usd,
                "amount_sdr": cl.amount_sdr,
                "receipt_notes": cl.receipt_notes,
            }
            for cl in pending_claims
        ],
        "enquiries": [
            {
                "id": e.id,
                "enquiry_number": e.enquiry_number,
                "passenger_name": e.passenger.full_name if e.passenger else "",
                "subject": e.subject,
                "priority": e.priority,
                "status": e.status,
            }
            for e in enquiries
        ],
        "agent_logs": [
            {"id": l.id, "tool_name": l.tool_name, "result_summary": l.result_summary, "created_at": l.created_at.isoformat()}
            for l in logs
        ],
    }


@router.post("/staff/claims/{claim_id}/decision")
def staff_pin_decide_claim(
    claim_id: int,
    decision: Literal["approved", "rejected"],
    request: Request,
    db: Session = Depends(get_db),
):
    require_staff_pin(request)
    claim = db.query(ClaimOrExpense).filter(ClaimOrExpense.id == claim_id).first()
    if not claim:
        raise HTTPException(status_code=404, detail="Claim not found.")
    claim.approval_status = decision
    if claim.case_type == "damaged":
        dc = db.query(DamagedCase).filter(DamagedCase.id == claim.case_id).first()
        if dc:
            dc.approval_status = decision
    db.commit()
    return {"id": claim.id, "approval_status": claim.approval_status}


@router.post("/staff/passengers/{passenger_id}/remark")
def staff_pin_add_remark(
    passenger_id: int,
    remark_text: str = Form(...),
    request: Request = None,
    db: Session = Depends(get_db),
):
    require_staff_pin(request)
    p = db.query(Passenger).filter(Passenger.id == passenger_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Passenger not found.")
    rem = CustomerRemark(
        passenger_id=p.id,
        author_name="Airline Staff Desk",
        author_role="staff",
        category="Staff Internal",
        remark_text=remark_text.strip(),
    )
    db.add(rem)
    db.commit()
    return {"status": "added"}
