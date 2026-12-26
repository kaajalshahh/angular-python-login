from datetime import date, datetime, timezone
import json
import re
import secrets
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from models import (
    AgentActionLog,
    Bag,
    CustomerRemark,
    Enquiry,
    Notification,
    ScanEvent,
    User,
    WorkspaceFile,
)
from services.auth_service import require_staff
from services.i18n_service import (
    LANGUAGE_CODES,
    get_translations,
    resolve_customer_lang_code,
    t,
)
from services.montreal_service import cap_at_montreal_limit

router = APIRouter(prefix="/api/workspace", tags=["Workspace"])
LANG_COOKIE = "bagtrack_lang"


def _req_lang(request: Request) -> str:
    q_lang = request.query_params.get("lang")
    if q_lang in LANGUAGE_CODES:
        return q_lang
    c_lang = request.cookies.get(LANG_COOKIE)
    return c_lang if c_lang in LANGUAGE_CODES else "en"


class SetLangRequest(BaseModel):
    lang: str = "en"


@router.get("/i18n/{lang}")
def get_locale_bundle(lang: str):
    code = lang if lang in LANGUAGE_CODES else "en"
    return {"lang": code, "dir": "rtl" if code == "ar" else "ltr", "translations": get_translations(code)}


@router.post("/i18n/set")
def set_locale_cookie(payload: SetLangRequest, response: Response):
    code = payload.lang if payload.lang in LANGUAGE_CODES else "en"
    response.set_cookie(key=LANG_COOKIE, value=code, httponly=False, samesite="lax", max_age=31536000)
    return {"lang": code, "dir": "rtl" if code == "ar" else "ltr"}

NAME_RE = re.compile(r"^[A-Za-z][A-Za-z\s'\-]{0,58}$")
PHONE_RE = re.compile(r"^\+?[\d\s\-()]{8,18}$")
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
PNR_RE = re.compile(r"^[A-Z0-9]{5,8}$")
FLIGHT_RE = re.compile(r"^[A-Z0-9]{2}-?\d{2,4}$")
BAG_TAG_RE = re.compile(r"^BT-\d{4}$")
POSTAL_RE = re.compile(r"^[A-Z0-9\-\s]{4,10}$", re.IGNORECASE)


class StepSaveRequest(BaseModel):
    data: dict[str, Any] = Field(default_factory=dict)


class EnquiryCreateRequest(BaseModel):
    subject: str = Field(..., min_length=3, max_length=160)
    description: str = Field(..., min_length=3, max_length=1000)
    priority: str = "Normal"


class RemarkCreateReq(BaseModel):
    author_role: str = "passenger"
    remark_text: str = Field(..., min_length=2, max_length=1000)


class WorkspaceAgentRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    current_step: int = Field(default=1, ge=1, le=9)
    confirmed: bool = False


def _get_or_create_workspace(db: Session) -> WorkspaceFile:
    wf = db.query(WorkspaceFile).order_by(WorkspaceFile.id.asc()).first()
    if not wf:
        wf = WorkspaceFile(file_reference="BT-FILE-1001")
        db.add(wf)
        db.commit()
        db.refresh(wf)
    return wf


