import json
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from database import get_db
from models import (
    AgentActionLog,
    Airport,
    Bag,
    ClaimOrExpense,
    CustomerRemark,
    DamagedCase,
    Flight,
    FoundBagMatch,
    LostCase,
    Notification,
    Passenger,
    ScanEvent,
)
from services.auth_service import require_staff
from services.tracking_service import advance_bag_simulator_step

router = APIRouter(prefix="/api/staff", tags=["Staff"])


def _build_raw_data(db: Session) -> dict:
    return {
        "airports": [
            {
                "code": a.code,
                "name": a.name,
                "city": a.city,
                "country": a.country,
                "latitude": a.latitude,
                "longitude": a.longitude,
            }
            for a in db.query(Airport).all()
        ],
        "flights": [
            {
                "id": f.id,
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
            for f in db.query(Flight).all()
        ],
        "passengers": [
            {
                "id": p.id,
                "full_name": p.full_name,
                "email": p.email,
                "phone": p.phone,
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
            }
            for p in db.query(Passenger).all()
        ],
        "customer_remarks": [
            {
                "id": r.id,
                "passenger_id": r.passenger_id,
                "author_name": r.author_name,
                "author_role": r.author_role,
                "category": r.category,
                "remark_text": r.remark_text,
                "created_at": r.created_at.isoformat(),
            }
            for r in db.query(CustomerRemark).all()
        ],
        "bags": [
            {
                "id": b.id,
                "passenger_id": b.passenger_id,
                "tag_number": b.tag_number,
                "color": b.color,
                "size": b.size,
                "brand": b.brand,
                "contents_summary": b.contents_summary,
                "estimated_value_usd": b.estimated_value_usd,
                "status": b.status,
                "current_airport_code": b.current_airport_code,
                "destination_airport_code": b.destination_airport_code,
            }
            for b in db.query(Bag).all()
        ],
        "scan_events": [
            {
                "id": s.id,
                "bag_id": s.bag_id,
                "airport_code": s.airport_code,
                "stage": s.stage,
                "scanner_id": s.scanner_id,
                "notes": s.notes,
                "scanned_at": s.scanned_at.isoformat(),
            }
            for s in db.query(ScanEvent).order_by(ScanEvent.id.desc()).limit(200).all()
        ],
        "lost_cases": [
            {
                "id": c.id,
                "case_code": c.case_code,
                "bag_id": c.bag_id,
                "passenger_id": c.passenger_id,
                "status": c.status,
                "last_known_airport": c.last_known_airport,
                "missed_at_airport": c.missed_at_airport,
                "return_option": c.return_option,
                "courier_tracking_id": c.courier_tracking_id,
                "marked_lost_after_21d": c.marked_lost_after_21d,
            }
            for c in db.query(LostCase).all()
        ],
        "damaged_cases": [
            {
                "id": d.id,
                "case_code": d.case_code,
                "bag_id": d.bag_id,
                "passenger_id": d.passenger_id,
                "damage_type": d.damage_type,
                "severity": d.severity,
                "purchase_value_usd": d.purchase_value_usd,
                "recommended_option": d.recommended_option,
                "selected_option": d.selected_option,
                "repair_status": d.repair_status,
                "compensation_usd": d.compensation_usd,
                "compensation_sdr": d.compensation_sdr,
                "approval_status": d.approval_status,
            }
            for d in db.query(DamagedCase).all()
        ],
        "claims_and_expenses": [
            {
                "id": cl.id,
                "case_type": cl.case_type,
                "case_id": cl.case_id,
                "passenger_id": cl.passenger_id,
                "claim_kind": cl.claim_kind,
                "amount_usd": cl.amount_usd,
                "amount_sdr": cl.amount_sdr,
                "receipt_notes": cl.receipt_notes,
                "approval_status": cl.approval_status,
            }
            for cl in db.query(ClaimOrExpense).all()
        ],
        "notifications": [
            {
                "id": n.id,
                "passenger_id": n.passenger_id,
                "channel": n.channel,
                "recipient": n.recipient,
                "subject": n.subject,
                "body": n.body,
                "created_at": n.created_at.isoformat(),
            }
            for n in db.query(Notification).order_by(Notification.id.desc()).limit(100).all()
        ],
        "agent_action_logs": [
            {
                "id": l.id,
                "session_id": l.session_id,
                "user_id": l.user_id,
                "role": l.role,
                "tool_name": l.tool_name,
                "arguments_json": l.arguments_json,
                "result_summary": l.result_summary,
                "created_at": l.created_at.isoformat(),
            }
            for l in db.query(AgentActionLog).order_by(AgentActionLog.id.desc()).limit(100).all()
        ],
    }


@router.get("/raw-data")
def get_raw_data(_staff=Depends(require_staff), db: Session = Depends(get_db)):
    return _build_raw_data(db)


@router.get("/raw-data/download")
def download_raw_data(_staff=Depends(require_staff), db: Session = Depends(get_db)):
    data = _build_raw_data(db)
    return JSONResponse(
        content=data,
        headers={"Content-Disposition": 'attachment; filename="bagtrack-raw-data.json"'},
    )


@router.get("/dashboard")
def staff_dashboard(_staff=Depends(require_staff), db: Session = Depends(get_db)):
    open_lost = (
        db.query(LostCase)
        .filter(LostCase.status.notin_(["Delivered", "Closed"]))
        .order_by(LostCase.id.desc())
        .all()
    )
    delayed_21 = (
        db.query(LostCase)
        .filter(LostCase.marked_lost_after_21d.is_(True))
        .all()
    )
    pending_claims = (
        db.query(ClaimOrExpense)
        .filter(ClaimOrExpense.approval_status == "pending_staff")
        .order_by(ClaimOrExpense.id.desc())
        .all()
    )
    pending_matches = (
        db.query(FoundBagMatch)
        .filter(FoundBagMatch.status == "pending_staff")
        .order_by(FoundBagMatch.match_score.desc())
        .all()
    )
    damaged_cases = db.query(DamagedCase).order_by(DamagedCase.id.desc()).all()
    agent_logs = (
        db.query(AgentActionLog)
        .order_by(AgentActionLog.id.desc())
        .limit(40)
        .all()
    )

    airport_counts = dict(
        db.query(Bag.current_airport_code, func.count(Bag.id))
        .group_by(Bag.current_airport_code)
        .all()
    )
    status_counts = dict(
        db.query(Bag.status, func.count(Bag.id))
        .group_by(Bag.status)
        .all()
    )

    return {
        "kpis": {
            "open_lost_cases": len(open_lost),
            "pending_approvals": len(pending_claims) + len(pending_matches),
            "delayed_over_21_days": len(delayed_21),
            "damaged_cases": len(damaged_cases),
        },
        "charts": {
            "bags_by_airport": {k or "N/A": v for k, v in airport_counts.items()},
            "bags_by_status": status_counts,
        },
        "open_lost_cases": [
            {
                "id": c.id,
                "case_code": c.case_code,
                "bag_tag": c.bag.tag_number if c.bag else None,
                "passenger_name": c.passenger.full_name if c.passenger else None,
                "status": c.status,
                "last_known_airport": c.last_known_airport,
                "marked_lost_after_21d": c.marked_lost_after_21d,
            }
            for c in open_lost
        ],
        "pending_claims": [
            {
                "id": cl.id,
                "case_type": cl.case_type,
                "case_id": cl.case_id,
                "passenger_name": cl.passenger.full_name if cl.passenger else None,
                "claim_kind": cl.claim_kind,
                "amount_usd": cl.amount_usd,
                "amount_sdr": cl.amount_sdr,
                "receipt_notes": cl.receipt_notes,
            }
            for cl in pending_claims
        ],
        "pending_matches": [
            {
                "id": m.id,
                "lost_case_id": m.lost_case_id,
                "case_code": m.lost_case.case_code if m.lost_case else None,
                "found_bag_id": m.found_bag_id,
                "match_score": m.match_score,
                "match_reasons": json.loads(m.match_reasons or "[]"),
                "found_bag_airport": m.found_bag.current_airport_code if m.found_bag else None,
                "found_bag_desc": m.found_bag.contents_summary if m.found_bag else "",
            }
            for m in pending_matches
        ],
        "damaged_cases": [
            {
                "id": d.id,
                "case_code": d.case_code,
                "bag_tag": d.bag.tag_number if d.bag else None,
                "damage_type": d.damage_type,
                "severity": d.severity,
                "recommended_option": d.recommended_option,
                "selected_option": d.selected_option,
                "repair_status": d.repair_status,
                "approval_status": d.approval_status,
            }
            for d in damaged_cases
        ],
        "agent_logs": [
            {
                "id": log.id,
                "session_id": log.session_id,
                "user_id": log.user_id,
                "role": log.role,
                "tool_name": log.tool_name,
                "arguments": json.loads(log.arguments_json or "{}"),
                "result_summary": log.result_summary,
                "confirmation_required": log.confirmation_required,
                "created_at": log.created_at.isoformat(),
            }
            for log in agent_logs
        ],
    }


@router.post("/simulator/step")
def trigger_simulator_step(_staff=Depends(require_staff), db: Session = Depends(get_db)):
    updates = advance_bag_simulator_step(db)
    return {"updated": updates}
