from datetime import datetime, timedelta, timezone
import json
import secrets
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from config import get_settings
from database import get_db
from models import (
    Bag,
    ClaimOrExpense,
    DamagedCase,
    FoundBagMatch,
    LostCase,
    Passenger,
    ScanEvent,
    User,
)
from schemas.all import (
    ApprovalDecisionRequest,
    DamagedCaseCreateRequest,
    LostCaseCreateRequest,
    RepairStatusUpdateRequest,
    ReturnOptionSelectRequest,
)
from services.auth_service import get_current_user, require_staff
from services.courier_service import book_courier_delivery
from services.damage_service import recommend_damage_resolution
from services.matching_service import find_and_store_matches
from services.montreal_service import (
    cap_at_montreal_limit,
    check_damage_window,
    check_delay_window,
)
from services.notification_service import send_notification
from services.tracking_service import get_bag_tracking_payload, get_return_options

router = APIRouter(prefix="/api/cases", tags=["Cases"])


def _get_passenger_for_user(db: Session, user: User) -> Passenger:
    p = db.query(Passenger).filter(Passenger.user_id == user.id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Passenger profile not found.")
    return p


def _serialize_lost_case(lc: LostCase) -> dict:
    bag = lc.bag
    return {
        "id": lc.id,
        "case_code": lc.case_code,
        "status": lc.status,
        "bag_id": lc.bag_id,
        "bag_tag": bag.tag_number if bag else None,
        "bag_color": bag.color if bag else None,
        "bag_brand": bag.brand if bag else None,
        "bag_size": bag.size if bag else None,
        "passenger_id": lc.passenger_id,
        "passenger_name": lc.passenger.full_name if lc.passenger else None,
        "last_known_airport": lc.last_known_airport,
        "missed_at_airport": lc.missed_at_airport,
        "return_option": lc.return_option,
        "courier_tracking_id": lc.courier_tracking_id,
        "estimated_cost_usd": lc.estimated_cost_usd,
        "estimated_eta": lc.estimated_eta,
        "marked_lost_after_21d": lc.marked_lost_after_21d,
        "montreal_deadline_at": lc.montreal_deadline_at.isoformat() if lc.montreal_deadline_at else None,
        "created_at": lc.created_at.isoformat(),
        "return_options": get_return_options(lc),
        "matches": [
            {
                "id": m.id,
                "found_bag_id": m.found_bag_id,
                "match_score": m.match_score,
                "match_reasons": json.loads(m.match_reasons or "[]"),
                "status": m.status,
                "found_bag_airport": m.found_bag.current_airport_code if m.found_bag else None,
                "found_bag_description": m.found_bag.contents_summary if m.found_bag else "",
            }
            for m in lc.matches
        ],
    }


def _serialize_damaged_case(dc: DamagedCase) -> dict:
    return {
        "id": dc.id,
        "case_code": dc.case_code,
        "bag_id": dc.bag_id,
        "bag_tag": dc.bag.tag_number if dc.bag else None,
        "passenger_id": dc.passenger_id,
        "passenger_name": dc.passenger.full_name if dc.passenger else None,
        "damage_type": dc.damage_type,
        "severity": dc.severity,
        "purchase_value_usd": dc.purchase_value_usd,
        "photos": json.loads(dc.photos_json or "[]"),
        "description": dc.description,
        "recommended_option": dc.recommended_option,
        "selected_option": dc.selected_option,
        "repair_status": dc.repair_status,
        "compensation_usd": dc.compensation_usd,
        "compensation_sdr": dc.compensation_sdr,
        "approval_status": dc.approval_status,
        "received_bag_at": dc.received_bag_at.isoformat(),
        "montreal_deadline_at": dc.montreal_deadline_at.isoformat(),
        "within_montreal_window": dc.within_montreal_window,
        "created_at": dc.created_at.isoformat(),
    }


@router.get("/lost")
def list_lost_cases(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.role == "staff":
        cases = db.query(LostCase).order_by(LostCase.id.desc()).all()
    else:
        p = _get_passenger_for_user(db, user)
        cases = db.query(LostCase).filter(LostCase.passenger_id == p.id).order_by(LostCase.id.desc()).all()
    return [_serialize_lost_case(c) for c in cases]


@router.post("/lost", status_code=status.HTTP_201_CREATED)
def report_lost_bag(
    payload: LostCaseCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    p = _get_passenger_for_user(db, user)
    settings = get_settings()
    now = datetime.now(timezone.utc)
    tag = payload.bag_tag.strip().upper() if payload.bag_tag else None

    bag = None
    if tag:
        bag = db.query(Bag).filter(Bag.tag_number == tag).first()
        if bag and bag.passenger_id != p.id and user.role != "staff":
            raise HTTPException(status_code=403, detail="This bag tag belongs to another passenger.")

    if bag is None:
        bag = Bag(
            passenger_id=p.id,
            tag_number=tag,
            color=payload.color.strip(),
            size=payload.size,
            brand=payload.brand.strip(),
            contents_summary=payload.contents_summary.strip(),
            photo_url=payload.photo_url or "/static/img/sample-bag.svg",
            estimated_value_usd=payload.estimated_value_usd,
            status="lost",
            current_airport_code=payload.missed_or_last_airport.upper(),
            destination_airport_code="LHR",
        )
        db.add(bag)
        db.flush()
        db.add(
            ScanEvent(
                bag_id=bag.id,
                airport_code=payload.missed_or_last_airport.upper(),
                stage="check-in",
                scanner_id=f"{payload.missed_or_last_airport.upper()}-CHK-01",
                notes="Initial scan recorded on lost bag report",
                scanned_at=now - timedelta(hours=3),
            )
        )
    else:
        bag.status = "lost"

    tracking = get_bag_tracking_payload(db, bag)
    last_scan = tracking["last_scan"]
    last_ap = last_scan["airport_code"] if last_scan else payload.missed_or_last_airport.upper()
    missed_ap = tracking["missed_at_airport"] or last_ap

    case_code = f"BT-LOST-{secrets.randbelow(9000) + 1000}"
    lc = LostCase(
        case_code=case_code,
        bag_id=bag.id,
        passenger_id=p.id,
        status="Located" if tag and last_scan else "Searching",
        last_known_airport=last_ap,
        missed_at_airport=missed_ap,
        montreal_deadline_at=now + timedelta(days=settings.DELAY_CLAIM_WINDOW_DAYS),
    )
    db.add(lc)
    db.flush()

    if not tag or lc.status == "Searching":
        find_and_store_matches(db, lc)

    send_notification(
        db,
        p,
        "email",
        f"SkyCare Baggage: Lost Luggage Case {case_code} Opened",
        f"Last known airport: {last_ap}. Track live updates in SkyCare Baggage.",
    )
    db.commit()
    db.refresh(lc)
    return _serialize_lost_case(lc)


@router.post("/lost/{case_id}/return-option")
def choose_return_option(
    case_id: int,
    payload: ReturnOptionSelectRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    lc = db.query(LostCase).filter(LostCase.id == case_id).first()
    if not lc:
        raise HTTPException(status_code=404, detail="Lost case not found.")

    if user.role != "staff":
        p = _get_passenger_for_user(db, user)
        if lc.passenger_id != p.id:
            raise HTTPException(status_code=403, detail="Access denied.")
    else:
        p = lc.passenger

    lc.return_option = payload.option
    lc.updated_at = datetime.now(timezone.utc)

    if payload.option == "courier":
        addr = payload.delivery_address or p.delivery_address
        tag = lc.bag.tag_number or lc.case_code
        booking = book_courier_delivery(tag, addr)
        lc.courier_tracking_id = booking["tracking_id"]
        lc.estimated_cost_usd = booking["cost_usd"]
        lc.estimated_eta = booking["eta"]
        lc.status = "In Transit"
        send_notification(
            db,
            p,
            "sms",
            f"Courier Scheduled ({lc.case_code})",
            f"Courier tracking {booking['tracking_id']} to {addr}. ETA: {booking['eta']}.",
        )
    elif payload.option == "next_flight":
        lc.courier_tracking_id = f"FLT-EXP-{lc.bag.tag_number or lc.case_code}"
        lc.estimated_eta = "4-8 hours"
        lc.status = "In Transit"
    elif payload.option == "airport_pickup":
        lc.courier_tracking_id = f"DESK-{lc.last_known_airport or 'HUB'}"
        lc.estimated_eta = "Ready at baggage counter"
        lc.status = "Located"
    elif payload.option == "interim_expense":
        amt = payload.expense_amount_usd or 120.0
        capped_usd, capped_sdr, _ = cap_at_montreal_limit(amt)
        db.add(
            ClaimOrExpense(
                case_type="lost",
                case_id=lc.id,
                passenger_id=p.id,
                claim_kind="interim_expense",
                amount_usd=capped_usd,
                amount_sdr=capped_sdr,
                receipt_notes=payload.receipt_notes or "Interim essential items claim",
                approval_status="pending_staff",
            )
        )
        lc.estimated_cost_usd = capped_usd
    elif payload.option == "lost_compensation":
        _, deadline = check_delay_window(lc.received_bag_at, lc.created_at)
        if not lc.marked_lost_after_21d and datetime.now(timezone.utc) <= deadline:
            raise HTTPException(
                status_code=400,
                detail="21-day delay threshold has not elapsed yet.",
            )
        lc.marked_lost_after_21d = True
        capped_usd, capped_sdr, _ = cap_at_montreal_limit(lc.bag.estimated_value_usd)
        db.add(
            ClaimOrExpense(
                case_type="lost",
                case_id=lc.id,
                passenger_id=p.id,
                claim_kind="lost_compensation",
                amount_usd=capped_usd,
                amount_sdr=capped_sdr,
                receipt_notes="Unfound after 21 days — Montreal Convention lost bag claim",
                approval_status="pending_staff",
            )
        )
        lc.status = "Closed"

    db.commit()
    db.refresh(lc)
    return _serialize_lost_case(lc)


@router.post("/lost/{case_id}/confirm-match/{match_id}")
def confirm_found_match(
    case_id: int,
    match_id: int,
    payload: ApprovalDecisionRequest,
    staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    lc = db.query(LostCase).filter(LostCase.id == case_id).first()
    match = (
        db.query(FoundBagMatch)
        .filter(FoundBagMatch.id == match_id, FoundBagMatch.lost_case_id == case_id)
        .first()
    )
    if not lc or not match:
        raise HTTPException(status_code=404, detail="Case or match not found.")

    match.status = payload.decision
    match.reviewed_by_user_id = staff.id
    match.reviewed_at = datetime.now(timezone.utc)

    if payload.decision == "approved":
        match.status = "confirmed"
        lc.status = "Located"
        lc.last_known_airport = match.found_bag.current_airport_code
        match.found_bag.status = "located"
        send_notification(
            db,
            lc.passenger,
            "email",
            f"SkyCare Baggage: Match Confirmed for {lc.case_code}",
            f"Staff confirmed your bag at {lc.last_known_airport}. Select a return option.",
        )

    db.commit()
    db.refresh(lc)
    return _serialize_lost_case(lc)


@router.get("/damaged")
def list_damaged_cases(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.role == "staff":
        cases = db.query(DamagedCase).order_by(DamagedCase.id.desc()).all()
    else:
        p = _get_passenger_for_user(db, user)
        cases = db.query(DamagedCase).filter(DamagedCase.passenger_id == p.id).order_by(DamagedCase.id.desc()).all()
    return [_serialize_damaged_case(c) for c in cases]


@router.post("/damaged", status_code=status.HTTP_201_CREATED)
def report_damaged_bag(
    payload: DamagedCaseCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    p = _get_passenger_for_user(db, user)
    bag = db.query(Bag).filter(Bag.tag_number == payload.bag_tag.strip().upper()).first()
    if not bag:
        raise HTTPException(status_code=404, detail=f"Bag '{payload.bag_tag}' not found.")
    if bag.passenger_id != p.id and user.role != "staff":
        raise HTTPException(status_code=403, detail="This bag belongs to another passenger.")

    received_at = payload.received_bag_at or datetime.now(timezone.utc)
    within_window, deadline = check_damage_window(received_at)
    if not within_window:
        raise HTTPException(
            status_code=400,
            detail=(
                "Montreal Convention 7-day damage claim window has expired "
                f"(deadline was {deadline.date().isoformat()})."
            ),
        )

    rec = recommend_damage_resolution(
        payload.damage_type,
        payload.severity,
        payload.purchase_value_usd,
    )
    selected = payload.selected_option or rec["recommended_option"]
    comp_usd, comp_sdr, _ = cap_at_montreal_limit(
        payload.purchase_value_usd if selected in ("cash", "replacement", "voucher") else 0.0
    )

    case_code = f"BT-DMG-{secrets.randbelow(9000) + 1000}"
    dc = DamagedCase(
        case_code=case_code,
        bag_id=bag.id,
        passenger_id=p.id,
        damage_type=payload.damage_type,
        severity=payload.severity,
        purchase_value_usd=payload.purchase_value_usd,
        photos_json=json.dumps(payload.photos or ["/static/img/sample-damage.svg"]),
        description=payload.description,
        recommended_option=rec["recommended_option"],
        selected_option=selected,
        repair_status="Picked Up" if selected == "repair" else None,
        compensation_usd=comp_usd,
        compensation_sdr=comp_sdr,
        approval_status="approved" if selected == "repair" else "pending_staff",
        received_bag_at=received_at,
        montreal_deadline_at=deadline,
        within_montreal_window=within_window,
    )
    bag.status = "damaged"
    db.add(dc)
    db.flush()

    if selected in ("cash", "replacement", "voucher"):
        claim_kind = {
            "cash": "damage_compensation",
            "replacement": "replacement",
            "voucher": "voucher",
        }[selected]
        db.add(
            ClaimOrExpense(
                case_type="damaged",
                case_id=dc.id,
                passenger_id=p.id,
                claim_kind=claim_kind,
                amount_usd=comp_usd,
                amount_sdr=comp_sdr,
                receipt_notes=f"{payload.severity} {payload.damage_type} damage ({selected})",
                approval_status="pending_staff",
            )
        )

    send_notification(
        db,
        p,
        "email",
        f"SkyCare Baggage: Damage Case {case_code} Logged",
        f"Recommended: {rec['recommended_option']}. Selected: {selected}.",
    )
    db.commit()
    db.refresh(dc)
    result = _serialize_damaged_case(dc)
    result["recommendation_details"] = rec
    return result


@router.patch("/damaged/{case_id}/repair-status")
def update_repair_status(
    case_id: int,
    payload: RepairStatusUpdateRequest,
    _staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    dc = db.query(DamagedCase).filter(DamagedCase.id == case_id).first()
    if not dc:
        raise HTTPException(status_code=404, detail="Damaged case not found.")
    dc.repair_status = payload.repair_status
    db.commit()
    db.refresh(dc)
    return _serialize_damaged_case(dc)


@router.post("/claims/{claim_id}/decision")
def decide_claim(
    claim_id: int,
    payload: ApprovalDecisionRequest,
    staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    claim = db.query(ClaimOrExpense).filter(ClaimOrExpense.id == claim_id).first()
    if not claim:
        raise HTTPException(status_code=404, detail="Claim not found.")

    claim.approval_status = payload.decision
    claim.approved_by_user_id = staff.id

    if claim.case_type == "damaged":
        dc = db.query(DamagedCase).filter(DamagedCase.id == claim.case_id).first()
        if dc:
            dc.approval_status = payload.decision
            dc.approved_by_user_id = staff.id

    send_notification(
        db,
        claim.passenger,
        "email",
        f"SkyCare Baggage: Claim #{claim.id} {payload.decision.title()}",
        f"Your {claim.claim_kind} request (${claim.amount_usd:.2f}) was {payload.decision}.",
    )
    db.commit()
    return {"id": claim.id, "approval_status": claim.approval_status}
