import re
import secrets
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent.gemini_agent import run_agent
from config import get_settings
from database import get_db
from models import Bag, CustomerRemark, DamagedCase, Enquiry, LostCase, Passenger, ScanEvent, User
from routers.desk import DESK_COOKIE, _create_session_jwt, build_desk_state, get_verified_passenger
from services.courier_service import book_courier_delivery
from services.damage_service import recommend_damage_resolution
from services.montreal_service import cap_at_montreal_limit, check_damage_window

router = APIRouter(prefix="/api/desk", tags=["Desk Agent"])


class DeskChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    session_id: str = "desk-session"
    confirmed: bool = False


def _extract_fields_from_message(text: str) -> dict:
    extracted: dict = {}
    pnr_m = re.search(r"\b(?:pnr[:\s#]*)?([A-Z]{2}\d{4})\b", text, re.IGNORECASE)
    if pnr_m:
        extracted["pnr"] = pnr_m.group(1).upper()

    tag_m = re.search(r"\b(BT-\d{4})\b", text, re.IGNORECASE)
    if tag_m:
        extracted["bag_tag"] = tag_m.group(1).upper()

    email_m = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text)
    if email_m:
        extracted["email"] = email_m.group(0).lower()

    phone_m = re.search(r"(\+?\d[\d\-\s]{8,15}\d)", text)
    if phone_m:
        extracted["phone"] = phone_m.group(1).strip()

    flight_m = re.search(r"\b([A-Z0-9]{2}-\d{3,4})\b", text, re.IGNORECASE)
    if flight_m and not flight_m.group(1).upper().startswith("BT-"):
        extracted["flight_number"] = flight_m.group(1).upper()

    name_m = re.search(r"(?:my name is|i am|name[:\s]+)\s*([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)", text, re.IGNORECASE)
    if name_m:
        extracted["full_name"] = name_m.group(1).strip().title()

    addr_m = re.search(r"(?:deliver(?:y)?(?: address)?(?: to| is)?[:\s]+|address[:\s]+)([^.;\n]+)", text, re.IGNORECASE)
    if addr_m:
        extracted["delivery_address"] = addr_m.group(1).strip()

    for color in ("Black", "Navy", "Silver", "Red", "Olive", "Burgundy", "Blue", "Grey"):
        if re.search(rf"\b{color}\b", text, re.IGNORECASE):
            extracted["bag_color"] = color
            break

    for brand in ("Samsonite", "Tumi", "American Tourister", "Rimowa", "Delsey", "VIP"):
        if re.search(rf"\b{brand}\b", text, re.IGNORECASE):
            extracted["bag_brand"] = brand
            break

    for size in ("Cabin", "Medium", "Large", "Oversized"):
        if re.search(rf"\b{size}\b", text, re.IGNORECASE):
            extracted["bag_size"] = size
            break

    return extracted


