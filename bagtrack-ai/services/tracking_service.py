from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session

from models import Airport, Bag, LostCase, ScanEvent

SIMULATOR_HUBS = ["AMD", "DEL", "BOM", "DXB", "LHR"]
STAGE_SEQUENCE = ["check-in", "security", "loaded", "transfer", "unloaded", "belt"]


def get_bag_tracking_payload(db: Session, bag: Bag) -> dict:
    scans = (
        db.query(ScanEvent)
        .filter(ScanEvent.bag_id == bag.id)
        .order_by(ScanEvent.scanned_at.asc(), ScanEvent.id.asc())
        .all()
    )
    airports = {a.code: a for a in db.query(Airport).all()}
    last_scan = scans[-1] if scans else None

    missed_at = None
    if last_scan and bag.destination_airport_code and last_scan.airport_code != bag.destination_airport_code:
        if last_scan.stage in ("transfer", "security", "check-in", "unloaded"):
            missed_at = last_scan.airport_code

    timeline = []
    for s in scans:
        ap = airports.get(s.airport_code)
        timeline.append({
            "id": s.id,
            "airport_code": s.airport_code,
            "airport_name": ap.name if ap else s.airport_code,
            "city": ap.city if ap else "",
            "latitude": ap.latitude if ap else 0.0,
            "longitude": ap.longitude if ap else 0.0,
            "stage": s.stage,
            "scanner_id": s.scanner_id,
            "notes": s.notes,
            "scanned_at": s.scanned_at.isoformat(),
        })

    cur_ap = airports.get(bag.current_airport_code) if bag.current_airport_code else None
    dest_ap = airports.get(bag.destination_airport_code) if bag.destination_airport_code else None

    return {
        "bag_id": bag.id,
        "tag_number": bag.tag_number,
        "color": bag.color,
        "size": bag.size,
        "brand": bag.brand,
        "status": bag.status,
        "current_airport": {
            "code": cur_ap.code,
            "name": cur_ap.name,
            "city": cur_ap.city,
            "latitude": cur_ap.latitude,
            "longitude": cur_ap.longitude,
        } if cur_ap else None,
        "destination_airport": {
            "code": dest_ap.code,
            "name": dest_ap.name,
            "city": dest_ap.city,
            "latitude": dest_ap.latitude,
            "longitude": dest_ap.longitude,
        } if dest_ap else None,
        "last_scan": timeline[-1] if timeline else None,
        "missed_at_airport": missed_at,
        "expected_arrival_at": bag.expected_arrival_at.isoformat() if bag.expected_arrival_at else None,
        "timeline": timeline,
    }


def get_return_options(lost_case: LostCase) -> list[dict]:
    bag = lost_case.bag
    tag = bag.tag_number if bag and bag.tag_number else lost_case.case_code
    is_over_21 = lost_case.marked_lost_after_21d

    options = [
        {
            "id": "courier",
            "title": "Courier to Home or Hotel",
            "cost_usd": 0.0,
            "eta": "18-24 hours",
            "tracking": lost_case.courier_tracking_id or f"CR-READY-{tag}",
            "description": "Complimentary doorstep courier delivery once located.",
        },
        {
            "id": "next_flight",
            "title": "Next Available Flight (Airport Collect)",
            "cost_usd": 0.0,
            "eta": "4-8 hours",
            "tracking": f"FLT-EXP-{tag}",
            "description": "Priority rush tag on the next departing flight; collect at destination baggage desk.",
        },
        {
            "id": "airport_pickup",
            "title": "Airport Pickup Counter",
            "cost_usd": 0.0,
            "eta": "Immediate once at hub",
            "tracking": f"DESK-{lost_case.last_known_airport or 'HUB'}-{tag}",
            "description": "Hold at airport baggage counter with valid boarding pass & ID.",
        },
        {
            "id": "interim_expense",
            "title": "Interim Expense Claim (Essentials)",
            "cost_usd": 0.0,
            "eta": "Reimbursed in 3-5 business days",
            "tracking": f"EXP-{lost_case.case_code}",
            "description": "Claim essential toiletries/clothing receipts while waiting (up to $150/day, staff approval).",
        },
    ]
    if is_over_21:
        options.append({
            "id": "lost_compensation",
            "title": "21-Day Lost Bag Compensation (Montreal Convention)",
            "cost_usd": 0.0,
            "eta": "5-7 business days after staff approval",
            "tracking": f"COMP-{lost_case.case_code}",
            "description": "Bag unfound after 21 days — eligible for full loss claim up to 1,519 SDR.",
        })
    return options


def advance_bag_simulator_step(db: Session) -> list[dict]:
    """Move in-transit/lost bags one hop forward across AMD, DEL, BOM, DXB, LHR."""
    now = datetime.now(timezone.utc)
    active_bags = (
        db.query(Bag)
        .filter(Bag.status.in_(["in_transit", "lost"]))
        .limit(8)
        .all()
    )
    updates: list[dict] = []

    for bag in active_bags:
        cur = bag.current_airport_code or "AMD"
        dest = bag.destination_airport_code or "LHR"

        if cur != dest:
            cur_idx = SIMULATOR_HUBS.index(cur) if cur in SIMULATOR_HUBS else 0
            dest_idx = SIMULATOR_HUBS.index(dest) if dest in SIMULATOR_HUBS else len(SIMULATOR_HUBS) - 1
            step = 1 if dest_idx > cur_idx else -1
            next_ap = SIMULATOR_HUBS[cur_idx + step]
            stage = "unloaded" if next_ap == dest else "transfer"
        else:
            next_ap = dest
            stage = "belt"

        bag.current_airport_code = next_ap
        bag.expected_arrival_at = now + timedelta(hours=2)
        if next_ap == dest and stage == "belt":
            bag.status = "delivered"

        scan = ScanEvent(
            bag_id=bag.id,
            airport_code=next_ap,
            stage=stage,
            scanner_id=f"{next_ap}-SIM-01",
            notes=f"Live simulator scan at {next_ap} ({stage})",
            scanned_at=now,
        )
        db.add(scan)

        # Sync open lost cases for this bag
        open_cases = (
            db.query(LostCase)
            .filter(LostCase.bag_id == bag.id, LostCase.status.in_(["Reported", "Searching", "Located", "In Transit"]))
            .all()
        )
        for lc in open_cases:
            lc.last_known_airport = next_ap
            lc.updated_at = now
            if bag.status == "delivered":
                lc.status = "Delivered"
                lc.received_bag_at = now
            elif next_ap == dest:
                lc.status = "Located"
            elif lc.status in ("Reported", "Searching"):
                lc.status = "In Transit"

        updates.append({
            "bag_id": bag.id,
            "tag_number": bag.tag_number,
            "airport_code": next_ap,
            "stage": stage,
            "status": bag.status,
            "scanned_at": now.isoformat(),
        })

    db.commit()
    return updates
