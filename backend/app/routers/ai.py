"""AI Onboarding Assistant endpoints (Employee role)."""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from app.config import get_settings
from app.db import get_db
from app.deps import parse_object_id, require_roles
from app.models import ChatRequest, serialize_doc
from app.services.agent import run_onboarding_assistant
from app.services.rag import get_indexed_chunk_count

router = APIRouter(
    prefix="/ai",
    tags=["AI Assistant"],
    dependencies=[Depends(require_roles("EMPLOYEE"))],
)


@router.get("/status")
async def get_ai_status() -> dict[str, Any]:
    settings = get_settings()
    return {
        "groq_configured": bool(settings.GROQ_API_KEY.strip()),
        "groq_model": settings.GROQ_MODEL,
        "indexed_policy_chunks": get_indexed_chunk_count(),
    }


@router.get("/conversations")
async def list_conversations(
    current_user: dict[str, Any] = Depends(require_roles("EMPLOYEE")),
) -> dict[str, Any]:
    db = get_db()
    convos = (
        await db["conversations"]
        .find({"user_id": current_user["id"]})
        .sort("updated_at", -1)
        .limit(20)
        .to_list(length=20)
    )
    return {"conversations": [serialize_doc(c) for c in convos]}


@router.post("/chat")
async def chat_with_assistant(
    payload: ChatRequest,
    current_user: dict[str, Any] = Depends(require_roles("EMPLOYEE")),
) -> dict[str, Any]:
    db = get_db()
    emp = await db["employees"].find_one({"user_id": current_user["id"]})
    if not emp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Employee profile not found.",
        )

    now = datetime.now(timezone.utc)
    convo_doc = None
    if payload.conversation_id:
        convo_oid = parse_object_id(payload.conversation_id, "conversation ID")
        convo_doc = await db["conversations"].find_one({"_id": convo_oid})
        if not convo_doc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
        if convo_doc.get("user_id") != current_user["id"]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    history = convo_doc.get("messages", []) if convo_doc else []
    ai_result = await run_onboarding_assistant(
        db=db,
        employee_doc=emp,
        current_user=current_user,
        history=history,
        user_message=payload.message.strip(),
    )

    new_entries = [
        {"role": "user", "content": payload.message.strip(), "timestamp": now.isoformat()},
        {
            "role": "assistant",
            "content": ai_result["reply"],
            "tools_used": ai_result["tools_used"],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
    ]

    if convo_doc:
        await db["conversations"].update_one(
            {"_id": convo_doc["_id"]},
            {
                "$set": {"updated_at": datetime.now(timezone.utc)},
                "$push": {"messages": {"$each": new_entries}},
            },
        )
        conversation_id = str(convo_doc["_id"])
    else:
        res = await db["conversations"].insert_one(
            {
                "user_id": current_user["id"],
                "user_role": current_user["role"],
                "employee_id": str(emp["_id"]),
                "title": payload.message.strip()[:60],
                "messages": new_entries,
                "created_at": now,
                "updated_at": now,
            }
        )
        conversation_id = str(res.inserted_id)

    return {
        "conversation_id": conversation_id,
        "reply": ai_result["reply"],
        "tools_used": ai_result.get("tools_used", []),
        "activities": ai_result.get("activities", []),
        "groq_configured": ai_result.get("groq_configured", False),
    }