def _validate_step(step: int, data: dict[str, Any]) -> dict[str, str]:
    errors: dict[str, str] = {}
    today_str = date.today().isoformat()

    def req(key: str, label: str) -> str:
        val = str(data.get(key, "") or "").strip()
        if not val:
            errors[key] = f"{label} is required."
        return val

    if step == 1:
        req("file_reference", "File reference")
        req("case_type", "Case type")
        req("priority", "Priority")
        req("intake_airport", "Intake airport")
    elif step == 2:
        pass  # Remarks are optional additions
    elif step == 3:
        fn = req("first_name", "First name")
        if fn and not NAME_RE.match(fn):
            errors["first_name"] = "First name must contain letters only."
        mn = str(data.get("middle_name", "") or "").strip()
        if mn and not re.match(r"^[A-Za-z.\s'\-]{1,50}$", mn):
            errors["middle_name"] = "Middle name contains invalid characters."
        ln = req("last_name", "Last name")
        if ln and not NAME_RE.match(ln):
            errors["last_name"] = "Last name must contain letters only."
        ph = req("phone", "Phone")
        if ph and not PHONE_RE.match(ph):
            errors["phone"] = "Enter a valid phone number (8-18 digits)."
        em = req("email", "Email")
        if em and not EMAIL_RE.match(em):
            errors["email"] = "Enter a valid email address."
        req("preferred_language", "Preferred language")
    elif step == 4:
        pnr = req("pnr", "PNR").upper()
        if pnr and not PNR_RE.match(pnr):
            errors["pnr"] = "PNR must be 5-8 letters/digits (e.g. BT1001)."
        req("airline", "Airline")
        fl = req("flight_number", "Flight number").upper()
        if fl and not FLIGHT_RE.match(fl):
            errors["flight_number"] = "Flight number must look like AI-101 or EK501."
        req("flight_date", "Flight date")
        fr = req("origin_airport", "From airport").upper()
        to = req("destination_airport", "To airport").upper()
        if fr and len(fr) != 3:
            errors["origin_airport"] = "Use 3-letter IATA code (e.g. AMD)."
        if to and len(to) != 3:
            errors["destination_airport"] = "Use 3-letter IATA code (e.g. LHR)."
    elif step == 5:
        tag = req("bag_tag", "Bag tag").upper()
        if tag and not BAG_TAG_RE.match(tag):
            errors["bag_tag"] = "Bag tag must match BT-1234."
        req("bag_color", "Colour")
        req("bag_size", "Size")
        req("bag_brand", "Brand")
        try:
            val = float(data.get("value_usd", 0) or 0)
            if val <= 0:
                errors["value_usd"] = "Value must be greater than 0."
        except (TypeError, ValueError):
            errors["value_usd"] = "Value must be numeric."
    elif step == 6:
        mode = data.get("delivery_mode", "home")
        d = data.get("delivery_data") or {}
        if mode == "home":
            sub = d.get("home") or {}
            if not str(sub.get("line1", "")).strip():
                errors["home.line1"] = "Address line 1 (flat or house number) is required."
            if not str(sub.get("line2", "")).strip():
                errors["home.line2"] = "Address line 2 (society or building name) is required."
            if not str(sub.get("city", "")).strip():
                errors["home.city"] = "City is required."
            if not str(sub.get("state", "")).strip():
                errors["home.state"] = "State is required."
            pc = str(sub.get("postal_code", "")).strip()
            if not pc or not POSTAL_RE.match(pc):
                errors["home.postal_code"] = "Valid PIN / ZIP code (4-10 chars) is required."
            if not str(sub.get("country", "")).strip():
                errors["home.country"] = "Country is required."
        elif mode == "temporary":
            sub = d.get("temporary") or {}
            ttype = sub.get("temp_type", "Hotel")
            if ttype == "Hotel":
                if not str(sub.get("hotel_name", "")).strip():
                    errors["temporary.hotel_name"] = "Hotel name is required."
                sf = str(sub.get("staying_from", "")).strip()
                su = str(sub.get("staying_until", "")).strip()
                if not sf:
                    errors["temporary.staying_from"] = "Staying from date is required."
                if not su:
                    errors["temporary.staying_until"] = "Staying until date is required."
                if sf and su and su < sf:
                    errors["temporary.staying_until"] = "'Until' date cannot be before 'From' date."
                if not str(sub.get("reservation_name", "")).strip():
                    errors["temporary.reservation_name"] = "Name on reservation is required."
            ph = str(sub.get("phone", "")).strip()
            if not ph or not PHONE_RE.match(ph):
                errors["temporary.phone"] = "Valid phone number is required."
            if not str(sub.get("address", "")).strip():
                errors["temporary.address"] = "Address is required."
            if not str(sub.get("city", "")).strip():
                errors["temporary.city"] = "City is required."
            if not str(sub.get("state", "")).strip():
                errors["temporary.state"] = "State is required."
            pc = str(sub.get("postal_code", "")).strip()
            if not pc or not POSTAL_RE.match(pc):
                errors["temporary.postal_code"] = "Valid ZIP / postal code is required."
            if not str(sub.get("country", "")).strip():
                errors["temporary.country"] = "Country is required."
        elif mode == "forward":
            sub = d.get("forward") or {}
            if not str(sub.get("station", "")).strip():
                errors["forward.station"] = "Forwarding station is required."
            fl = str(sub.get("flight_number", "")).strip().upper()
            if not fl or not FLIGHT_RE.match(fl):
                errors["forward.flight_number"] = "Valid flight number is required."
            dt = str(sub.get("date", "")).strip()
            if not dt:
                errors["forward.date"] = "Forwarding date is required."
            elif dt < today_str:
                errors["forward.date"] = "Forwarding date cannot be in the past."
        elif mode == "hold":
            sub = d.get("hold") or {}
            if not str(sub.get("airport", "")).strip():
                errors["hold.airport"] = "Airport is required."
            cd = str(sub.get("collection_date", "")).strip()
            if not cd:
                errors["hold.collection_date"] = "Collection date is required."
            elif cd < today_str:
                errors["hold.collection_date"] = "Collection date cannot be in the past."
            if not str(sub.get("collection_time", "")).strip():
                errors["hold.collection_time"] = "Collection time is required."
            if not str(sub.get("collector_name", "")).strip():
                errors["hold.collector_name"] = "Collector name is required."
            ph = str(sub.get("phone", "")).strip()
            if not ph or not PHONE_RE.match(ph):
                errors["hold.phone"] = "Valid collector phone is required."
            if not str(sub.get("id_type", "")).strip():
                errors["hold.id_type"] = "ID type is required."
        elif mode == "tba":
            sub = d.get("tba") or {}
            fd = str(sub.get("follow_up_date", "")).strip()
            if not fd:
                errors["tba.follow_up_date"] = "Follow-up date is required."
            elif fd < today_str:
                errors["tba.follow_up_date"] = "Follow-up date cannot be in the past."
            if not str(sub.get("note", "")).strip():
                errors["tba.note"] = "Follow-up note is required."
        else:
            errors["delivery_mode"] = "Invalid delivery option."
    elif step == 7:
        try:
            comp = float(data.get("compensation_usd", 0) or 0)
            if comp < 0:
                errors["compensation_usd"] = "Compensation cannot be negative."
        except (TypeError, ValueError):
            errors["compensation_usd"] = "Compensation must be numeric."
    return errors


