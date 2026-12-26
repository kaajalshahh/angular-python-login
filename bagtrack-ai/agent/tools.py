from datetime import datetime, timedelta, timezone
import json
import secrets
from sqlalchemy.orm import Session

from config import get_settings
from models import (
    AgentActionLog,
    Bag,
    ClaimOrExpense,
    CustomerRemark,
    DamagedCase,
    LostCase,
    Passenger,
    ScanEvent,
    User,
)
from services.courier_service import book_courier_delivery
from services.damage_service import recommend_damage_resolution
from services.matching_service import compute_match_score
from services.montreal_service import cap_at_montreal_limit, check_damage_window
from services.notification_service import send_notification as dispatch_notification
from services.tracking_service import get_bag_tracking_payload, get_return_options as build_return_options


def _log_action(
    db: Session,
    session_id: str,
    user: User,
    tool_name: str,
    arguments: dict,
    result_summary: str,
    confirmation_required: bool = False,
) -> None:
    db.add(
        AgentActionLog(
            session_id=session_id,
            user_id=user.id,
            role=user.role,
            tool_name=tool_name,
            arguments_json=json.dumps(arguments, default=str),
            result_summary=result_summary[:500],
            confirmation_required=confirmation_required,
        )
    )
    db.commit()


def _resolve_passenger(db: Session, user: User, passenger_id: int | None = None) -> Passenger | None:
    if user.role == "staff" and passenger_id is not None:
        return db.query(Passenger).filter(Passenger.id == passenger_id).first()
    return db.query(Passenger).filter(Passenger.user_id == user.id).first()


def tool_get_passenger(db: Session, user: User, session_id: str, passenger_id: int | None = None) -> dict:
    p = _resolve_passenger(db, user, passenger_id)
    if not p:
        res = {"error": "Passenger profile not found or access denied."}
        _log_action(db, session_id, user, "get_passenger", {"passenger_id": passenger_id}, "Not found / denied")
        return res

    res = {
        "id": p.id,
        "full_name": p.full_name,
        "email": p.email,
        "phone": p.phone,
        "pnr": p.pnr,
        "flight_number": p.flight_number,
        "route": f"{p.origin_airport} -> {p.transfer_airport or ''} -> {p.destination_airport}",
        "cabin_class": p.cabin_class,
        "seat_number": p.seat_number,
        "frequent_flyer_tier": p.frequent_flyer_tier,
        "delivery_address": p.delivery_address,
        "bag_tags": [b.tag_number for b in p.bags if b.tag_number],
        "remarks": p.remarks,
    }
    _log_action(db, session_id, user, "get_passenger", {"passenger_id": p.id}, f"Fetched {p.full_name} ({p.pnr})")
    return res


def tool_track_bag(db: Session, user: User, session_id: str, bag_tag: str) -> dict:
    tag = bag_tag.strip().upper()
    bag = db.query(Bag).filter(Bag.tag_number == tag).first()
    if not bag:
        res = {"error": f"No bag found with tag {tag}."}
        _log_action(db, session_id, user, "track_bag", {"bag_tag": tag}, res["error"])
        return res

    if user.role != "staff":
        p = _resolve_passenger(db, user)
        if not p or bag.passenger_id != p.id:
            res = {"error": "Access denied: passengers can only track their own bags."}
            _log_action(db, session_id, user, "track_bag", {"bag_tag": tag}, "Access denied")
            return res

    payload = get_bag_tracking_payload(db, bag)
    last_scan = payload.get("last_scan")
    summary = (
        f"{tag} at {last_scan['airport_code']} ({last_scan['stage']})"
        if last_scan
        else f"{tag} has no scan events"
    )
    _log_action(db, session_id, user, "track_bag", {"bag_tag": tag}, summary)
    return payload


def tool_search_found_bags(
    db: Session,
    user: User,
    session_id: str,
    color: str = "",
    brand: str = "",
    size: str = "",
    description: str = "",
) -> dict:
    dummy = Bag(
        color=color or "Unknown",
        brand=brand or "Unknown",
        size=size or "Medium",
        contents_summary=description,
    )
    found_bags = db.query(Bag).filter(Bag.status == "found_unmatched").all()
    candidates = []
    for fb in found_bags:
        score, reasons = compute_match_score(dummy, fb)
        if score >= 25.0:
            candidates.append({
                "found_bag_id": fb.id,
                "airport": fb.current_airport_code,
                "color": fb.color,
                "brand": fb.brand,
                "size": fb.size,
                "description": fb.contents_summary,
                "match_score": score,
                "reasons": reasons,
                "note": "Airline staff must confirm this match.",
            })
    candidates.sort(key=lambda x: x["match_score"], reverse=True)
    _log_action(
        db,
        session_id,
        user,
        "search_found_bags",
        {"color": color, "brand": brand, "size": size},
        f"Found {len(candidates)} candidate(s)",
    )
    return {"matches": candidates}


