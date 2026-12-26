from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from database import get_db
from models import (
    ClaimOrExpense,
    CustomerRemark,
    DamagedCase,
    Flight,
    LostCase,
    Passenger,
    User,
)
from schemas.all import PassengerUpdateRequest, RemarkCreateRequest
from services.auth_service import get_current_user, require_staff
from services.notification_service import send_notification

router = APIRouter(prefix="/api/passengers", tags=["Passengers"])


def _serialize_flight(f: Flight | None) -> dict | None:
    if not f:
        return None
    return {
        "flight_number": f.flight_number,
        "airline": f.airline,
        "origin_code": f.origin_code,
        "transfer_code": f.transfer_code,
        "destination_code": f.destination_code,
        "aircraft": f.aircraft,
        "terminal": f.terminal,
        "gate": f.gate,
        "baggage_belt": f.baggage_belt,
        "scheduled_departure": f.scheduled_departure.isoformat(),
        "scheduled_arrival": f.scheduled_arrival.isoformat(),
        "status": f.status,
    }


def _serialize_passenger(p: Passenger, db: Session | None = None) -> dict:
    flight_info = None
    if db is not None:
        flight = db.query(Flight).filter(Flight.flight_number == p.flight_number).first()
        flight_info = _serialize_flight(flight)

    return {
        "id": p.id,
        "user_id": p.user_id,
        "full_name": p.full_name,
        "phone": p.phone,
        "email": p.email,
        "passport_or_id": p.passport_or_id,
        "nationality": p.nationality,
        "date_of_birth": p.date_of_birth,
        "frequent_flyer_tier": p.frequent_flyer_tier,
        "frequent_flyer_number": p.frequent_flyer_number,
        "emergency_contact": p.emergency_contact,
        "preferred_language": p.preferred_language,
        "delivery_address": p.delivery_address,
        "pnr": p.pnr,
        "flight_number": p.flight_number,
        "origin_airport": p.origin_airport,
        "transfer_airport": p.transfer_airport,
        "destination_airport": p.destination_airport,
        "cabin_class": p.cabin_class,
        "seat_number": p.seat_number,
        "booking_status": p.booking_status,
        "remarks": p.remarks,
        "flight_details": flight_info,
        "remark_entries": [
            {
                "id": r.id,
                "author_name": r.author_name,
                "author_role": r.author_role,
                "category": r.category,
                "remark_text": r.remark_text,
                "created_at": r.created_at.isoformat(),
            }
            for r in p.remark_entries
        ],
        "bag_tags": [b.tag_number for b in p.bags if b.tag_number],
        "bags": [
            {
                "id": b.id,
                "tag_number": b.tag_number,
                "color": b.color,
                "size": b.size,
                "brand": b.brand,
                "estimated_value_usd": b.estimated_value_usd,
                "status": b.status,
                "current_airport_code": b.current_airport_code,
                "destination_airport_code": b.destination_airport_code,
            }
            for b in p.bags
        ],
    }


@router.get("/flights/all")
def list_flights(db: Session = Depends(get_db)):
    flights = db.query(Flight).order_by(Flight.flight_number.asc()).all()
    return [_serialize_flight(f) for f in flights]


