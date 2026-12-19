"""Notification routes for the authenticated user."""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from app.db import get_db
from app.deps import get_current_user, parse_object_id
from app.models import serialize_doc

router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.get("")
async def list_notifications(
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    db = get_db()
    items = (
        await db["notifications"]
        .find({"user_id": current_user["id"]})
        .sort("created_at", -1)
        .limit(50)
        .to_list(length=50)
    )
    unread_count = await db["notifications"].count_documents(
        {"user_id": current_user["id"], "is_read": False}
    )
    return {
        "notifications": [serialize_doc(n) for n in items],
        "unread_count": unread_count,
    }


@router.put("/{notif_id}/read")
@router.patch("/{notif_id}/read")
async def mark_notification_read(
    notif_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, str]:
    db = get_db()
    oid = parse_object_id(notif_id, "notification ID")
    notif = await db["notifications"].find_one({"_id": oid})
    if not notif:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found.")
    if notif.get("user_id") != current_user["id"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    await db["notifications"].update_one(
        {"_id": oid},
        {"$set": {"is_read": True, "updated_at": datetime.now(timezone.utc)}},
    )
    return {"message": "Notification marked as read."}


@router.put("/read-all")
@router.patch("/read-all")
async def mark_all_notifications_read(
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, str]:
    db = get_db()
    await db["notifications"].update_many(
        {"user_id": current_user["id"], "is_read": False},
        {"$set": {"is_read": True, "updated_at": datetime.now(timezone.utc)}},
    )
    return {"message": "All notifications marked as read."}