def _serialize_workspace(db: Session, wf: WorkspaceFile) -> dict:
    remarks = []
    enquiries = []
    history = []
    if wf.passenger_id:
        remarks = [
            {
                "id": r.id,
                "author_name": r.author_name,
                "author_role": r.author_role,
                "category": r.category,
                "remark_text": r.remark_text,
                "created_at": r.created_at.isoformat(),
            }
            for r in db.query(CustomerRemark)
            .filter(CustomerRemark.passenger_id == wf.passenger_id)
            .order_by(CustomerRemark.created_at.desc())
            .all()
        ]
        enquiries = [
            {
                "id": e.id,
                "enquiry_number": e.enquiry_number,
                "subject": e.subject,
                "description": e.description,
                "priority": e.priority,
                "status": e.status,
                "created_at": e.created_at.isoformat(),
            }
            for e in db.query(Enquiry)
            .filter(Enquiry.passenger_id == wf.passenger_id)
            .order_by(Enquiry.id.desc())
            .all()
        ]

    bag = db.query(Bag).filter(Bag.tag_number == wf.bag_tag).first()
    if bag:
        for sc in db.query(ScanEvent).filter(ScanEvent.bag_id == bag.id).all():
            history.append({
                "kind": "Scan",
                "title": f"{sc.airport_code} · {sc.stage}",
                "detail": sc.notes,
                "timestamp": sc.scanned_at.isoformat(),
            })
    for lg in db.query(AgentActionLog).order_by(AgentActionLog.id.desc()).limit(15).all():
        history.append({
            "kind": "Agent",
            "title": lg.tool_name,
            "detail": lg.result_summary,
            "timestamp": lg.created_at.isoformat(),
        })
    history.sort(key=lambda x: x["timestamp"], reverse=True)

    full_name = " ".join(p for p in [wf.first_name, wf.middle_name, wf.last_name] if p).strip()
    return {
        "file_reference": wf.file_reference,
        "case_type": wf.case_type,
        "file_status": wf.file_status,
        "priority": wf.priority,
        "intake_airport": wf.intake_airport,
        "montreal_deadline": wf.montreal_deadline,
        "is_closed": wf.is_closed,
        "is_submitted": wf.is_submitted,
        "first_name": wf.first_name,
        "middle_name": wf.middle_name,
        "last_name": wf.last_name,
        "customer_full_name": full_name,
        "phone": wf.phone,
        "email": wf.email,
        "preferred_language": wf.preferred_language,
        "pnr": wf.pnr,
        "airline": wf.airline,
        "flight_number": wf.flight_number,
        "flight_date": wf.flight_date,
        "origin_airport": wf.origin_airport,
        "destination_airport": wf.destination_airport,
        "transit_airport": wf.transit_airport,
        "seat_number": wf.seat_number,
        "bag_count": wf.bag_count,
        "bag_tag": wf.bag_tag,
        "bag_type": wf.bag_type,
        "bag_color": wf.bag_color,
        "bag_size": wf.bag_size,
        "bag_brand": wf.bag_brand,
        "weight_kg": wf.weight_kg,
        "contents": wf.contents,
        "value_usd": wf.value_usd,
        "issue_type": wf.issue_type,
        "date_received": wf.date_received,
        "delivery_mode": wf.delivery_mode,
        "delivery_data": json.loads(wf.delivery_data_json or "{}"),
        "delivery_instructions": wf.delivery_instructions,
        "interim_expense_usd": wf.interim_expense_usd,
        "courier_cost_usd": wf.courier_cost_usd,
        "resolution_option": wf.resolution_option,
        "compensation_usd": wf.compensation_usd,
        "compensation_sdr": wf.compensation_sdr,
        "approval_status": wf.approval_status,
        "step_status": json.loads(wf.step_status_json or "{}"),
        "remarks": remarks,
        "enquiries": enquiries,
        "history": history,
    }


