import json
from datetime import datetime, timedelta, timezone

import bcrypt

from config import get_settings
from database import Base, SessionLocal, engine
from models import (
    Airport,
    AgentActionLog,
    Bag,
    ClaimOrExpense,
    CustomerRemark,
    DamagedCase,
    Enquiry,
    Flight,
    FoundBagMatch,
    LostCase,
    Notification,
    Passenger,
    ScanEvent,
    User,
    WorkspaceFile,
)


def _hash_pw(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


AIRPORTS = [
    ("AMD", "Sardar Vallabhbhai Patel International Airport", "Ahmedabad", "India", 23.0772, 72.6347),
    ("DEL", "Indira Gandhi International Airport", "Delhi", "India", 28.5562, 77.1000),
    ("BOM", "Chhatrapati Shivaji Maharaj International Airport", "Mumbai", "India", 19.0896, 72.8656),
    ("DXB", "Dubai International Airport", "Dubai", "UAE", 25.2532, 55.3657),
    ("LHR", "Heathrow Airport", "London", "United Kingdom", 51.4700, -0.4543),
]

PASSENGER_NAMES = [
    "Aarav Patel", "Priya Sharma", "Rohan Mehta", "Ananya Iyer", "Vikram Singh",
    "Neha Kulkarni", "Kabir Verma", "Meera Nair", "Siddharth Joshi", "Kavya Reddy",
    "Arjun Malhotra", "Ishita Bose", "Devansh Shah", "Riya Kapoor", "Aditya Rao",
    "Sneha Deshmukh", "Karan Bhatia", "Pooja Menon", "Nikhil Agarwal", "Tara Chatterjee",
]

COLORS = ["Black", "Navy", "Silver", "Red", "Olive", "Burgundy"]
SIZES = ["Cabin", "Medium", "Large", "Oversized"]
BAG_TYPES = ["Hard-shell Spinner", "Soft-shell Duffel", "Business Carry-on", "Trunk Case"]
BRANDS = ["Samsonite", "Tumi", "American Tourister", "Rimowa", "Delsey", "VIP"]
TIERS = ["Gold", "Platinum", "Silver", "Blue"]
CABINS = ["Business", "Economy", "Premium Economy", "Economy", "First"]
NATIONALITIES = ["Indian", "British", "Indian", "UAE", "Indian"]
LANGUAGES = ["English", "Hindi", "Gujarati", "English", "Marathi"]
CONTACT_METHODS = ["Email", "SMS", "WhatsApp", "Phone"]

FLIGHT_SPECS = [
    ("AI-101", "Air India", "AMD", "DEL", "LHR", "Boeing 787-9 Dreamliner", "T2", "A04", "Belt 3", "Arrived"),
    ("AI-131", "Air India", "BOM", "DXB", "LHR", "Airbus A350-900", "T2", "B18", "Belt 6", "Delayed"),
    ("EK-501", "Emirates", "BOM", "DXB", "LHR", "Boeing 777-300ER", "T3", "C11", "Belt 2", "On Time"),
    ("BA-198", "British Airways", "DEL", "DXB", "LHR", "Boeing 787-8", "T3", "D07", "Belt 5", "Arrived"),
    ("6E-142", "IndiGo", "AMD", "BOM", "DXB", "Airbus A321neo", "T1", "G09", "Belt 1", "On Time"),
    ("EK-541", "Emirates", "AMD", "DXB", "LHR", "Boeing 777-300ER", "T3", "B22", "Belt 4", "In Flight"),
    ("BA-142", "British Airways", "DEL", "BOM", "LHR", "Airbus A350-1000", "T5", "A19", "Belt 8", "On Time"),
    ("AI-111", "Air India", "DEL", "DXB", "LHR", "Boeing 777-200LR", "T3", "C02", "Belt 7", "Delayed"),
]


def seed_database(reset: bool = False) -> dict[str, int]:
    if reset:
        Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    settings = get_settings()
    now = datetime.now(timezone.utc)

    try:
        if db.query(Airport).count() > 0:
            return {
                "airports": db.query(Airport).count(),
                "flights": db.query(Flight).count(),
                "passengers": db.query(Passenger).count(),
                "bags": db.query(Bag).count(),
                "lost_cases": db.query(LostCase).count(),
                "damaged_cases": db.query(DamagedCase).count(),
            }

        for code, name, city, country, lat, lon in AIRPORTS:
            db.add(Airport(code=code, name=name, city=city, country=country, latitude=lat, longitude=lon))

        for idx, (fnum, airline, orig, xfer, dest, aircraft, term, gate, belt, fstat) in enumerate(FLIGHT_SPECS):
            db.add(
                Flight(
                    flight_number=fnum,
                    airline=airline,
                    origin_code=orig,
                    transfer_code=xfer,
                    destination_code=dest,
                    aircraft=aircraft,
                    terminal=term,
                    gate=gate,
                    baggage_belt=belt,
                    scheduled_departure=now - timedelta(hours=14 - idx),
                    scheduled_arrival=now - timedelta(hours=2 - idx),
                    status=fstat,
                )
            )
        db.flush()

        demo_pw_hash = _hash_pw("Demo1234!")
        staff_pw_hash = _hash_pw("Staff1234!")

        staff_users = [
            User(email="staff@bagtrack.ai", password_hash=staff_pw_hash, role="staff", full_name="Maya Kapoor (Ops Lead)"),
            User(email="agent@bagtrack.ai", password_hash=staff_pw_hash, role="staff", full_name="Zain Khan (Baggage Desk)"),
            User(email="admin@bagbeacon.app", password_hash=_hash_pw("Admin1234!"), role="admin", full_name="System Database Admin"),
        ]
        db.add_all(staff_users)
        db.flush()

        passengers: list[Passenger] = []
        for idx, full_name in enumerate(PASSENGER_NAMES, start=1):
            email = "passenger@bagtrack.ai" if idx == 1 else f"passenger{idx}@bagtrack.ai"
            user = User(email=email, password_hash=demo_pw_hash, role="passenger", full_name=full_name)
            db.add(user)
            db.flush()

            fspec = FLIGHT_SPECS[(idx - 1) % len(FLIGHT_SPECS)]
            fnum, airline, origin, transfer, dest, *_ = fspec
            tier = TIERS[(idx - 1) % len(TIERS)]
            cabin = CABINS[(idx - 1) % len(CABINS)]
            remark_text = (
                "Fragile camera equipment inside checked luggage; prefer evening home delivery."
                if idx == 1
                else f"{tier} tier traveler on {fnum} ({origin}->{transfer}->{dest})."
            )

            passenger = Passenger(
                user_id=user.id,
                full_name=full_name,
                phone=f"+91-98250{10000 + idx}",
                alternate_phone=f"+91-97110{20000 + idx}",
                email=email,
                passport_or_id=f"P{8000000 + idx}",
                nationality=NATIONALITIES[(idx - 1) % len(NATIONALITIES)],
                date_of_birth=f"19{85 + (idx % 14):02d}-{(idx % 12) + 1:02d}-{(idx % 27) + 1:02d}",
                frequent_flyer_tier=tier,
                frequent_flyer_number=f"BT-FF-{20000 + idx}",
                emergency_contact=f"Rel. {full_name.split()[0]} (+91-98111{10000 + idx})",
                preferred_language=LANGUAGES[(idx - 1) % len(LANGUAGES)],
                preferred_contact_method=CONTACT_METHODS[(idx - 1) % len(CONTACT_METHODS)],
                delivery_address=f"{10 + idx} MG Road, {origin} Sector {idx}, India",
                pnr=f"BT{1000 + idx}",
                airline=airline,
                flight_number=fnum,
                flight_date=now.strftime("%Y-%m-%d"),
                origin_airport=origin,
                transfer_airport=transfer,
                destination_airport=dest,
                cabin_class=cabin,
                seat_number=f"{10 + idx}{'ABCDEF'[idx % 6]}",
                booking_status="Delayed" if idx in (1, 3, 4, 5) else "Arrived",
                remarks=remark_text,
            )
            db.add(passenger)
            passengers.append(passenger)

        db.flush()

        for idx, p in enumerate(passengers, start=1):
            db.add(
                CustomerRemark(
                    passenger_id=p.id,
                    author_name=p.full_name,
                    author_role="passenger",
                    category="Customer Note",
                    remark_text=p.remarks,
                    created_at=now - timedelta(hours=11),
                )
            )
            db.add(
                CustomerRemark(
                    passenger_id=p.id,
                    author_name="Maya Kapoor (Ops Lead)",
                    author_role="staff",
                    category="Staff Internal",
                    remark_text=f"Internal verification OK for PNR {p.pnr}; priority desk flag: {p.frequent_flyer_tier}.",
                    created_at=now - timedelta(hours=4),
                )
            )

        bags: list[Bag] = []
        for idx in range(1, 37):
            p = passengers[(idx - 1) % len(passengers)]
            origin = p.origin_airport
            transfer = p.transfer_airport or "DXB"
            dest = p.destination_airport
            color = COLORS[(idx - 1) % len(COLORS)]
            size = SIZES[(idx - 1) % len(SIZES)]
            brand = BRANDS[(idx - 1) % len(BRANDS)]
            btype = BAG_TYPES[(idx - 1) % len(BAG_TYPES)]

            if idx == 1:
                status = "lost"
                cur_ap = transfer
                tag = "BT-1001"
                color, size, brand = "Navy", "Large", "Samsonite"
            elif idx == 2:
                status = "damaged"
                cur_ap = dest
                tag = "BT-1002"
                color, size, brand = "Black", "Medium", "Tumi"
            elif idx == 3:
                status = "lost"
                cur_ap = origin
                tag = "BT-1003"
                color, size, brand = "Red", "Large", "American Tourister"
            elif idx in (4, 5, 6):
                status = "lost"
                cur_ap = transfer
                tag = f"BT-{1000 + idx}"
            elif idx in (7, 8):
                status = "damaged"
                cur_ap = dest
                tag = f"BT-{1000 + idx}"
            else:
                status = "in_transit" if idx % 3 == 0 else "delivered"
                cur_ap = transfer if status == "in_transit" else dest
                tag = f"BT-{1000 + idx}"

            bag = Bag(
                passenger_id=p.id,
                tag_number=tag,
                bag_type=btype,
                color=color,
                size=size,
                brand=brand,
                weight_kg=round(14.0 + (idx % 12) * 1.1, 1),
                contents_summary=f"Clothing, toiletries, travel adapter ({brand} {color})",
                photo_url="/static/img/sample-bag.svg",
                estimated_value_usd=round(250 + (idx % 6) * 120, 2),
                status=status,
                current_airport_code=cur_ap,
                destination_airport_code=dest,
                received_bag_at=now - timedelta(days=1) if status in ("delivered", "damaged") else None,
                expected_arrival_at=now + timedelta(hours=4 + (idx % 12)),
            )
            db.add(bag)
            db.flush()
            bags.append(bag)

            stages = [
                (origin, "check-in", now - timedelta(hours=12)),
                (origin, "security", now - timedelta(hours=11)),
                (origin, "loaded", now - timedelta(hours=10)),
            ]
            if status in ("in_transit", "delivered", "damaged") or idx == 1:
                stages.append((transfer, "transfer", now - timedelta(hours=5)))
            if status in ("delivered", "damaged"):
                stages.append((dest, "unloaded", now - timedelta(hours=2)))
                stages.append((dest, "belt", now - timedelta(hours=1, minutes=30)))

            for ap_code, stage, ts in stages:
                db.add(
                    ScanEvent(
                        bag_id=bag.id,
                        airport_code=ap_code,
                        stage=stage,
                        scanner_id=f"{ap_code}-{stage[:3].upper()}-01",
                        notes=f"Scanned at {ap_code} ({stage})",
                        scanned_at=ts,
                    )
                )

        found_specs = [
            ("Red", "Large", "American Tourister", "Red hard-shell suitcase with yellow ribbon, no tag", "BOM"),
            ("Silver", "Medium", "Rimowa", "Aluminum carry-on with stickers, tag torn off", "DXB"),
            ("Navy", "Large", "Samsonite", "Navy spinner suitcase, business suits inside", "LHR"),
            ("Olive", "Cabin", "Delsey", "Olive soft-shell cabin bag found at Gate B4", "DEL"),
        ]
        found_bags: list[Bag] = []
        for idx, (color, size, brand, contents, ap) in enumerate(found_specs, start=1):
            fb = Bag(
                passenger_id=None,
                tag_number=None,
                bag_type="Hard-shell Spinner",
                color=color,
                size=size,
                brand=brand,
                weight_kg=19.2,
                contents_summary=contents,
                photo_url="/static/img/sample-bag.svg",
                estimated_value_usd=450.0,
                status="found_unmatched",
                current_airport_code=ap,
                destination_airport_code=None,
            )
            db.add(fb)
            db.flush()
            found_bags.append(fb)
            db.add(
                ScanEvent(
                    bag_id=fb.id,
                    airport_code=ap,
                    stage="unloaded",
                    scanner_id=f"{ap}-LNF-01",
                    notes="Found without baggage tag; logged in Lost & Found",
                    scanned_at=now - timedelta(hours=3 - idx * 0.5),
                )
            )

        lost_case_1 = LostCase(
            case_code="BT-LOST-0001",
            bag_id=bags[0].id,
            passenger_id=passengers[0].id,
            status="Located",
            last_known_airport=bags[0].current_airport_code,
            missed_at_airport=bags[0].current_airport_code,
            return_option="courier",
            delivery_address=passengers[0].delivery_address,
            delivery_date=(now + timedelta(days=1)).strftime("%Y-%m-%d"),
            delivery_time_slot="18:00 - 21:00",
            receiver_name=passengers[0].full_name,
            receiver_phone=passengers[0].phone,
            courier_partner="BagTrack Express Courier",
            courier_tracking_id="CR-884120AA",
            delivery_status="Scheduled for Pickup",
            estimated_cost_usd=0.0,
            estimated_eta="18-24 hours",
            montreal_deadline_at=now + timedelta(days=settings.DELAY_CLAIM_WINDOW_DAYS),
        )
        lost_case_2 = LostCase(
            case_code="BT-LOST-0002",
            bag_id=bags[2].id,
            passenger_id=passengers[2].id,
            status="Searching",
            last_known_airport=bags[2].current_airport_code,
            missed_at_airport=bags[2].current_airport_code,
            montreal_deadline_at=now + timedelta(days=settings.DELAY_CLAIM_WINDOW_DAYS),
        )
        lost_case_3 = LostCase(
            case_code="BT-LOST-0003",
            bag_id=bags[3].id,
            passenger_id=passengers[3].id,
            status="Searching",
            last_known_airport=bags[3].current_airport_code,
            missed_at_airport=bags[3].current_airport_code,
            montreal_deadline_at=now - timedelta(days=1),
            marked_lost_after_21d=True,
            created_at=now - timedelta(days=22),
        )
        db.add_all([lost_case_1, lost_case_2, lost_case_3])
        db.flush()

        db.add(
            FoundBagMatch(
                lost_case_id=lost_case_2.id,
                found_bag_id=found_bags[0].id,
                match_score=92.0,
                match_reasons=json.dumps(["Exact color match (Red)", "Exact brand match (American Tourister)", "Exact size match (Large)"]),
                status="pending_staff",
            )
        )

        dmg_1 = DamagedCase(
            case_code="BT-DMG-0001",
            bag_id=bags[1].id,
            passenger_id=passengers[1].id,
            damage_type="wheel",
            severity="minor",
            purchase_value_usd=680.0,
            photos_json=json.dumps(["/static/img/sample-damage.svg"]),
            description="Rear spinner wheel sheared off on arrival belt at LHR.",
            recommended_option="repair",
            selected_option="repair",
            repair_status="Repairing",
            compensation_usd=0.0,
            compensation_sdr=0.0,
            approval_status="approved",
            approved_by_user_id=staff_users[0].id,
            received_bag_at=now - timedelta(days=2),
            montreal_deadline_at=now + timedelta(days=5),
            within_montreal_window=True,
        )
        dmg_2 = DamagedCase(
            case_code="BT-DMG-0002",
            bag_id=bags[6].id,
            passenger_id=passengers[6].id,
            damage_type="shell",
            severity="severe",
            purchase_value_usd=920.0,
            photos_json=json.dumps(["/static/img/sample-damage.svg"]),
            description="Deep crack across polycarbonate shell; contents exposed.",
            recommended_option="replacement",
            selected_option="cash",
            repair_status=None,
            compensation_usd=920.0,
            compensation_sdr=round(920.0 / settings.SDR_TO_USD_RATE, 2),
            approval_status="pending_staff",
            received_bag_at=now - timedelta(days=1),
            montreal_deadline_at=now + timedelta(days=6),
            within_montreal_window=True,
        )
        db.add_all([dmg_1, dmg_2])
        db.flush()

        db.add(
            ClaimOrExpense(
                case_type="damaged",
                case_id=dmg_2.id,
                passenger_id=passengers[6].id,
                claim_kind="damage_compensation",
                amount_usd=920.0,
                amount_sdr=round(920.0 / settings.SDR_TO_USD_RATE, 2),
                receipt_notes="Severe shell crack — passenger requested cash settlement",
                approval_status="pending_staff",
            )
        )

        db.add(
            Enquiry(
                enquiry_number="ENQ-1001",
                passenger_id=passengers[0].id,
                subject="Urgent evening delivery for BT-1001",
                description="Please deliver my Navy Samsonite bag between 6 PM and 9 PM.",
                priority="High",
                status="In Progress",
            )
        )

        db.add(
            Notification(
                passenger_id=passengers[0].id,
                channel="email",
                recipient=passengers[0].email,
                subject="BagTrack AI: Bag BT-1001 located at DXB",
                body="Your Navy Samsonite bag (BT-1001) was located at Dubai (DXB) and is queued for return.",
                status="sent",
            )
        )

        db.add(
            AgentActionLog(
                session_id="seed-session-1",
                user_id=passengers[0].user_id,
                role="passenger",
                tool_name="track_bag",
                arguments_json=json.dumps({"bag_tag": "BT-1001"}),
                result_summary="Located BT-1001 at DXB (transfer scan).",
                confirmation_required=False,
            )
        )

        db.add_all([
            WorkspaceFile(
                file_reference="BB-MIS-1001",
                passenger_id=passengers[0].id,
                file_type="missing",
                station_code="DXB",
                job_role="Baggage Agent",
                timeframe_mode="2h",
                case_type="Missing",
                file_status="Open",
                priority="High",
                intake_airport="DXB",
                montreal_deadline=(now + timedelta(days=settings.DELAY_CLAIM_WINDOW_DAYS)).strftime("%Y-%m-%d"),
                first_name="Aarav",
                middle_name="K.",
                last_name="Patel",
                phone_country_code="+91",
                phone="9825010001",
                email="aarav.patel@example.com",
                home_address_json=json.dumps({
                    "flat": "11B Emerald Towers", "society": "Navrangpura Society", "area": "CG Road",
                    "city": "Ahmedabad", "state": "Gujarat", "postal_code": "380009", "country": "India",
                }),
                pnr="BT1001",
                airline="Air India",
                flight_number="AI-101",
                flight_date=now.strftime("%Y-%m-%d"),
                origin_airport="AMD",
                destination_airport="LHR",
                transit_airport="DXB",
                seat_number="11B",
                bag_count=1,
                bag_tag="BT-1001",
                bag_type="Hard-shell Spinner",
                bag_color="Navy",
                bag_size="Large",
                bag_brand="Samsonite",
                weight_kg=21.5,
                contents="Clothing, camera gear, travel adapter",
                value_usd=650.0,
                issue_type="Missing",
                delivery_mode="home",
                delivery_data_json=json.dumps({
                    "home": {
                        "flat": "11B Emerald Towers", "society": "Navrangpura Society", "area": "CG Road",
                        "city": "Ahmedabad", "state": "Gujarat", "postal_code": "380009", "country": "India",
                    }
                }),
                delivery_instructions="Call 30 minutes before arrival.",
                remarks_json=json.dumps([
                    {"author": "Aarav Patel", "role": "customer", "text": "Fragile camera lens inside.", "created_at": now.isoformat()}
                ]),
                history_json=json.dumps([
                    {"action": "Created", "detail": "Missing bag file BB-MIS-1001 opened at DXB", "actor": "Maya Kapoor", "timestamp": now.isoformat()}
                ]),
                visited_steps_json=json.dumps(["file", "customer", "flight", "bag", "delivery", "remarks"]),
                step_status_json=json.dumps({k: "valid" for k in ["file", "customer", "flight", "bag", "delivery", "remarks"]}),
            ),
            WorkspaceFile(
                file_reference="BB-DMG-1002",
                passenger_id=passengers[1].id,
                file_type="damaged",
                station_code="LHR",
                job_role="Supervisor",
                timeframe_mode="6h",
                case_type="Damaged",
                file_status="Open",
                priority="Normal",
                intake_airport="LHR",
                montreal_deadline=(now + timedelta(days=settings.DAMAGE_CLAIM_WINDOW_DAYS)).strftime("%Y-%m-%d"),
                first_name="Priya",
                middle_name="",
                last_name="Sharma",
                phone_country_code="+44",
                phone="7700900123",
                email="priya.sharma@example.com",
                home_address_json=json.dumps({
                    "flat": "24 Baker Street", "society": "Westminster Court", "area": "Marylebone",
                    "city": "London", "state": "Greater London", "postal_code": "NW1 6XE", "country": "United Kingdom",
                }),
                pnr="BT1002",
                airline="British Airways",
                flight_number="BA-198",
                flight_date=now.strftime("%Y-%m-%d"),
                origin_airport="BOM",
                destination_airport="LHR",
                transit_airport="DXB",
                seat_number="14C",
                bag_count=1,
                bag_tag="BT-1002",
                bag_type="Hard-shell Spinner",
                bag_color="Black",
                bag_size="Medium",
                bag_brand="Tumi",
                weight_kg=16.0,
                contents="Business attire and shoes",
                value_usd=680.0,
                issue_type="Damaged",
                date_received=now.strftime("%Y-%m-%d"),
                damage_items_json=json.dumps([
                    {"location": "Bottom", "damage_type": "Wheel", "notes": "Rear spinner wheel sheared off"},
                    {"location": "Top", "damage_type": "Handle", "notes": "Telescopic handle jammed"},
                ]),
                delivery_mode="hold",
                delivery_data_json=json.dumps({
                    "hold": {
                        "airport": "LHR", "collection_date": (now + timedelta(days=1)).strftime("%Y-%m-%d"),
                        "collection_time": "14:00", "collector_name": "Priya Sharma", "phone": "+44 7700900123", "id_type": "Passport",
                    }
                }),
                delivery_instructions="Hold at T5 Baggage Desk.",
                remarks_json=json.dumps([
                    {"author": "Maya Kapoor", "role": "staff", "text": "Approved for partner repair shop.", "created_at": now.isoformat()}
                ]),
                history_json=json.dumps([
                    {"action": "Created", "detail": "Damaged bag file BB-DMG-1002 opened at LHR", "actor": "Maya Kapoor", "timestamp": now.isoformat()}
                ]),
                visited_steps_json=json.dumps(["file", "customer", "home_address", "flight", "bag", "damage", "delivery", "remarks"]),
                step_status_json=json.dumps({k: "valid" for k in ["file", "customer", "home_address", "flight", "bag", "damage", "delivery", "remarks"]}),
            ),
            WorkspaceFile(
                file_reference="BB-DEL-1003",
                passenger_id=passengers[2].id,
                file_type="delivery",
                station_code="BOM",
                job_role="Baggage Room",
                timeframe_mode="2h",
                case_type="Delivery",
                file_status="Open",
                priority="High",
                intake_airport="BOM",
                montreal_deadline=(now + timedelta(days=settings.DELAY_CLAIM_WINDOW_DAYS)).strftime("%Y-%m-%d"),
                first_name="Rohan",
                middle_name="",
                last_name="Mehta",
                phone_country_code="+91",
                phone="9825010003",
                email="rohan.mehta@example.com",
                home_address_json=json.dumps({
                    "flat": "502 Sea Breeze", "society": "Bandra West", "area": "Pali Hill",
                    "city": "Mumbai", "state": "Maharashtra", "postal_code": "400050", "country": "India",
                }),
                pnr="BT1003",
                airline="Emirates",
                flight_number="EK-501",
                flight_date=now.strftime("%Y-%m-%d"),
                origin_airport="BOM",
                destination_airport="LHR",
                transit_airport="DXB",
                seat_number="22A",
                bag_count=1,
                bag_tag="BT-1003",
                bag_type="Hard-shell Spinner",
                bag_color="Red",
                bag_size="Large",
                bag_brand="American Tourister",
                weight_kg=20.0,
                contents="Personal clothing and gifts",
                value_usd=450.0,
                issue_type="Delivery",
                delivery_mode="temporary",
                delivery_data_json=json.dumps({
                    "temporary": {
                        "temp_type": "Hotel", "hotel_name": "Taj Lands End",
                        "staying_from": now.strftime("%Y-%m-%d"),
                        "staying_until": (now + timedelta(days=3)).strftime("%Y-%m-%d"),
                        "reservation_name": "Rohan Mehta", "phone": "+91-9825010003",
                        "address": "Bandstand", "city": "Mumbai", "state": "Maharashtra",
                        "postal_code": "400050", "country": "India",
                    }
                }),
                delivery_instructions="Leave with concierge if unavailable.",
                remarks_json=json.dumps([]),
                history_json=json.dumps([
                    {"action": "Created", "detail": "Bag delivery file BB-DEL-1003 opened at BOM", "actor": "Zain Khan", "timestamp": now.isoformat()}
                ]),
                visited_steps_json=json.dumps(["file", "customer", "flight", "bag", "delivery", "remarks"]),
                step_status_json=json.dumps({k: "valid" for k in ["file", "customer", "flight", "bag", "delivery", "remarks"]}),
            ),
        ])

        db.commit()
        return {
            "airports": db.query(Airport).count(),
            "flights": db.query(Flight).count(),
            "passengers": db.query(Passenger).count(),
            "bags": db.query(Bag).count(),
            "lost_cases": db.query(LostCase).count(),
            "damaged_cases": db.query(DamagedCase).count(),
        }
    finally:
        db.close()


if __name__ == "__main__":
    summary = seed_database(reset=True)
    print("Seed complete:", summary)
