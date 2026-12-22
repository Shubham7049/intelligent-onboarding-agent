"""Unified AI Onboarding Agent endpoints (/api/v1/agent) for all authenticated roles."""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from app.config import get_settings
from app.db import get_db
from app.deps import get_current_user, parse_object_id
from app.models import ChatRequest, serialize_doc
from app.services.agent import run_onboarding_assistant, sanitize_messages_for_user
from app.services.audit import log_audit
from app.services.rag import get_indexed_chunk_count

router = APIRouter(
    prefix="/agent",
    tags=["Onboarding Agent"],
    dependencies=[Depends(get_current_user)],
)


@router.get("/status")
async def get_agent_status(
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    settings = get_settings()
    return {
        "groq_configured": bool(settings.GROQ_API_KEY.strip()),
        "groq_model": settings.GROQ_MODEL,
        "role": current_user.get("role"),
        "indexed_policy_chunks": get_indexed_chunk_count(),
    }


@router.get("/conversations")
async def list_agent_conversations(
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    db = get_db()
    convos = (
        await db["conversations"]
        .find({"user_id": current_user["id"]})
        .sort("updated_at", -1)
        .limit(30)
        .to_list(length=30)
    )
    safe_convos = []
    for c in convos:
        serialized = serialize_doc(c)
        if serialized and isinstance(serialized.get("messages"), list):
            serialized["messages"] = await sanitize_messages_for_user(
                db, current_user, serialized["messages"]
            )
        safe_convos.append(serialized)
    return {"conversations": safe_convos}


@router.get("/conversations/{conversation_id}")
async def get_agent_conversation(
    conversation_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    db = get_db()
    convo_oid = parse_object_id(conversation_id, "conversation ID")
    convo_doc = await db["conversations"].find_one({"_id": convo_oid})
    if not convo_doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    if convo_doc.get("user_id") != current_user["id"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You may only access your own conversations.",
        )
    serialized = serialize_doc(convo_doc)
    if serialized and isinstance(serialized.get("messages"), list):
        serialized["messages"] = await sanitize_messages_for_user(
            db, current_user, serialized["messages"]
        )
    return {"conversation": serialized}


@router.delete("/conversations/{conversation_id}")
async def delete_agent_conversation(
    conversation_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, str]:
    db = get_db()
    convo_oid = parse_object_id(conversation_id, "conversation ID")
    convo_doc = await db["conversations"].find_one({"_id": convo_oid})
    if not convo_doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    if convo_doc.get("user_id") != current_user["id"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You may only delete your own conversations.",
        )
    await db["conversations"].delete_one({"_id": convo_oid})
    return {"message": "Conversation cleared."}


@router.post("/chat")
async def chat_with_agent(
    payload: ChatRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    db = get_db()
    message_text = payload.message.strip()
    if not message_text:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Message cannot be empty.")

    now = datetime.now(timezone.utc)
    convo_doc = None
    if payload.conversation_id:
        convo_oid = parse_object_id(payload.conversation_id, "conversation ID")
        convo_doc = await db["conversations"].find_one({"_id": convo_oid})
        if not convo_doc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
        if convo_doc.get("user_id") != current_user["id"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You may only access your own conversations.",
            )

    history = convo_doc.get("messages", []) if convo_doc else []
    ai_result = await run_onboarding_assistant(
        db=db,
        current_user=current_user,
        history=history,
        user_message=message_text,
    )

    new_entries = [
        {"role": "user", "content": message_text, "timestamp": now.isoformat()},
        {
            "role": "assistant",
            "content": ai_result["reply"],
            "tools_used": ai_result.get("tools_used", []),
            "activities": ai_result.get("activities", []),
            "sources": ai_result.get("sources", []),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
    ]

    if convo_doc:
        await db["conversations"].update_one(
            {"_id": convo_doc["_id"]},
            {
                "$set": {"updated_at": datetime.now(timezone.utc), "user_role": current_user["role"]},
                "$push": {"messages": {"$each": new_entries}},
            },
        )
        conversation_id = str(convo_doc["_id"])
    else:
        res = await db["conversations"].insert_one(
            {
                "user_id": current_user["id"],
                "user_role": current_user["role"],
                "title": message_text[:60],
                "messages": new_entries,
                "created_at": now,
                "updated_at": now,
            }
        )
        conversation_id = str(res.inserted_id)

    await log_audit(
        db,
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        action="AGENT_CHAT",
        target_type="conversation",
        target_id=conversation_id,
        details={"tools_used": ai_result.get("tools_used", [])},
    )

    return {
        "conversation_id": conversation_id,
        "reply": ai_result["reply"],
        "tools_used": ai_result.get("tools_used", []),
        "activities": ai_result.get("activities", []),
        "sources": ai_result.get("sources", []),
        "groq_configured": ai_result.get("groq_configured", False),
    }
