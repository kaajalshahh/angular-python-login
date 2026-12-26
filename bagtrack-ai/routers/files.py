from datetime import date, datetime, timezone
import json
import re
import secrets
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from database import get_db
from models import AgentActionLog, User, WorkspaceFile
from services.airline_catalog import (
    AIRLINE_FLIGHTS,
    COUNTRIES,
    DAMAGE_LOCATIONS,
    DAMAGE_TYPES,
    FILE_TYPE_STEPS,
    JOB_ROLES,
    STATIONS,
)
from services.auth_service import require_staff

router = APIRouter(prefix="/api/files", tags=["Case Files"])

NAME_RE = re.compile(r"^[A-Za-z][A-Za-z\s'\-]{0,58}$")
PHONE_RE = re.compile(r"^\d[\d\s\-]{5,14}\d$")
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
PNR_RE = re.compile(r"^[A-Z0-9]{5,8}$")
FLIGHT_RE = re.compile(r"^[A-Z0-9]{2}-?\d{2,4}$")
BAG_TAG_RE = re.compile(r"^BT-\d{4}$")

COUNTRY_MAP = {c["name"]: c for c in COUNTRIES}


class StationSelectRequest(BaseModel):
    job_role: Literal["Baggage Agent", "Supervisor", "Baggage Room", "Central Tracing"]
    station_code: str = Field(..., min_length=3, max_length=8)
    timeframe_mode: str = Field(default="2h", max_length=32)


class CreateFileRequest(BaseModel):
    file_type: Literal["delivery", "damaged", "missing"]
    station_code: str = Field(default="AMD", min_length=3, max_length=8)
    job_role: str = Field(default="Baggage Agent", max_length=40)
    timeframe_mode: str = Field(default="2h", max_length=32)


class StepPayload(BaseModel):
    data: dict[str, Any] = Field(default_factory=dict)


class RemarkPayload(BaseModel):
    role: Literal["customer", "staff"] = "customer"
    text: str = Field(..., min_length=2, max_length=500)


class FileAgentRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=1000)
    current_step: str = Field(default="file", max_length=24)
    confirmed: bool = False


def _validate_postal(country: str, postal_code: str) -> str | None:
    pc = postal_code.strip().upper()
    if not pc:
        return "Postal code is required."
    c_rule = COUNTRY_MAP.get(country)
    if c_rule:
        if not re.match(c_rule["postal_regex"], pc, re.IGNORECASE):
            return f"Invalid postal code for {country}. Expected: {c_rule['postal_hint']}."
    elif not re.match(r"^[A-Z0-9\-\s]{4,10}$", pc, re.IGNORECASE):
        return "Postal code must be 4-10 characters."
    return None


def _validate_address_dict(prefix: str, addr: dict[str, Any], errors: dict[str, str]) -> None:
    for k, label, max_len in [
        ("flat", "Flat / House number", 80),
        ("society", "Society / Building name", 80),
        ("area", "Area / Street", 100),
        ("city", "City", 60),
        ("state", "State", 60),
        ("country", "Country", 60),
    ]:
        val = str(addr.get(k, "") or "").strip()
        if not val:
            errors[f"{prefix}{k}"] = f"{label} is required."
        elif len(val) > max_len:
            errors[f"{prefix}{k}"] = f"{label} must be under {max_len} characters."
    country = str(addr.get("country", "") or "").strip()
    pc_err = _validate_postal(country, str(addr.get("postal_code", "") or ""))
    if pc_err:
        errors[f"{prefix}postal_code"] = pc_err