@router.post("/agent")
def desk_agent_chat(
    payload: DeskChatRequest,
    response: Response,
    p: Passenger | None = Depends(get_verified_passenger),
    db: Session = Depends(get_db),
):
    text = payload.message.strip()
    lower = text.lower()
    extracted = _extract_fields_from_message(text)

    # 1. If not verified yet, attempt PNR + Last Name verification from message
    if p is None:
        if "pnr" in extracted:
            cand = db.query(Passenger).filter(Passenger.pnr == extracted["pnr"]).first()
            if cand:
                last_name = cand.full_name.strip().split()[-1].lower()
                if last_name in lower:
                    token = _create_session_jwt({"passenger_id": cand.id, "pnr": cand.pnr})
                    response.set_cookie(key=DESK_COOKIE, value=token, httponly=True, samesite="lax", max_age=10800)
                    state = build_desk_state(db, cand, include_staff_remarks=False)
                    return {
                        "reply": (
                            f"Verified! Welcome **{cand.full_name}** (PNR `{cand.pnr}`, Flight `{cand.flight_number}`). "
                            "I have filled your saved Customer, Flight, Baggage, and Delivery details on the right.\n\n"
                            "How can I help today? (e.g., track a bag, report lost/damaged luggage, schedule courier delivery, or ask about Montreal Convention rules)"
                        ),
                        "verified": True,
                        "state": state,
                        "extracted_fields": extracted,
                        "requires_confirmation": False,
                    }
        return {
            "reply": (
                "Before I can show any saved record, please verify your **PNR** and **Last Name** "
                "(for example: `PNR BT1001, last name Patel`), or use the quick verification bar above."
            ),
            "verified": False,
            "state": None,
            "extracted_fields": extracted,
            "requires_confirmation": False,
        }

    # 2. Auto-fill any extracted fields directly into the live record (never guessing missing ones)
    bag = p.bags[0] if p.bags else None
    if "phone" in extracted:
        p.phone = extracted["phone"]
    if "email" in extracted:
        p.email = extracted["email"]
    if "delivery_address" in extracted:
        p.delivery_address = extracted["delivery_address"]
    if "flight_number" in extracted:
        p.flight_number = extracted["flight_number"]
    if bag:
        if "bag_color" in extracted:
            bag.color = extracted["bag_color"]
        if "bag_brand" in extracted:
            bag.brand = extracted["bag_brand"]
        if "bag_size" in extracted:
            bag.size = extracted["bag_size"]
    db.commit()
    db.refresh(p)

    # 2b. Flight Agent starts with flight details & asks one question at a time if flight info is missing
    if any(w in lower for w in ("hello", "hi", "start", "help me", "my bag")):
        missing_flight = []
        if not p.pnr:
            missing_flight.append("PNR")
        if not p.flight_number:
            missing_flight.append("flight number")
        if not p.origin_airport or not p.destination_airport:
            missing_flight.append("route (from and to airports)")
        if missing_flight:
            return {
                "reply": f"Let's start with your flight details. What is your **{missing_flight[0]}**?",
                "verified": True,
                "state": build_desk_state(db, p, include_staff_remarks=False),
                "extracted_fields": extracted,
                "requires_confirmation": False,
            }
        return {
            "reply": (
                f"I have your flight details loaded: **{p.airline} {p.flight_number}** "
                f"({p.origin_airport} → {p.transfer_airport or ''} → {p.destination_airport}, PNR `{p.pnr}`, Seat `{p.seat_number}`).\n\n"
                "Is your bag **lost/delayed** or **damaged**?"
            ),
            "verified": True,
            "state": build_desk_state(db, p, include_staff_remarks=False),
            "extracted_fields": extracted,
            "requires_confirmation": False,
        }

    # 3. Rule help: Montreal Convention & baggage rules
    if any(w in lower for w in ("rule", "montreal", "convention", "time limit", "how many days", "sdr", "policy")):
        settings = get_settings()
        return {
            "reply": (
                "**Baggage Claim Rules (Montreal Convention):**\n"
                f"- **Damaged luggage:** Written claim must be filed within **{settings.DAMAGE_CLAIM_WINDOW_DAYS} days** of receiving your bag.\n"
                f"- **Delayed luggage:** Written claim within **{settings.DELAY_CLAIM_WINDOW_DAYS} days** of receiving your bag.\n"
                f"- **Lost after {settings.DELAY_CLAIM_WINDOW_DAYS} days:** If still missing after 21 days, it is marked lost and eligible for compensation.\n"
                f"- **Liability limit:** Up to **{settings.MONTREAL_LIABILITY_SDR:,.0f} SDR** (~${settings.max_liability_usd:,.2f} USD) per passenger.\n"
                "- **Approvals:** All cash compensation and replacements require airline staff approval on `/staff`."
            ),
            "verified": True,
            "state": build_desk_state(db, p, include_staff_remarks=False),
            "extracted_fields": extracted,
            "requires_confirmation": False,
        }

    # 4. Run tool-backed agent (Gemini if key set, else rule-based fallback)
    user = db.query(User).filter(User.id == p.user_id).first() if p.user_id else None
    if user is None:
        user = User(id=0, email=p.email, password_hash="", role="passenger", full_name=p.full_name)

    agent_res = run_agent(
        db=db,
        user=user,
        session_id=payload.session_id,
        message=text,
        confirmed=payload.confirmed,
    )

    return {
        "reply": agent_res["reply"],
        "verified": True,
        "state": build_desk_state(db, p, include_staff_remarks=False),
        "extracted_fields": extracted,
        "tool_calls": agent_res.get("tool_calls", []),
        "requires_confirmation": agent_res.get("requires_confirmation", False),
    }