@router.get("")
def get_workspace(_staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    wf = _get_or_create_workspace(db)
    return _serialize_workspace(db, wf)


def _apply_step_fields(wf: WorkspaceFile, step_num: int, data: dict[str, Any]) -> None:
    if step_num == 1:
        if "file_reference" in data and str(data["file_reference"]).strip():
            wf.file_reference = str(data["file_reference"]).strip()
        if "case_type" in data:
            wf.case_type = str(data["case_type"])
        if "file_status" in data:
            wf.file_status = str(data["file_status"])
        if "priority" in data:
            wf.priority = str(data["priority"])
        if "intake_airport" in data:
            wf.intake_airport = str(data["intake_airport"]).upper()
        if "montreal_deadline" in data:
            wf.montreal_deadline = str(data["montreal_deadline"])
    elif step_num == 3:
        if "first_name" in data:
            wf.first_name = str(data["first_name"]).strip()
        if "middle_name" in data:
            wf.middle_name = str(data.get("middle_name", "") or "").strip()
        if "last_name" in data:
            wf.last_name = str(data["last_name"]).strip()
        if "phone" in data:
            wf.phone = str(data["phone"]).strip()
        if "email" in data:
            wf.email = str(data["email"]).strip()
        if "preferred_language" in data:
            wf.preferred_language = str(data["preferred_language"]).strip()
    elif step_num == 4:
        if "pnr" in data:
            wf.pnr = str(data["pnr"]).strip().upper()
        if "airline" in data:
            wf.airline = str(data["airline"]).strip()
        if "flight_number" in data:
            wf.flight_number = str(data["flight_number"]).strip().upper()
        if "flight_date" in data:
            wf.flight_date = str(data["flight_date"]).strip()
        if "origin_airport" in data:
            wf.origin_airport = str(data["origin_airport"]).strip().upper()
        if "destination_airport" in data:
            wf.destination_airport = str(data["destination_airport"]).strip().upper()
        if "transit_airport" in data:
            wf.transit_airport = str(data.get("transit_airport", "") or "").strip().upper()
        if "seat_number" in data:
            wf.seat_number = str(data.get("seat_number", "") or "").strip().upper()
    elif step_num == 5:
        if "bag_count" in data:
            wf.bag_count = int(data.get("bag_count", wf.bag_count) or 1)
        if "bag_tag" in data:
            wf.bag_tag = str(data["bag_tag"]).strip().upper()
        if "bag_type" in data:
            wf.bag_type = str(data["bag_type"])
        if "bag_color" in data:
            wf.bag_color = str(data["bag_color"]).strip()
        if "bag_size" in data:
            wf.bag_size = str(data["bag_size"]).strip()
        if "bag_brand" in data:
            wf.bag_brand = str(data["bag_brand"]).strip()
        if "weight_kg" in data:
            wf.weight_kg = float(data.get("weight_kg", wf.weight_kg) or 18.0)
        if "contents" in data:
            wf.contents = str(data.get("contents", "") or "")
        if "value_usd" in data:
            wf.value_usd = float(data.get("value_usd", wf.value_usd) or 400.0)
        if "issue_type" in data:
            wf.issue_type = str(data["issue_type"])
        if "date_received" in data:
            wf.date_received = str(data.get("date_received", "") or "")
    elif step_num == 6:
        if "delivery_mode" in data:
            wf.delivery_mode = str(data["delivery_mode"])
        existing = json.loads(wf.delivery_data_json or "{}")
        incoming = data.get("delivery_data") or {}
        existing.update(incoming)
        wf.delivery_data_json = json.dumps(existing)
        if "delivery_instructions" in data:
            wf.delivery_instructions = str(data.get("delivery_instructions", "") or "")
    elif step_num == 7:
        if "interim_expense_usd" in data:
            wf.interim_expense_usd = float(data.get("interim_expense_usd", 0) or 0)
        if "courier_cost_usd" in data:
            wf.courier_cost_usd = float(data.get("courier_cost_usd", 0) or 0)
        if "resolution_option" in data:
            wf.resolution_option = str(data["resolution_option"])
        if "compensation_usd" in data:
            req_comp = float(data.get("compensation_usd", 0) or 0)
            capped_usd, capped_sdr, _ = cap_at_montreal_limit(req_comp)
            wf.compensation_usd = capped_usd
            wf.compensation_sdr = capped_sdr
        if "approval_status" in data:
            wf.approval_status = str(data["approval_status"])


@router.put("/draft/{step_num}")
def autosave_workspace_draft(
    step_num: int,
    payload: StepSaveRequest,
    _staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    if step_num < 1 or step_num > 9:
        raise HTTPException(status_code=400, detail="Invalid step number.")
    wf = _get_or_create_workspace(db)
    _apply_step_fields(wf, step_num, payload.data)
    wf.updated_at = datetime.now(timezone.utc)
    db.commit()
    return {"draft_saved": True, "step": step_num}


@router.put("/step/{step_num}")
def save_workspace_step(
    step_num: int,
    payload: StepSaveRequest,
    request: Request,
    _staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    lang = _req_lang(request)
    if step_num < 1 or step_num > 9:
        raise HTTPException(status_code=400, detail=t(lang, "validation_fix"))
    wf = _get_or_create_workspace(db)
    data = payload.data
    errors = _validate_step(step_num, data)
    statuses = json.loads(wf.step_status_json or "{}")

    if errors:
        statuses[str(step_num)] = "error"
        wf.step_status_json = json.dumps(statuses)
        db.commit()
        raise HTTPException(status_code=422, detail={"message": t(lang, "validation_fix"), "errors": errors})

    if step_num == 1:
        wf.file_reference = str(data.get("file_reference", wf.file_reference)).strip()
        wf.case_type = str(data.get("case_type", wf.case_type))
        wf.file_status = str(data.get("file_status", wf.file_status))
        wf.priority = str(data.get("priority", wf.priority))
        wf.intake_airport = str(data.get("intake_airport", wf.intake_airport)).upper()
        wf.montreal_deadline = str(data.get("montreal_deadline", wf.montreal_deadline))
    elif step_num == 3:
        wf.first_name = str(data["first_name"]).strip()
        wf.middle_name = str(data.get("middle_name", "") or "").strip()
        wf.last_name = str(data["last_name"]).strip()
        wf.phone = str(data["phone"]).strip()
        wf.email = str(data["email"]).strip()
        wf.preferred_language = str(data["preferred_language"]).strip()
    elif step_num == 4:
        wf.pnr = str(data["pnr"]).strip().upper()
        wf.airline = str(data["airline"]).strip()
        wf.flight_number = str(data["flight_number"]).strip().upper()
        wf.flight_date = str(data["flight_date"]).strip()
        wf.origin_airport = str(data["origin_airport"]).strip().upper()
        wf.destination_airport = str(data["destination_airport"]).strip().upper()
        wf.transit_airport = str(data.get("transit_airport", "") or "").strip().upper()
        wf.seat_number = str(data.get("seat_number", "") or "").strip().upper()
    elif step_num == 5:
        wf.bag_count = int(data.get("bag_count", wf.bag_count) or 1)
        wf.bag_tag = str(data["bag_tag"]).strip().upper()
        wf.bag_type = str(data.get("bag_type", wf.bag_type))
        wf.bag_color = str(data["bag_color"]).strip()
        wf.bag_size = str(data["bag_size"]).strip()
        wf.bag_brand = str(data["bag_brand"]).strip()
        wf.weight_kg = float(data.get("weight_kg", wf.weight_kg) or 18.0)
        wf.contents = str(data.get("contents", "") or "")
        wf.value_usd = float(data.get("value_usd", wf.value_usd) or 400.0)
        wf.issue_type = str(data.get("issue_type", wf.issue_type))
        wf.date_received = str(data.get("date_received", "") or "")
    elif step_num == 6:
        wf.delivery_mode = str(data["delivery_mode"])
        existing = json.loads(wf.delivery_data_json or "{}")
        incoming = data.get("delivery_data") or {}
        existing.update(incoming)
        wf.delivery_data_json = json.dumps(existing)
        wf.delivery_instructions = str(data.get("delivery_instructions", "") or "")
    elif step_num == 7:
        wf.interim_expense_usd = float(data.get("interim_expense_usd", 0) or 0)
        wf.courier_cost_usd = float(data.get("courier_cost_usd", 0) or 0)
        wf.resolution_option = str(data.get("resolution_option", wf.resolution_option))
        req_comp = float(data.get("compensation_usd", 0) or 0)
        capped_usd, capped_sdr, _ = cap_at_montreal_limit(req_comp)
        wf.compensation_usd = capped_usd
        wf.compensation_sdr = capped_sdr
        wf.approval_status = str(data.get("approval_status", wf.approval_status))

    statuses[str(step_num)] = "complete"
    wf.step_status_json = json.dumps(statuses)
    wf.updated_at = datetime.now(timezone.utc)
    if wf.passenger_id:
        cust_lang = resolve_customer_lang_code(wf.preferred_language)
        full_name = f"{wf.first_name} {wf.last_name}".strip()
        db.add(
            Notification(
                passenger_id=wf.passenger_id,
                channel="email",
                recipient=wf.email,
                subject=t(cust_lang, "notif_saved_subject", ref=wf.file_reference),
                body=t(cust_lang, "notif_saved_body", name=full_name, ref=wf.file_reference, status=wf.file_status),
                status="sent",
            )
        )
    db.commit()
    db.refresh(wf)
    return _serialize_workspace(db, wf)


@router.post("/remarks")
def add_workspace_remark(
    payload: RemarkCreateReq,
    staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    wf = _get_or_create_workspace(db)
    if wf.passenger_id:
        db.add(
            CustomerRemark(
                passenger_id=wf.passenger_id,
                author_name=f"{wf.first_name} {wf.last_name}" if payload.author_role == "passenger" else staff.full_name,
                author_role=payload.author_role,
                category="Customer Note" if payload.author_role == "passenger" else "Staff Internal",
                remark_text=payload.remark_text.strip(),
            )
        )
        statuses = json.loads(wf.step_status_json or "{}")
        statuses["2"] = "complete"
        wf.step_status_json = json.dumps(statuses)
        db.commit()
    return _serialize_workspace(db, wf)


@router.post("/enquiry")
def create_workspace_enquiry(
    payload: EnquiryCreateRequest,
    _staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    wf = _get_or_create_workspace(db)
    enq_num = f"ENQ-{secrets.randbelow(9000) + 1000}"
    if wf.passenger_id:
        db.add(
            Enquiry(
                enquiry_number=enq_num,
                passenger_id=wf.passenger_id,
                subject=payload.subject.strip(),
                description=payload.description.strip(),
                priority=payload.priority,
                status="Open",
            )
        )
        db.commit()
    return {"enquiry_number": enq_num, "workspace": _serialize_workspace(db, wf)}


@router.post("/close")
def close_workspace_file(_staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    wf = _get_or_create_workspace(db)
    wf.is_closed = True
    wf.file_status = "Closed"
    db.commit()
    return _serialize_workspace(db, wf)


@router.post("/submit")
def submit_workspace_file(_staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    wf = _get_or_create_workspace(db)
    wf.is_submitted = True
    wf.file_status = "Submitted"
    statuses = json.loads(wf.step_status_json or "{}")
    statuses["9"] = "complete"
    wf.step_status_json = json.dumps(statuses)
    db.commit()
    return _serialize_workspace(db, wf)


@router.post("/agent")
def workspace_flight_agent(
    payload: WorkspaceAgentRequest,
    staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    wf = _get_or_create_workspace(db)
    step = payload.current_step
    msg = payload.message.strip()
    lower = msg.lower()
    next_step = None

    # Parse common fields from message
    email_m = re.search(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}", msg)
    phone_m = re.search(r"(\+?\d[\d\-\s]{7,15}\d)", msg)
    pnr_m = re.search(r"\b([A-Z]{2}\d{4})\b", msg, re.IGNORECASE)
    tag_m = re.search(r"\b(BT-\d{4})\b", msg, re.IGNORECASE)
    flight_m = re.search(r"\b([A-Z]{2}-\d{2,4})\b", msg, re.IGNORECASE)

    updated_fields: list[str] = []

    if step == 3:
        if email_m:
            wf.email = email_m.group(0).lower()
            updated_fields.append("email")
        if phone_m:
            wf.phone = phone_m.group(1).strip()
            updated_fields.append("phone")
        name_m = re.search(r"(?:name is|customer)\s+([A-Za-z]+)(?:\s+([A-Za-z.]+))?\s+([A-Za-z]+)", msg, re.IGNORECASE)
        if name_m:
            wf.first_name = name_m.group(1).title()
            if name_m.group(2):
                wf.middle_name = name_m.group(2)
            wf.last_name = name_m.group(3).title()
            updated_fields.extend(["first_name", "last_name"])
    elif step == 4:
        if pnr_m:
            wf.pnr = pnr_m.group(1).upper()
            updated_fields.append("pnr")
        if flight_m and not flight_m.group(1).upper().startswith("BT-"):
            wf.flight_number = flight_m.group(1).upper()
            updated_fields.append("flight_number")
    elif step == 5:
        if tag_m:
            wf.bag_tag = tag_m.group(1).upper()
            updated_fields.append("bag_tag")
        for col in ("Navy", "Black", "Red", "Silver", "Olive", "Burgundy"):
            if re.search(rf"\b{col}\b", msg, re.IGNORECASE):
                wf.bag_color = col
                updated_fields.append("bag_color")
                break
        for br in ("Samsonite", "Tumi", "American Tourister", "Rimowa", "Delsey", "VIP"):
            if re.search(rf"\b{br}\b", msg, re.IGNORECASE):
                wf.bag_brand = br
                updated_fields.append("bag_brand")
                break
    elif step == 6:
        for mode_kw, mode_id in [
            ("home", "home"),
            ("hotel", "temporary"),
            ("temporary", "temporary"),
            ("forward", "forward"),
            ("hold", "hold"),
            ("airport", "hold"),
            ("advise", "tba"),
        ]:
            if mode_kw in lower:
                wf.delivery_mode = mode_id
                updated_fields.append("delivery_mode")
                break
    elif step == 9:
        if any(w in lower for w in ("submit", "confirm", "finish")):
            if not payload.confirmed:
                return {
                    "reply": f"Please confirm: should I submit File **{wf.file_reference}** for **{wf.first_name} {wf.last_name}**?",
                    "requires_confirmation": True,
                    "next_step": None,
                    "workspace": _serialize_workspace(db, wf),
                }
            wf.is_submitted = True
            wf.file_status = "Submitted"
            db.commit()
            return {
                "reply": f"File **{wf.file_reference}** has been submitted!",
                "requires_confirmation": False,
                "next_step": None,
                "workspace": _serialize_workspace(db, wf),
            }

    if any(w in lower for w in ("next", "continue", "proceed")):
        next_step = min(9, step + 1)

    db.add(
        AgentActionLog(
            session_id="workspace-agent",
            user_id=staff.id,
            role=staff.role,
            tool_name="workspace_step_assist",
            arguments_json=json.dumps({"step": step, "updated": updated_fields}),
            result_summary=f"Step {step}: updated {', '.join(updated_fields) or 'guidance'}",
            confirmation_required=False,
        )
    )
    db.commit()
    db.refresh(wf)

    step_questions = {
        1: "What is the case type (Lost or Damaged) and priority for this file?",
        2: "Would you like to add a customer or staff remark before moving to Customer Information?",
        3: "What is the customer's First Name, Last Name, Phone, and Email?",
        4: "What is the PNR, Flight Number, and route (From → To)?",
        5: "What is the Bag Tag (e.g. BT-1001), Colour, Size, and Brand?",
        6: "Which delivery option do they prefer: Home address, Temporary address, Forward to another station, Hold at airport, or To be advised?",
        7: "What interim expense or compensation amount should be recorded?",
        8: "History looks good. Ready to move to Review and Submit?",
        9: "Everything is ready. Say 'Submit' when you want me to ask for final confirmation.",
    }
    reply = (
        (f"Updated {', '.join(updated_fields)} on Step {step}.\n" if updated_fields else "")
        + step_questions.get(next_step or step, "How can I assist on this step?")
    )

    return {
        "reply": reply,
        "requires_confirmation": False,
        "next_step": next_step,
        "workspace": _serialize_workspace(db, wf),
    }