def validate_step_data(file_type: str, step_key: str, data: dict[str, Any]) -> dict[str, str]:
    errors: dict[str, str] = {}
    today_str = date.today().isoformat()

    def req(k: str, label: str, max_len: int = 100) -> str:
        val = str(data.get(k, "") or "").strip()
        if not val:
            errors[k] = f"{label} is required."
        elif len(val) > max_len:
            errors[k] = f"{label} must be at most {max_len} characters."
        return val

    if step_key == "file":
        req("file_reference", "File reference", 32)
        req("priority", "Priority", 24)
        ap = req("intake_airport", "Intake airport", 8).upper()
        if ap and len(ap) != 3:
            errors["intake_airport"] = "Use a 3-letter IATA code."
    elif step_key == "customer":
        fn = req("first_name", "First name", 60)
        if fn and not NAME_RE.match(fn):
            errors["first_name"] = "First name must contain letters only."
        mn = str(data.get("middle_name", "") or "").strip()
        if mn and (len(mn) > 60 or not re.match(r"^[A-Za-z.\s'\-]+$", mn)):
            errors["middle_name"] = "Middle name contains invalid characters."
        ln = req("last_name", "Last name", 60)
        if ln and not NAME_RE.match(ln):
            errors["last_name"] = "Last name must contain letters only."
        req("phone_country_code", "Country code", 10)
        ph = req("phone", "Phone number", 20)
        if ph and not PHONE_RE.match(ph):
            errors["phone"] = "Enter 7-16 digits for phone number."
        em = req("email", "Email", 120)
        if em and not EMAIL_RE.match(em):
            errors["email"] = "Enter a valid email address."
    elif step_key == "home_address":
        _validate_address_dict("home_addr.", data.get("home_address") or {}, errors)
    elif step_key == "flight":
        pnr = req("pnr", "PNR", 12).upper()
        if pnr and not PNR_RE.match(pnr):
            errors["pnr"] = "PNR must be 5-8 letters or digits."
        airline = req("airline", "Airline", 80)
        if airline and airline not in AIRLINE_FLIGHTS:
            errors["airline"] = "Select a supported airline."
        fl = req("flight_number", "Flight number", 16).upper()
        if fl and not FLIGHT_RE.match(fl):
            errors["flight_number"] = "Select or enter a valid flight number."
        req("flight_date", "Flight date", 20)
        fr = req("origin_airport", "From airport", 8).upper()
        to = req("destination_airport", "To airport", 8).upper()
        if fr and len(fr) != 3:
            errors["origin_airport"] = "Use 3-letter IATA code."
        if to and len(to) != 3:
            errors["destination_airport"] = "Use 3-letter IATA code."
    elif step_key == "bag":
        tag = req("bag_tag", "Bag tag", 16).upper()
        if tag and not BAG_TAG_RE.match(tag):
            errors["bag_tag"] = "Bag tag must match BT-1234."
        req("bag_color", "Colour", 40)
        req("bag_size", "Size", 32)
        req("bag_brand", "Brand", 64)
        try:
            v = float(data.get("value_usd", 0) or 0)
            if v <= 0 or v > 50000:
                errors["value_usd"] = "Value must be between $1 and $50,000."
        except (TypeError, ValueError):
            errors["value_usd"] = "Value must be numeric."
    elif step_key == "damage":
        items = data.get("damage_items") or []
        if not items:
            errors["damage_items"] = "Add at least one damaged area and type."
        else:
            for idx, it in enumerate(items):
                if it.get("location") not in DAMAGE_LOCATIONS:
                    errors[f"damage.{idx}.location"] = "Invalid damage location."
                if it.get("damage_type") not in DAMAGE_TYPES:
                    errors[f"damage.{idx}.damage_type"] = "Invalid damage type."
    elif step_key == "delivery":
        mode = data.get("delivery_mode", "home")
        dd = data.get("delivery_data") or {}
        if mode == "home":
            _validate_address_dict("home.", dd.get("home") or {}, errors)
        elif mode == "temporary":
            sub = dd.get("temporary") or {}
            ttype = sub.get("temp_type", "Hotel")
            if ttype == "Hotel":
                if not str(sub.get("hotel_name", "") or "").strip():
                    errors["temporary.hotel_name"] = "Hotel name is required."
                sf = str(sub.get("staying_from", "") or "").strip()
                su = str(sub.get("staying_until", "") or "").strip()
                if not sf:
                    errors["temporary.staying_from"] = "Staying from date is required."
                if not su:
                    errors["temporary.staying_until"] = "Staying until date is required."
                if sf and su and su < sf:
                    errors["temporary.staying_until"] = "'Until' date cannot be before 'From' date."
                if not str(sub.get("reservation_name", "") or "").strip():
                    errors["temporary.reservation_name"] = "Name on reservation is required."
            if not str(sub.get("phone", "") or "").strip():
                errors["temporary.phone"] = "Phone is required."
            if not str(sub.get("address", "") or "").strip():
                errors["temporary.address"] = "Address is required."
            if not str(sub.get("city", "") or "").strip():
                errors["temporary.city"] = "City is required."
            if not str(sub.get("state", "") or "").strip():
                errors["temporary.state"] = "State is required."
            pc_err = _validate_postal(str(sub.get("country", "") or ""), str(sub.get("postal_code", "") or ""))
            if pc_err:
                errors["temporary.postal_code"] = pc_err
            if not str(sub.get("country", "") or "").strip():
                errors["temporary.country"] = "Country is required."
        elif mode == "forward":
            sub = dd.get("forward") or {}
            if len(str(sub.get("station", "") or "").strip()) != 3:
                errors["forward.station"] = "Use 3-letter station IATA code."
            fl = str(sub.get("flight_number", "") or "").strip().upper()
            if not fl or not FLIGHT_RE.match(fl):
                errors["forward.flight_number"] = "Valid flight number is required."
            dt = str(sub.get("date", "") or "").strip()
            if not dt or dt < today_str:
                errors["forward.date"] = "Forwarding date cannot be in the past."
        elif mode == "hold":
            sub = dd.get("hold") or {}
            if len(str(sub.get("airport", "") or "").strip()) != 3:
                errors["hold.airport"] = "Use 3-letter airport IATA code."
            cd = str(sub.get("collection_date", "") or "").strip()
            if not cd or cd < today_str:
                errors["hold.collection_date"] = "Collection date cannot be in the past."
            if not str(sub.get("collection_time", "") or "").strip():
                errors["hold.collection_time"] = "Collection time is required."
            if not str(sub.get("collector_name", "") or "").strip():
                errors["hold.collector_name"] = "Collector name is required."
            if not str(sub.get("phone", "") or "").strip():
                errors["hold.phone"] = "Collector phone is required."
        elif mode == "tba":
            sub = dd.get("tba") or {}
            fd = str(sub.get("follow_up_date", "") or "").strip()
            if not fd or fd < today_str:
                errors["tba.follow_up_date"] = "Follow-up date cannot be in the past."
            if not str(sub.get("note", "") or "").strip():
                errors["tba.note"] = "Follow-up note is required."
        else:
            errors["delivery_mode"] = "Invalid delivery option."
    return errors


