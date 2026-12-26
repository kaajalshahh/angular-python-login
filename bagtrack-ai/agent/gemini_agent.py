import httpx
from sqlalchemy.orm import Session

from agent.fallback_agent import run_fallback_agent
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
from config import get_settings
from models import User

GEMINI_TOOLS = [
    {
        "functionDeclarations": [
            {
                "name": "get_passenger",
                "description": "Get passenger profile, PNR, flight details, and bag tags.",
                "parameters": {"type": "OBJECT", "properties": {"passenger_id": {"type": "INTEGER"}}},
            },
            {
                "name": "track_bag",
                "description": "Get real-time scan timeline and current airport of a bag by tag number.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {"bag_tag": {"type": "STRING"}},
                    "required": ["bag_tag"],
                },
            },
            {
                "name": "search_found_bags",
                "description": "Search unmatched found bags by color, brand, size, and description.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "color": {"type": "STRING"},
                        "brand": {"type": "STRING"},
                        "size": {"type": "STRING"},
                        "description": {"type": "STRING"},
                    },
                },
            },
            {
                "name": "create_case",
                "description": "Create a new lost luggage case.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "bag_tag": {"type": "STRING"},
                        "color": {"type": "STRING"},
                        "brand": {"type": "STRING"},
                        "size": {"type": "STRING"},
                        "contents_summary": {"type": "STRING"},
                        "airport_code": {"type": "STRING"},
                    },
                },
            },
            {
                "name": "get_return_options",
                "description": "Get return delivery and expense claim options with cost, ETA, and tracking.",
                "parameters": {"type": "OBJECT", "properties": {"case_code": {"type": "STRING"}}},
            },
            {
                "name": "book_courier",
                "description": "Book courier delivery. Always ask passenger to confirm first unless confirmed=true.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "case_code": {"type": "STRING"},
                        "delivery_address": {"type": "STRING"},
                    },
                },
            },
            {
                "name": "create_repair_ticket",
                "description": "Create a luggage repair ticket. Always ask passenger to confirm first unless confirmed=true.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "bag_tag": {"type": "STRING"},
                        "damage_type": {"type": "STRING"},
                        "severity": {"type": "STRING"},
                        "purchase_value_usd": {"type": "NUMBER"},
                    },
                    "required": ["bag_tag"],
                },
            },
            {
                "name": "estimate_compensation",
                "description": "Estimate damage/loss compensation under Montreal Convention (1,519 SDR cap).",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "damage_type": {"type": "STRING"},
                        "severity": {"type": "STRING"},
                        "purchase_value_usd": {"type": "NUMBER"},
                    },
                },
            },
            {
                "name": "send_notification",
                "description": "Send email or SMS notification to the passenger.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "channel": {"type": "STRING"},
                        "subject": {"type": "STRING"},
                        "body": {"type": "STRING"},
                    },
                },
            },
            {
                "name": "escalate_to_staff",
                "description": "Escalate case to airline staff for approval or manual review.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {"reason": {"type": "STRING"}},
                },
            },
        ]
    }
]


def _execute_tool(name: str, args: dict, db: Session, user: User, session_id: str, confirmed: bool) -> dict:
    if name == "get_passenger":
        return tool_get_passenger(db, user, session_id, args.get("passenger_id"))
    if name == "track_bag":
        return tool_track_bag(db, user, session_id, args.get("bag_tag", ""))
    if name == "search_found_bags":
        return tool_search_found_bags(
            db, user, session_id,
            args.get("color", ""), args.get("brand", ""), args.get("size", ""), args.get("description", ""),
        )
    if name == "create_case":
        return tool_create_case(
            db, user, session_id,
            args.get("bag_tag"), args.get("color", "Black"), args.get("brand", "Samsonite"),
            args.get("size", "Medium"), args.get("contents_summary", ""), args.get("airport_code", "AMD"),
        )
    if name == "get_return_options":
        return tool_get_return_options(db, user, session_id, args.get("case_code"))
    if name == "book_courier":
        return tool_book_courier(db, user, session_id, args.get("case_code"), args.get("delivery_address"), confirmed=confirmed)
    if name == "create_repair_ticket":
        return tool_create_repair_ticket(
            db, user, session_id, args.get("bag_tag", ""),
            args.get("damage_type", "wheel"), args.get("severity", "minor"),
            float(args.get("purchase_value_usd", 450.0)), confirmed=confirmed,
        )
    if name == "estimate_compensation":
        return tool_estimate_compensation(
            db, user, session_id,
            args.get("damage_type", "shell"), args.get("severity", "moderate"),
            float(args.get("purchase_value_usd", 500.0)),
        )
    if name == "send_notification":
        return tool_send_notification(
            db, user, session_id,
            args.get("channel", "email"), args.get("subject", "SkyCare Baggage Update"), args.get("body", "Updated."),
        )
    if name == "escalate_to_staff":
        return tool_escalate_to_staff(db, user, session_id, args.get("reason", "Escalated by user"))
    return {"error": f"Unknown tool: {name}"}


def run_agent(
    db: Session,
    user: User,
    session_id: str,
    message: str,
    confirmed: bool = False,
) -> dict:
    settings = get_settings()
    if not settings.GEMINI_API_KEY:
        return run_fallback_agent(db, user, session_id, message, confirmed=confirmed)

    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.GEMINI_MODEL}:generateContent?key={settings.GEMINI_API_KEY}"
    )
    system_instruction = (
        "You are SkyCare Baggage, an airline baggage support assistant. "
        "Always call tools to inspect real database state; NEVER invent bag locations or scan times. "
        "Ask the passenger to confirm before booking a courier or repair ticket. "
        "Remind passengers that airline staff must approve all compensation and replacements."
    )
    contents = [{"role": "user", "parts": [{"text": message}]}]
    tool_calls_log: list[dict] = []
    requires_conf = False

    try:
        with httpx.Client(timeout=8.0) as client:
            for _ in range(4):
                body = {
                    "systemInstruction": {"parts": [{"text": system_instruction}]},
                    "contents": contents,
                    "tools": GEMINI_TOOLS,
                }
                resp = None
                for attempt in range(2):
                    try:
                        resp = client.post(url, json=body)
                        resp.raise_for_status()
                        break
                    except (httpx.TimeoutException, httpx.HTTPStatusError):
                        if attempt == 1:
                            raise
                data = resp.json()
                parts = data["candidates"][0]["content"]["parts"]
                contents.append({"role": "model", "parts": parts})

                fn_calls = [p["functionCall"] for p in parts if "functionCall" in p]
                if not fn_calls:
                    reply_text = "\n".join(p["text"] for p in parts if "text" in p).strip()
                    return {
                        "reply": reply_text or "Done.",
                        "tool_calls": tool_calls_log,
                        "requires_confirmation": requires_conf,
                    }

                fn_responses = []
                for fc in fn_calls:
                    t_name = fc["name"]
                    t_args = fc.get("args", {})
                    result = _execute_tool(t_name, t_args, db, user, session_id, confirmed)
                    if result.get("requires_confirmation"):
                        requires_conf = True
                    tool_calls_log.append({"tool": t_name, "result": result})
                    fn_responses.append({
                        "functionResponse": {
                            "name": t_name,
                            "response": result,
                        }
                    })
                contents.append({"role": "user", "parts": fn_responses})
    except Exception:
        return run_fallback_agent(db, user, session_id, message, confirmed=confirmed)

    return run_fallback_agent(db, user, session_id, message, confirmed=confirmed)