def tool_create_case(
    db: Session,
    user: User,
    session_id: str,
    bag_tag: str | None = None,
    color: str = "Black",
    brand: str = "Samsonite",
    size: str = "Medium",
    contents_summary: str = "",
    airport_code: str = "AMD",
) -> dict:
    p = _resolve_passenger(db, user)
    if not p:
        return {"error": "Passenger profile not found."}

    now = datetime.now(timezone.utc)
    settings = get_settings()
    tag = bag_tag.strip().upper() if bag_tag else None
    bag = db.query(Bag).filter(Bag.tag_number == tag).first() if tag else None

    if bag and bag.passenger_id != p.id and user.role != "staff":
        return {"error": "That bag tag belongs to another passenger."}

    if not bag:
        bag = Bag(
            passenger_id=p.id,
            tag_number=tag,
            color=color,
            brand=brand,
            size=size,
            contents_summary=contents_summary,
            status="lost",
            current_airport_code=airport_code.upper(),
            destination_airport_code=p.destination_airport,
        )
        db.add(bag)
        db.flush()
        db.add(
            ScanEvent(
                bag_id=bag.id,
                airport_code=airport_code.upper(),
                stage="check-in",
                scanner_id=f"{airport_code.upper()}-AGT-01",
                notes="Logged via SkyCare Baggage Agent",
                scanned_at=now,
            )
        )
    else:
        bag.status = "lost"

    case_code = f"BT-LOST-{secrets.randbelow(9000) + 1000}"
    lc = LostCase(
        case_code=case_code,
        bag_id=bag.id,
        passenger_id=p.id,
        status="Searching",
        last_known_airport=bag.current_airport_code,
        missed_at_airport=bag.current_airport_code,
        montreal_deadline_at=now + timedelta(days=settings.DELAY_CLAIM_WINDOW_DAYS),
    )
    db.add(lc)
    db.commit()
    db.refresh(lc)
    _log_action(db, session_id, user, "create_case", {"bag_tag": tag, "color": color}, f"Created {case_code}")
    return {
        "case_code": lc.case_code,
        "status": lc.status,
        "last_known_airport": lc.last_known_airport,
        "montreal_deadline_at": lc.montreal_deadline_at.isoformat(),
    }


def tool_get_return_options(db: Session, user: User, session_id: str, case_code: str | None = None) -> dict:
    p = _resolve_passenger(db, user)
    query = db.query(LostCase)
    if case_code:
        query = query.filter(LostCase.case_code == case_code.strip().upper())
    elif p:
        query = query.filter(LostCase.passenger_id == p.id)

    lc = query.order_by(LostCase.id.desc()).first()
    if not lc:
        return {"error": "No lost luggage case found."}
    if user.role != "staff" and p and lc.passenger_id != p.id:
        return {"error": "Access denied."}

    options = build_return_options(lc)
    _log_action(db, session_id, user, "get_return_options", {"case_code": lc.case_code}, f"Returned {len(options)} options")
    return {"case_code": lc.case_code, "options": options}


def tool_book_courier(
    db: Session,
    user: User,
    session_id: str,
    case_code: str | None = None,
    delivery_address: str | None = None,
    confirmed: bool = False,
) -> dict:
    p = _resolve_passenger(db, user)
    query = db.query(LostCase)
    if case_code:
        query = query.filter(LostCase.case_code == case_code.strip().upper())
    elif p:
        query = query.filter(LostCase.passenger_id == p.id)

    lc = query.order_by(LostCase.id.desc()).first()
    if not lc:
        return {"error": "No lost luggage case found to book courier for."}
    if user.role != "staff" and p and lc.passenger_id != p.id:
        return {"error": "Access denied."}

    target_addr = delivery_address or lc.passenger.delivery_address
    if not confirmed:
        _log_action(
            db,
            session_id,
            user,
            "book_courier",
            {"case_code": lc.case_code, "delivery_address": target_addr},
            "Awaiting passenger confirmation",
            confirmation_required=True,
        )
        return {
            "requires_confirmation": True,
            "message": (
                f"Please confirm: should I book complimentary courier delivery for case {lc.case_code} "
                f"to '{target_addr}' (ETA 18-24 hours, $0 cost)?"
            ),
        }

    booking = book_courier_delivery(lc.bag.tag_number or lc.case_code, target_addr)
    lc.return_option = "courier"
    lc.courier_tracking_id = booking["tracking_id"]
    lc.estimated_cost_usd = booking["cost_usd"]
    lc.estimated_eta = booking["eta"]
    lc.status = "In Transit"
    db.commit()
    _log_action(
        db,
        session_id,
        user,
        "book_courier",
        {"case_code": lc.case_code, "delivery_address": target_addr},
        f"Booked {booking['tracking_id']}",
    )
    return booking