def _append_history(wf: WorkspaceFile, action: str, detail: str, actor: str) -> None:
    hist = json.loads(wf.history_json or "[]")
    hist.insert(0, {
        "action": action,
        "detail": detail,
        "actor": actor,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })
    wf.history_json = json.dumps(hist[:50])


def _apply_step_fields(wf: WorkspaceFile, step_key: str, data: dict[str, Any]) -> None:
    if isinstance(data.get("type_specific"), dict):
        ts = json.loads(wf.type_specific_json or "{}")
        ts.update(data["type_specific"])
        wf.type_specific_json = json.dumps(ts)
    if step_key == "file":
        if data.get("file_reference"):
            wf.file_reference = str(data["file_reference"]).strip()[:32]
        if data.get("priority"):
            wf.priority = str(data["priority"])[:24]
        if data.get("intake_airport"):
            wf.intake_airport = str(data["intake_airport"]).strip().upper()[:8]
        if "montreal_deadline" in data:
            wf.montreal_deadline = str(data["montreal_deadline"])[:20]
    elif step_key == "customer":
        wf.first_name = str(data.get("first_name", wf.first_name) or "").strip()[:60]
        wf.middle_name = str(data.get("middle_name", wf.middle_name) or "").strip()[:60]
        wf.last_name = str(data.get("last_name", wf.last_name) or "").strip()[:60]
        wf.phone_country_code = str(data.get("phone_country_code", wf.phone_country_code) or "+91").strip()[:10]
        wf.phone = str(data.get("phone", wf.phone) or "").strip()[:40]
        wf.email = str(data.get("email", wf.email) or "").strip()[:255]
    elif step_key == "home_address":
        wf.home_address_json = json.dumps(data.get("home_address") or {})
    elif step_key == "flight":
        wf.pnr = str(data.get("pnr", wf.pnr) or "").strip().upper()[:16]
        wf.airline = str(data.get("airline", wf.airline) or "").strip()[:80]
        wf.flight_number = str(data.get("flight_number", wf.flight_number) or "").strip().upper()[:20]
        wf.flight_date = str(data.get("flight_date", wf.flight_date) or "").strip()[:20]
        wf.origin_airport = str(data.get("origin_airport", wf.origin_airport) or "").strip().upper()[:8]
        wf.destination_airport = str(data.get("destination_airport", wf.destination_airport) or "").strip().upper()[:8]
        wf.transit_airport = str(data.get("transit_airport", wf.transit_airport) or "").strip().upper()[:8]
        wf.seat_number = str(data.get("seat_number", wf.seat_number) or "").strip().upper()[:10]
    elif step_key == "bag":
        wf.bag_count = int(data.get("bag_count", wf.bag_count) or 1)
        wf.bag_tag = str(data.get("bag_tag", wf.bag_tag) or "").strip().upper()[:32]
        wf.bag_type = str(data.get("bag_type", wf.bag_type) or "")[:40]
        wf.bag_color = str(data.get("bag_color", wf.bag_color) or "").strip()[:40]
        wf.bag_size = str(data.get("bag_size", wf.bag_size) or "")[:32]
        wf.bag_brand = str(data.get("bag_brand", wf.bag_brand) or "").strip()[:64]
        wf.weight_kg = float(data.get("weight_kg", wf.weight_kg) or 18.0)
        wf.contents = str(data.get("contents", wf.contents) or "")[:500]
        wf.value_usd = float(data.get("value_usd", wf.value_usd) or 400.0)
        wf.date_received = str(data.get("date_received", wf.date_received) or "")[:20]
    elif step_key == "damage":
        wf.damage_items_json = json.dumps(data.get("damage_items") or [])
        if "date_received" in data:
            wf.date_received = str(data.get("date_received") or "")[:20]
        if "value_usd" in data and data.get("value_usd") not in (None, ""):
            wf.value_usd = float(data.get("value_usd") or 0)
    elif step_key == "delivery":
        wf.delivery_mode = str(data.get("delivery_mode", wf.delivery_mode) or "home")
        existing = json.loads(wf.delivery_data_json or "{}")
        existing.update(data.get("delivery_data") or {})
        wf.delivery_data_json = json.dumps(existing)
        wf.delivery_instructions = str(data.get("delivery_instructions", wf.delivery_instructions) or "")[:300]


