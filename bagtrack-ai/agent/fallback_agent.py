from sqlalchemy.orm import Session
import re

from agent.tools import (
    tool_book_courier,
    tool_create_case,
    tool_create_repair_ticket,
    tool_escalate_to_staff,
    tool_estimate_compensation,
    tool_get_passenger,
    tool_get_return_options,
    tool_search_found_bags,
    tool_send_notification,
    tool_track_bag,
)
from models import User


def run_fallback_agent(
    db: Session,
    user: User,
    session_id: str,
    message: str,
    confirmed: bool = False,
) -> dict:
    text = message.strip()
    lower = text.lower()
    tag_match = re.search(r"\b(BT-\d{4})\b", text, re.IGNORECASE)
    bag_tag = tag_match.group(1).upper() if tag_match else None

    tool_calls: list[dict] = []

    if any(k in lower for k in ("track", "where", "location", "scan", "status")) and bag_tag:
        data = tool_track_bag(db, user, session_id, bag_tag)
        tool_calls.append({"tool": "track_bag", "result": data})
        if "error" in data:
            return {"reply": data["error"], "tool_calls": tool_calls, "requires_confirmation": False}
        last = data.get("last_scan")
        ap = last["airport_code"] if last else "Unknown"
        stage = last["stage"] if last else "N/A"
        missed = data.get("missed_at_airport")
        reply = (
            f"Bag **{data['tag_number']}** ({data['color']} {data['brand']}, {data['size']}) "
            f"is currently **{data['status']}**.\n"
            f"- Last scan: **{ap}** (`{stage}`)\n"
            f"- Destination: **{data['destination_airport']['code'] if data.get('destination_airport') else 'N/A'}**\n"
            + (f"- Missed transfer at: **{missed}**\n" if missed else "")
            + f"- Expected arrival: {data.get('expected_arrival_at') or 'Updating'}"
        )
        return {"reply": reply, "tool_calls": tool_calls, "requires_confirmation": False}

    if any(k in lower for k in ("book courier", "courier", "deliver to home", "deliver my bag")):
        data = tool_book_courier(db, user, session_id, confirmed=confirmed)
        tool_calls.append({"tool": "book_courier", "result": data})
        if data.get("requires_confirmation"):
            return {"reply": data["message"], "tool_calls": tool_calls, "requires_confirmation": True}
        if "error" in data:
            return {"reply": data["error"], "tool_calls": tool_calls, "requires_confirmation": False}
        return {
            "reply": f"Courier booked! Tracking ID: **{data['tracking_id']}**, Destination: {data['destination']}, ETA: {data['eta']} ($0).",
            "tool_calls": tool_calls,
            "requires_confirmation": False,
        }

    if any(k in lower for k in ("return option", "options", "delivery option")):
        data = tool_get_return_options(db, user, session_id)
        tool_calls.append({"tool": "get_return_options", "result": data})
        if "error" in data:
            return {"reply": data["error"], "tool_calls": tool_calls, "requires_confirmation": False}
        lines = [f"Return options for case **{data['case_code']}**:"]
        for opt in data["options"]:
            lines.append(f"- **{opt['title']}**: ${opt['cost_usd']:.0f} | ETA: {opt['eta']} | Tracking: `{opt['tracking']}`")
        return {"reply": "\n".join(lines), "tool_calls": tool_calls, "requires_confirmation": False}

    if any(k in lower for k in ("found bag", "unmatched", "no tag", "tagless", "search")):
        color = next((c for c in ("red", "navy", "black", "silver", "olive") if c in lower), "")
        brand = next((b for b in ("samsonite", "tumi", "american tourister", "rimowa", "delsey") if b in lower), "")
        data = tool_search_found_bags(db, user, session_id, color=color, brand=brand, description=text)
        tool_calls.append({"tool": "search_found_bags", "result": data})
        matches = data.get("matches", [])
        if not matches:
            return {"reply": "No matching unmatched bags found yet.", "tool_calls": tool_calls, "requires_confirmation": False}
        lines = ["Matching found bags (staff confirmation required):"]
        for m in matches[:3]:
            lines.append(f"- Found Bag #{m['found_bag_id']} at **{m['airport']}** ({m['match_score']}% match): {m['color']} {m['brand']} {m['size']}")
        return {"reply": "\n".join(lines), "tool_calls": tool_calls, "requires_confirmation": False}

    if any(k in lower for k in ("repair", "broken wheel", "handle", "zip", "lock")):
        tag = bag_tag or "BT-1002"
        dtype = next((d for d in ("wheel", "handle", "zip", "lock", "shell", "torn_fabric") if d in lower), "wheel")
        data = tool_create_repair_ticket(db, user, session_id, bag_tag=tag, damage_type=dtype, confirmed=confirmed)
        tool_calls.append({"tool": "create_repair_ticket", "result": data})
        if data.get("requires_confirmation"):
            return {"reply": data["message"], "tool_calls": tool_calls, "requires_confirmation": True}
        if "error" in data:
            return {"reply": data["error"], "tool_calls": tool_calls, "requires_confirmation": False}
        return {
            "reply": f"Repair ticket **{data['case_code']}** created (Status: {data['repair_status']}).",
            "tool_calls": tool_calls,
            "requires_confirmation": False,
        }

    if any(k in lower for k in ("compensation", "estimate", "sdr", "montreal", "damaged", "crack")):
        val_match = re.search(r"\$?(\d{2,5})", text)
        val = float(val_match.group(1)) if val_match else 500.0
        sev = "severe" if any(w in lower for w in ("severe", "crack", "destroyed")) else "moderate"
        dtype = next((d for d in ("wheel", "handle", "zip", "lock", "shell", "torn_fabric") if d in lower), "shell")
        data = tool_estimate_compensation(db, user, session_id, damage_type=dtype, severity=sev, purchase_value_usd=val)
        tool_calls.append({"tool": "estimate_compensation", "result": data})
        return {
            "reply": (
                f"Recommended resolution: **{data['recommended_option']}**\n"
                f"- {data['rationale']}\n"
                f"- Estimated value: **${data['estimated_compensation_usd']}** ({data['estimated_compensation_sdr']} SDR; Montreal limit: {data['montreal_limit_sdr']} SDR)\n"
                "- Note: Airline staff approval is required for compensation or replacements."
            ),
            "tool_calls": tool_calls,
            "requires_confirmation": False,
        }

    if any(k in lower for k in ("escalate", "human", "staff", "manager")):
        data = tool_escalate_to_staff(db, user, session_id, reason=text)
        tool_calls.append({"tool": "escalate_to_staff", "result": data})
        return {"reply": data["message"], "tool_calls": tool_calls, "requires_confirmation": False}

    if any(k in lower for k in ("notify", "sms", "email me")):
        data = tool_send_notification(db, user, session_id, channel="sms" if "sms" in lower else "email")
        tool_calls.append({"tool": "send_notification", "result": data})
        return {"reply": f"Notification sent via {data.get('channel')} to {data.get('recipient')}.", "tool_calls": tool_calls, "requires_confirmation": False}

    if any(k in lower for k in ("report lost", "create case", "lost my bag")):
        data = tool_create_case(db, user, session_id, bag_tag=bag_tag)
        tool_calls.append({"tool": "create_case", "result": data})
        return {
            "reply": f"Lost luggage case **{data.get('case_code')}** created (Status: {data.get('status')}).",
            "tool_calls": tool_calls,
            "requires_confirmation": False,
        }

    # Default: fetch passenger profile so response is grounded in real DB data
    p_data = tool_get_passenger(db, user, session_id)
    tool_calls.append({"tool": "get_passenger", "result": p_data})
    tags = ", ".join(p_data.get("bag_tags", [])) or "None"
    return {
        "reply": (
            f"Hello **{p_data.get('full_name', user.full_name)}** (PNR `{p_data.get('pnr', 'N/A')}`, Flight `{p_data.get('flight_number', 'N/A')}`).\n"
            f"Your registered bag tags: **{tags}**.\n\n"
            "You can ask me to:\n"
            "- `Track bag BT-1001`\n"
            "- `Show return options` or `Book courier`\n"
            "- `Search found red Samsonite bags`\n"
            "- `Estimate compensation for severe shell crack $800`\n"
            "- `Create repair ticket for BT-1002`\n"
            "- `Escalate to staff`"
        ),
        "tool_calls": tool_calls,
        "requires_confirmation": False,
    }