def tool_create_repair_ticket(
    db: Session,
    user: User,
    session_id: str,
    bag_tag: str,
    damage_type: str = "wheel",
    severity: str = "minor",
    purchase_value_usd: float = 450.0,
    confirmed: bool = False,
) -> dict:
    p = _resolve_passenger(db, user)
    bag = db.query(Bag).filter(Bag.tag_number == bag_tag.strip().upper()).first()
    if not bag:
        return {"error": f"Bag {bag_tag} not found."}
    if user.role != "staff" and (not p or bag.passenger_id != p.id):
        return {"error": "Access denied."}

    if not confirmed:
        _log_action(
            db,
            session_id,
            user,
            "create_repair_ticket",
            {"bag_tag": bag_tag, "damage_type": damage_type},
            "Awaiting passenger confirmation",
            confirmation_required=True,
        )
        return {
            "requires_confirmation": True,
            "message": (
                f"Please confirm: should I create a free partner-shop repair ticket (with doorstep pickup & drop) "
                f"for bag {bag.tag_number} ({severity} {damage_type} damage)?"
            ),
        }

    now = datetime.now(timezone.utc)
    _, deadline = check_damage_window(now)
    case_code = f"BT-DMG-{secrets.randbelow(9000) + 1000}"
    dc = DamagedCase(
        case_code=case_code,
        bag_id=bag.id,
        passenger_id=bag.passenger_id,
        damage_type=damage_type,
        severity=severity,
        purchase_value_usd=purchase_value_usd,
        photos_json=json.dumps(["/static/img/sample-damage.svg"]),
        description="Repair ticket created via SkyCare Baggage Agent",
        recommended_option="repair",
        selected_option="repair",
        repair_status="Picked Up",
        approval_status="approved",
        received_bag_at=now,
        montreal_deadline_at=deadline,
        within_montreal_window=True,
    )
    bag.status = "damaged"
    db.add(dc)
    db.commit()
    _log_action(db, session_id, user, "create_repair_ticket", {"bag_tag": bag_tag}, f"Created {case_code}")
    return {
        "case_code": case_code,
        "repair_status": "Picked Up",
        "selected_option": "repair",
        "montreal_deadline_at": deadline.isoformat(),
    }


def tool_estimate_compensation(
    db: Session,
    user: User,
    session_id: str,
    damage_type: str = "shell",
    severity: str = "moderate",
    purchase_value_usd: float = 500.0,
) -> dict:
    rec = recommend_damage_resolution(damage_type, severity, purchase_value_usd)
    settings = get_settings()
    rec["montreal_limit_sdr"] = settings.MONTREAL_LIABILITY_SDR
    rec["montreal_limit_usd"] = settings.max_liability_usd
    rec["staff_approval_required"] = True
    _log_action(
        db,
        session_id,
        user,
        "estimate_compensation",
        {"damage_type": damage_type, "severity": severity, "purchase_value_usd": purchase_value_usd},
        f"Recommended {rec['recommended_option']} (${rec['estimated_compensation_usd']})",
    )
    return rec


def tool_send_notification(
    db: Session,
    user: User,
    session_id: str,
    channel: str = "email",
    subject: str = "SkyCare Baggage Update",
    body: str = "Your baggage status has been updated.",
) -> dict:
    p = _resolve_passenger(db, user)
    if not p:
        return {"error": "Passenger profile not found."}
    notif = dispatch_notification(db, p, channel, subject, body)
    db.commit()
    _log_action(db, session_id, user, "send_notification", {"channel": channel, "subject": subject}, f"Sent to {notif.recipient}")
    return {"status": "sent", "channel": channel, "recipient": notif.recipient, "subject": subject}


def tool_escalate_to_staff(
    db: Session,
    user: User,
    session_id: str,
    reason: str = "Passenger requested human baggage specialist review.",
) -> dict:
    p = _resolve_passenger(db, user)
    if p:
        db.add(
            CustomerRemark(
                passenger_id=p.id,
                author_name=user.full_name,
                author_role=user.role,
                category="Escalation",
                remark_text=f"[AI Escalation] {reason}",
            )
        )
        db.commit()
    _log_action(db, session_id, user, "escalate_to_staff", {"reason": reason}, "Escalated to airline staff queue")
    return {
        "escalated": True,
        "queue": "Airline Staff Priority Desk",
        "reason": reason,
        "message": "Your request has been logged for airline staff review.",
    }