def _serialize_file(wf: WorkspaceFile) -> dict:
    full_name = " ".join(p for p in [wf.first_name, wf.middle_name, wf.last_name] if p).strip() or "Unassigned"
    return {
        "id": wf.id,
        "file_reference": wf.file_reference,
        "file_type": wf.file_type,
        "steps": FILE_TYPE_STEPS.get(wf.file_type, FILE_TYPE_STEPS["missing"]),
        "station_code": wf.station_code,
        "job_role": wf.job_role,
        "timeframe_mode": wf.timeframe_mode,
        "case_type": wf.case_type,
        "file_status": wf.file_status,
        "priority": wf.priority,
        "intake_airport": wf.intake_airport,
        "montreal_deadline": wf.montreal_deadline,
        "is_submitted": wf.is_submitted,
        "is_closed": wf.is_closed,
        "first_name": wf.first_name,
        "middle_name": wf.middle_name,
        "last_name": wf.last_name,
        "customer_full_name": full_name,
        "phone_country_code": wf.phone_country_code,
        "phone": wf.phone,
        "email": wf.email,
        "home_address": json.loads(wf.home_address_json or "{}"),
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
        "damage_items": json.loads(wf.damage_items_json or "[]"),
        "delivery_mode": wf.delivery_mode,
        "delivery_data": json.loads(wf.delivery_data_json or "{}"),
        "delivery_instructions": wf.delivery_instructions,
        "remarks": json.loads(wf.remarks_json or "[]"),
        "history": json.loads(wf.history_json or "[]"),
        "type_specific": json.loads(wf.type_specific_json or "{}"),
        "visited_steps": json.loads(wf.visited_steps_json or "[]"),
        "step_status": json.loads(wf.step_status_json or "{}"),
        "updated_at": wf.updated_at.isoformat(),
    }