@router.get("/sidebar-summary")
def get_sidebar_summary(
    passenger_id: int | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    top_users = db.query(Passenger).order_by(Passenger.id.asc()).limit(5).all()
    if user.role == "staff":
        active = (
            db.query(Passenger).filter(Passenger.id == passenger_id).first()
            if passenger_id
            else (top_users[0] if top_users else None)
        )
    else:
        active = db.query(Passenger).filter(Passenger.user_id == user.id).first()

    if not active:
        return {"users": [], "active": None}

    lost_cases = db.query(LostCase).filter(LostCase.passenger_id == active.id).all()
    damaged_cases = db.query(DamagedCase).filter(DamagedCase.passenger_id == active.id).all()
    data = _serialize_passenger(active, db)
    data["files"] = [
        *[
            {
                "case_code": c.case_code,
                "type": "Lost Bag",
                "status": c.status,
                "airport": c.last_known_airport,
                "deadline": c.montreal_deadline_at.isoformat() if c.montreal_deadline_at else None,
            }
            for c in lost_cases
        ],
        *[
            {
                "case_code": d.case_code,
                "type": f"Damaged ({d.damage_type})",
                "status": d.approval_status,
                "airport": active.destination_airport,
                "deadline": d.montreal_deadline_at.isoformat(),
            }
            for d in damaged_cases
        ],
    ]

    users_list = (
        [
            {
                "id": u.id,
                "full_name": u.full_name,
                "pnr": u.pnr,
                "flight_number": u.flight_number,
                "tier": u.frequent_flyer_tier,
            }
            for u in top_users
        ]
        if user.role == "staff"
        else [
            {
                "id": active.id,
                "full_name": active.full_name,
                "pnr": active.pnr,
                "flight_number": active.flight_number,
                "tier": active.frequent_flyer_tier,
            }
        ]
    )
    return {"users": users_list[:5], "active": data}


@router.post("/enquiry")
def create_customer_enquiry(
    payload: RemarkCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    p = db.query(Passenger).filter(Passenger.user_id == user.id).first()
    if not p and user.role == "staff":
        p = db.query(Passenger).order_by(Passenger.id.asc()).first()
    if not p:
        raise HTTPException(status_code=404, detail="Passenger profile not found.")

    remark = CustomerRemark(
        passenger_id=p.id,
        author_name=user.full_name,
        author_role=user.role,
        category=payload.category,
        remark_text=f"[Enquiry] {payload.remark_text.strip()}",
    )
    db.add(remark)
    send_notification(
        db,
        p,
        "in_app",
        f"Customer Help Enquiry ({payload.category})",
        payload.remark_text.strip(),
    )
    db.commit()
    db.refresh(remark)
    return {
        "id": remark.id,
        "category": remark.category,
        "remark_text": remark.remark_text,
        "created_at": remark.created_at.isoformat(),
    }


@router.get("/me")
def get_my_profile(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    passenger = db.query(Passenger).filter(Passenger.user_id == user.id).first()
    if not passenger:
        raise HTTPException(status_code=404, detail="Passenger profile not found.")
    return _serialize_passenger(passenger, db)


@router.put("/me")
def update_my_profile(
    payload: PassengerUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    passenger = db.query(Passenger).filter(Passenger.user_id == user.id).first()
    if not passenger:
        raise HTTPException(status_code=404, detail="Passenger profile not found.")

    for field, value in payload.model_dump(exclude_none=True).items():
        setattr(passenger, field, value)
    db.commit()
    db.refresh(passenger)
    return _serialize_passenger(passenger, db)


@router.get("")
def list_passengers(
    q: str = Query(default="", max_length=100),
    limit: int = Query(default=5, ge=1, le=50),
    _staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    query = db.query(Passenger)
    if q.strip():
        term = f"%{q.strip()}%"
        query = query.filter(
            or_(
                Passenger.full_name.ilike(term),
                Passenger.email.ilike(term),
                Passenger.pnr.ilike(term),
                Passenger.flight_number.ilike(term),
                Passenger.phone.ilike(term),
                Passenger.passport_or_id.ilike(term),
                Passenger.frequent_flyer_number.ilike(term),
            )
        )
    passengers = query.order_by(Passenger.id.asc()).limit(limit).all()
    return [_serialize_passenger(p, db) for p in passengers]


@router.get("/{passenger_id}")
def get_passenger_detail(
    passenger_id: int,
    _staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    p = db.query(Passenger).filter(Passenger.id == passenger_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Passenger not found.")

    lost_cases = db.query(LostCase).filter(LostCase.passenger_id == p.id).all()
    damaged_cases = db.query(DamagedCase).filter(DamagedCase.passenger_id == p.id).all()
    claims = db.query(ClaimOrExpense).filter(ClaimOrExpense.passenger_id == p.id).all()

    data = _serialize_passenger(p, db)
    data["lost_cases"] = [
        {"id": c.id, "case_code": c.case_code, "status": c.status, "last_known_airport": c.last_known_airport}
        for c in lost_cases
    ]
    data["damaged_cases"] = [
        {"id": c.id, "case_code": c.case_code, "damage_type": c.damage_type, "approval_status": c.approval_status}
        for c in damaged_cases
    ]
    data["claims"] = [
        {"id": cl.id, "claim_kind": cl.claim_kind, "amount_usd": cl.amount_usd, "approval_status": cl.approval_status}
        for cl in claims
    ]
    return data


@router.put("/{passenger_id}")
def staff_update_passenger(
    passenger_id: int,
    payload: PassengerUpdateRequest,
    _staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    p = db.query(Passenger).filter(Passenger.id == passenger_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Passenger not found.")

    for field, value in payload.model_dump(exclude_none=True).items():
        setattr(p, field, value)
    db.commit()
    db.refresh(p)
    return _serialize_passenger(p, db)


@router.post("/{passenger_id}/remarks")
def add_passenger_remark(
    passenger_id: int,
    payload: RemarkCreateRequest,
    staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    p = db.query(Passenger).filter(Passenger.id == passenger_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Passenger not found.")

    remark = CustomerRemark(
        passenger_id=p.id,
        author_name=staff.full_name,
        author_role=staff.role,
        category=payload.category,
        remark_text=payload.remark_text.strip(),
    )
    db.add(remark)
    db.commit()
    db.refresh(remark)
    return {
        "id": remark.id,
        "author_name": remark.author_name,
        "author_role": remark.author_role,
        "category": remark.category,
        "remark_text": remark.remark_text,
        "created_at": remark.created_at.isoformat(),
    }
