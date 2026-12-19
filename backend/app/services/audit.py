"""Audit log, deduplicated notifications, and onboarding progress synchronization helpers."""

from datetime import datetime, timezone
from typing import Any

from bson import ObjectId


async def log_audit(
    db: Any,
    *,
    actor_id: str,
    actor_email: str,
    actor_role: str,
    action: str,
    target_type: str,
    target_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    await db["audit_logs"].insert_one(
        {
            "actor_id": actor_id,
            "actor_email": actor_email,
            "actor_role": actor_role,
            "action": action,
            "target_type": target_type,
            "target_id": target_id,
            "details": details or {},
            "created_at": datetime.now(timezone.utc),
        }
    )


async def create_notification(
    db: Any,
    *,
    user_id: str,
    title: str,
    message: str,
    notif_type: str = "info",
    link: str | None = None,
    event_key: str | None = None,
) -> bool:
    """Create a persistent notification, skipping duplicates if event_key already exists for user."""
    if event_key:
        existing = await db["notifications"].find_one({"user_id": user_id, "event_key": event_key})
        if existing:
            return False

    now = datetime.now(timezone.utc)
    await db["notifications"].insert_one(
        {
            "user_id": user_id,
            "title": title,
            "message": message,
            "type": notif_type,
            "event_key": event_key,
            "is_read": False,
            "link": link,
            "created_at": now,
            "updated_at": now,
        }
    )
    return True


async def recalculate_employee_progress(db: Any, employee_id: str) -> int:
    """Recompute onboarding_progress (0-100) from actual onboarding_tasks records."""
    tasks = await db["onboarding_tasks"].find({"employee_id": employee_id}).to_list(length=500)
    total = len(tasks)
    if total == 0:
        progress = 0
        status = "not_started"
    else:
        completed = sum(1 for t in tasks if t.get("status") == "completed")
        active = sum(
            1 for t in tasks if t.get("status") in {"in_progress", "submitted", "rejected"}
        )
        progress = round((completed / total) * 100)
        if completed == total:
            status = "completed"
        elif completed > 0 or active > 0:
            status = "in_progress"
        else:
            status = "not_started"

    await db["employees"].update_one(
        {"_id": ObjectId(employee_id)},
        {
            "$set": {
                "onboarding_progress": progress,
                "onboarding_status": status,
                "updated_at": datetime.now(timezone.utc),
            }
        },
    )
    return progress
