from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from agent.gemini_agent import run_agent
from database import get_db
from models import AgentActionLog, User
from schemas.all import AgentChatRequest
from services.auth_service import get_current_user, require_staff

router = APIRouter(prefix="/api/agent", tags=["Agent"])


@router.post("/chat")
def chat_with_agent(
    payload: AgentChatRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return run_agent(
        db=db,
        user=user,
        session_id=payload.session_id,
        message=payload.message,
        confirmed=payload.confirmed,
    )


@router.get("/logs")
def get_agent_logs(_staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    logs = db.query(AgentActionLog).order_by(AgentActionLog.id.desc()).limit(50).all()
    return [
        {
            "id": l.id,
            "session_id": l.session_id,
            "user_id": l.user_id,
            "role": l.role,
            "tool_name": l.tool_name,
            "arguments_json": l.arguments_json,
            "result_summary": l.result_summary,
            "confirmation_required": l.confirmation_required,
            "created_at": l.created_at.isoformat(),
        }
        for l in logs
    ]