@router.get("/catalog")
def get_catalog(_staff: User = Depends(require_staff)):
    return {
        "job_roles": JOB_ROLES,
        "stations": STATIONS,
        "airline_flights": AIRLINE_FLIGHTS,
        "countries": COUNTRIES,
        "damage_locations": DAMAGE_LOCATIONS,
        "damage_types": DAMAGE_TYPES,
        "file_type_steps": FILE_TYPE_STEPS,
    }


@router.post("/station")
def save_station_context(
    payload: StationSelectRequest,
    response: Response,
    _staff: User = Depends(require_staff),
):
    ctx = json.dumps({
        "job_role": payload.job_role,
        "station_code": payload.station_code.upper(),
        "timeframe_mode": payload.timeframe_mode,
    })
    response.set_cookie(key="bagbeacon_station", value=ctx, httponly=False, samesite="lax", max_age=28800)
    return {"saved": True, "station_code": payload.station_code.upper(), "job_role": payload.job_role, "timeframe_mode": payload.timeframe_mode}


@router.get("")
def list_files(
    q: str = Query(default="", max_length=100),
    file_type: str = Query(default=""),
    _staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    query = db.query(WorkspaceFile).filter(WorkspaceFile.is_deleted.is_(False))
    if file_type.strip():
        query = query.filter(WorkspaceFile.file_type == file_type.strip())
    if q.strip():
        term = f"%{q.strip()}%"
        query = query.filter(
            or_(
                WorkspaceFile.file_reference.ilike(term),
                WorkspaceFile.first_name.ilike(term),
                WorkspaceFile.last_name.ilike(term),
                WorkspaceFile.pnr.ilike(term),
                WorkspaceFile.bag_tag.ilike(term),
            )
        )
    rows = query.order_by(WorkspaceFile.updated_at.desc()).all()
    return [_serialize_file(r) for r in rows]


@router.post("", status_code=201)
def create_file(
    payload: CreateFileRequest,
    staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    prefix = {"missing": "BB-MIS", "damaged": "BB-DMG", "delivery": "BB-DEL"}[payload.file_type]
    ref = f"{prefix}-{secrets.randbelow(9000) + 1000}"
    case_lbl = {"missing": "Missing", "damaged": "Damaged", "delivery": "Delivery"}[payload.file_type]
    wf = WorkspaceFile(
        file_reference=ref,
        file_type=payload.file_type,
        station_code=payload.station_code.upper(),
        job_role=payload.job_role,
        timeframe_mode=payload.timeframe_mode,
        case_type=case_lbl,
        issue_type=case_lbl,
        intake_airport=payload.station_code.upper(),
        flight_date=date.today().isoformat(),
        visited_steps_json=json.dumps(["file"]),
        step_status_json=json.dumps({"file": "valid"}),
    )
    _append_history(wf, "Created", f"Opened {case_lbl} file {ref} at {wf.station_code}", staff.full_name)
    db.add(wf)
    db.commit()
    db.refresh(wf)
    return _serialize_file(wf)


@router.get("/{file_id}")
def get_file(file_id: int, _staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    wf = db.query(WorkspaceFile).filter(WorkspaceFile.id == file_id, WorkspaceFile.is_deleted.is_(False)).first()
    if not wf:
        raise HTTPException(status_code=404, detail="Case file not found.")
    return _serialize_file(wf)


@router.put("/{file_id}/draft/{step_key}")
def save_draft(
    file_id: int,
    step_key: str,
    payload: StepPayload,
    _staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    wf = db.query(WorkspaceFile).filter(WorkspaceFile.id == file_id, WorkspaceFile.is_deleted.is_(False)).first()
    if not wf:
        raise HTTPException(status_code=404, detail="Case file not found.")
    _apply_step_fields(wf, step_key, payload.data)
    wf.updated_at = datetime.now(timezone.utc)
    db.commit()
    return {"draft_saved": True}


@router.put("/{file_id}/step/{step_key}")
def save_step(
    file_id: int,
    step_key: str,
    payload: StepPayload,
    staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    wf = db.query(WorkspaceFile).filter(WorkspaceFile.id == file_id, WorkspaceFile.is_deleted.is_(False)).first()
    if not wf:
        raise HTTPException(status_code=404, detail="Case file not found.")

    visited = json.loads(wf.visited_steps_json or "[]")
    if step_key not in visited:
        visited.append(step_key)
    wf.visited_steps_json = json.dumps(visited)

    errors = validate_step_data(wf.file_type, step_key, payload.data)
    statuses = json.loads(wf.step_status_json or "{}")

    if errors:
        statuses[step_key] = "error"
        wf.step_status_json = json.dumps(statuses)
        db.commit()
        raise HTTPException(status_code=422, detail={"message": "Please fix the highlighted fields.", "errors": errors})

    _apply_step_fields(wf, step_key, payload.data)
    statuses[step_key] = "valid"
    wf.step_status_json = json.dumps(statuses)
    wf.updated_at = datetime.now(timezone.utc)
    _append_history(wf, "Updated", f"Saved {step_key} step", staff.full_name)
    db.commit()
    db.refresh(wf)
    return _serialize_file(wf)


@router.post("/{file_id}/remarks")
def add_remark(
    file_id: int,
    payload: RemarkPayload,
    staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    wf = db.query(WorkspaceFile).filter(WorkspaceFile.id == file_id, WorkspaceFile.is_deleted.is_(False)).first()
    if not wf:
        raise HTTPException(status_code=404, detail="Case file not found.")
    remarks = json.loads(wf.remarks_json or "[]")
    remarks.insert(0, {
        "author": staff.full_name if payload.role == "staff" else f"{wf.first_name} {wf.last_name}".strip() or "Customer",
        "role": payload.role,
        "text": payload.text.strip(),
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    wf.remarks_json = json.dumps(remarks)
    statuses = json.loads(wf.step_status_json or "{}")
    statuses["remarks"] = "valid"
    wf.step_status_json = json.dumps(statuses)
    _append_history(wf, "Remark", f"Added {payload.role} remark", staff.full_name)
    db.commit()
    db.refresh(wf)
    return _serialize_file(wf)


@router.post("/{file_id}/submit")
def submit_file(file_id: int, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    wf = db.query(WorkspaceFile).filter(WorkspaceFile.id == file_id, WorkspaceFile.is_deleted.is_(False)).first()
    if not wf:
        raise HTTPException(status_code=404, detail="Case file not found.")
    wf.is_submitted = True
    wf.file_status = "Filed"
    _append_history(wf, "Filed", f"Stamped Filed by {staff.full_name}", staff.full_name)
    db.commit()
    db.refresh(wf)
    return _serialize_file(wf)


@router.delete("/{file_id}")
def soft_delete_file(file_id: int, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    wf = db.query(WorkspaceFile).filter(WorkspaceFile.id == file_id, WorkspaceFile.is_deleted.is_(False)).first()
    if not wf:
        raise HTTPException(status_code=404, detail="Case file not found.")
    wf.is_deleted = True
    wf.deleted_at = datetime.now(timezone.utc)
    wf.file_status = "Deleted"
    _append_history(wf, "Soft Deleted", f"Archived by {staff.full_name}", staff.full_name)
    db.commit()
    return {"deleted": True, "id": file_id}


@router.post("/{file_id}/agent")
def file_flight_agent(
    file_id: int,
    payload: FileAgentRequest,
    staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    wf = db.query(WorkspaceFile).filter(WorkspaceFile.id == file_id, WorkspaceFile.is_deleted.is_(False)).first()
    if not wf:
        raise HTTPException(status_code=404, detail="Case file not found.")

    msg = payload.message.strip()
    lower = msg.lower()
    step = payload.current_step

    # Confirmation gate for save, update, or delete
    if any(w in lower for w in ("save", "update", "delete", "submit", "file it")):
        if not payload.confirmed:
            action_word = "delete" if "delete" in lower else ("submit" if "submit" in lower else "save")
            return {
                "reply": f"Please confirm: should I {action_word} File **{wf.file_reference}**?",
                "requires_confirmation": True,
                "pending_action": action_word,
                "file": _serialize_file(wf),
            }
        if "delete" in lower:
            wf.is_deleted = True
            wf.deleted_at = datetime.now(timezone.utc)
            wf.file_status = "Deleted"
            db.commit()
            return {"reply": f"File **{wf.file_reference}** soft-deleted.", "requires_confirmation": False, "file": _serialize_file(wf)}
        if "submit" in lower:
            wf.is_submitted = True
            wf.file_status = "Filed"
            db.commit()
            return {"reply": f"File **{wf.file_reference}** stamped **Filed**!", "requires_confirmation": False, "file": _serialize_file(wf)}

    # Extract fields for the current page without guessing
    updated: list[str] = []
    if step == "customer":
        em = re.search(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}", msg)
        if em:
            wf.email = em.group(0).lower()
            updated.append("email")
        ph = re.search(r"\b(\d[\d\s\-]{6,14}\d)\b", msg)
        if ph:
            wf.phone = ph.group(1).strip()
            updated.append("phone")
        nm = re.search(r"(?:name is|customer)\s+([A-Za-z]+)(?:\s+([A-Za-z.]+))?\s+([A-Za-z]+)", msg, re.IGNORECASE)
        if nm:
            wf.first_name = nm.group(1).title()
            wf.middle_name = nm.group(2) or ""
            wf.last_name = nm.group(3).title()
            updated.extend(["first_name", "last_name"])
    elif step == "flight":
        pnr = re.search(r"\b([A-Z]{2}\d{4})\b", msg, re.IGNORECASE)
        if pnr:
            wf.pnr = pnr.group(1).upper()
            updated.append("pnr")
        for al, fls in AIRLINE_FLIGHTS.items():
            if al.lower() in lower:
                wf.airline = al
                updated.append("airline")
            for fnum in fls:
                if fnum.lower() in lower:
                    wf.flight_number = fnum
                    updated.append("flight_number")
    elif step == "bag":
        tag = re.search(r"\b(BT-\d{4})\b", msg, re.IGNORECASE)
        if tag:
            wf.bag_tag = tag.group(1).upper()
            updated.append("bag_tag")
        for col in ("Navy", "Black", "Red", "Silver", "Olive", "Burgundy"):
            if re.search(rf"\b{col}\b", msg, re.IGNORECASE):
                wf.bag_color = col
                updated.append("bag_color")
                break
        for br in ("Samsonite", "Tumi", "American Tourister", "Rimowa", "Delsey", "VIP"):
            if re.search(rf"\b{br}\b", msg, re.IGNORECASE):
                wf.bag_brand = br
                updated.append("bag_brand")
                break

    db.add(
        AgentActionLog(
            session_id=f"file-{wf.id}",
            user_id=staff.id,
            role=staff.role,
            tool_name="flight_agent_step",
            arguments_json=json.dumps({"step": step, "updated": updated}),
            result_summary=f"Updated {', '.join(updated) or 'prompted next question'}",
            confirmation_required=False,
        )
    )
    db.commit()
    db.refresh(wf)

    prompts = {
        "file": "What priority (Low, Normal, High, Urgent) and intake airport should be set?",
        "customer": "What is the passenger's First name, Last name, Phone, and Email?",
        "home_address": "What is the passenger's flat, society, area, city, state, postal code, and country?",
        "flight": "Which airline, flight number, and PNR is the passenger travelling on?",
        "bag": "What is the bag tag (e.g. BT-1001), colour, size, and brand?",
        "damage": "Which area is damaged (Top, Bottom, Front, Back, Left to right, Right to left) and what type (Wheel, Handle, Zip, Lock, Shell, Strap, Torn fabric)?",
        "delivery": "Which delivery option should we select (Home, Hotel/Temporary, Forward, Hold at airport, or To be advised)?",
        "remarks": "Any customer or staff remarks to add before stamping Filed?",
    }
    reply = (f"Filled {', '.join(updated)} on **{step}**.\n" if updated else "") + prompts.get(step, "How can I assist?")
    return {"reply": reply, "requires_confirmation": False, "file": _serialize_file(wf)}
