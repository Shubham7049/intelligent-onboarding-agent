"""Onboarding checklist REST APIs (/api/v1/onboarding)."""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, status

from app.db import get_db
from app.deps import get_current_user, parse_object_id, require_roles
from app.models import CreateTaskRequest, UpdateTaskStatusRequest, serialize_doc
from app.services.audit import create_notification, log_audit, recalculate_employee_progress
from app.services.onboarding import (
    _canonical_doc_type,
    check_upcoming_task_deadlines,
    sync_policy_acknowledgement_task,
)

router = APIRouter(prefix="/onboarding", tags=["Onboarding"])


@router.get("/my-tasks")
async def get_my_onboarding_tasks(
    current_user: dict[str, Any] = Depends(require_roles("EMPLOYEE")),
) -> dict[str, Any]:
    db = get_db()
    emp = await db["employees"].find_one({"user_id": current_user["id"]})
    if not emp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee profile not found.")
    emp_id = str(emp["_id"])

    await check_upcoming_task_deadlines(db, employee_id=emp_id, user_id=current_user["id"])

    tasks = (
        await db["onboarding_tasks"]
        .find({"employee_id": emp_id})
        .sort("order_index", 1)
        .to_list(length=500)
    )
    progress = await recalculate_employee_progress(db, emp_id)
    updated_emp = await db["employees"].find_one({"_id": emp["_id"]})
    return {
        "tasks": [serialize_doc(t) for t in tasks],
        "onboarding_progress": progress,
        "onboarding_status": (updated_emp or emp).get("onboarding_status", "not_started"),
    }


@router.get("/{employee_id}/tasks")
async def get_employee_onboarding_tasks(
    employee_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    db = get_db()
    emp_oid = parse_object_id(employee_id, "employee ID")
    emp = await db["employees"].find_one({"_id": emp_oid})
    if not emp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found.")

    role = current_user.get("role")
    if role == "MANAGER" and emp.get("manager_id") != current_user["id"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Managers may only view tasks for assigned employees.",
        )
    if role == "EMPLOYEE" and emp.get("user_id") != current_user["id"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Employees may only view their own onboarding tasks.",
        )

    tasks = (
        await db["onboarding_tasks"]
        .find({"employee_id": employee_id})
        .sort("order_index", 1)
        .to_list(length=500)
    )
    return {
        "tasks": [serialize_doc(t) for t in tasks],
        "onboarding_progress": emp.get("onboarding_progress", 0),
    }


@router.post("/{employee_id}/tasks", status_code=status.HTTP_201_CREATED)
async def create_onboarding_task_for_employee(
    employee_id: str,
    payload: CreateTaskRequest,
    current_user: dict[str, Any] = Depends(require_roles("HR", "ADMIN")),
) -> dict[str, Any]:
    db = get_db()
    emp_oid = parse_object_id(employee_id, "employee ID")
    emp = await db["employees"].find_one({"_id": emp_oid})
    if not emp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found.")

    now = datetime.now(timezone.utc)
    existing_count = await db["onboarding_tasks"].count_documents({"employee_id": employee_id})
    task_doc = {
        "employee_id": employee_id,
        "assigned_by": current_user["id"],
        "title": payload.title.strip(),
        "description": payload.description.strip(),
        "category": payload.category.strip() or "General",
        "priority": payload.priority,
        "status": "pending",
        "due_date": payload.due_date.strip(),
        "task_type": payload.task_type,
        "doc_type": payload.doc_type,
        "requires_hr_verification": payload.requires_hr_verification,
        "document_id": None,
        "submission_notes": "",
        "rejection_reason": "",
        "order_index": existing_count + 1,
        "completed_at": None,
        "created_at": now,
        "updated_at": now,
    }
    res = await db["onboarding_tasks"].insert_one(task_doc)
    task_id = str(res.inserted_id)
    await recalculate_employee_progress(db, employee_id)

    await create_notification(
        db,
        user_id=emp["user_id"],
        title="New Onboarding Task Assigned",
        message=f"Task '{payload.title.strip()}' is due by {payload.due_date}.",
        notif_type="task",
        link="/employee",
        event_key=f"task_assigned:{task_id}",
    )

    created = await db["onboarding_tasks"].find_one({"_id": res.inserted_id})
    return {"task": serialize_doc(created)}


async def _update_task_handler(
    db: Any,
    task_id: str,
    payload: UpdateTaskStatusRequest,
    current_user: dict[str, Any],
) -> dict[str, Any]:
    task_oid = parse_object_id(task_id, "task ID")
    task = await db["onboarding_tasks"].find_one({"_id": task_oid})
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found.")

    emp_id = task["employee_id"]
    role = current_user.get("role")

    if role == "EMPLOYEE":
        emp = await db["employees"].find_one({"user_id": current_user["id"]})
        if not emp or str(emp["_id"]) != emp_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You may only update your own onboarding tasks.",
            )
        if (task.get("requires_hr_verification") or task.get("task_type") == "document") and payload.status == "completed":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="HR verification is required before this document task can be marked completed.",
            )
        if task.get("task_type") == "document" and payload.status == "submitted" and not task.get("document_id"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Please upload a document before submitting this task.",
            )
        if task.get("task_type") == "personal_info" and payload.status == "completed":
            if not emp.get("personal_info_submitted") and not (
                (emp.get("address") or emp.get("current_address"))
                and (emp.get("emergency_contact") or emp.get("emergency_contact_phone"))
            ):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Please submit your personal information form before completing this task.",
                )
        if task.get("task_type") == "bank_details" and payload.status == "completed":
            if not emp.get("bank_details_submitted"):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Please submit your bank details form before completing this task.",
                )
            emp_docs = await db["documents"].find({"employee_id": emp_id}).to_list(length=100)
            bank_docs = [d for d in emp_docs if _canonical_doc_type(d.get("doc_type") or "") == "bank details"]
            if any(d.get("status") != "approved" for d in bank_docs):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Your uploaded bank proof document must be verified by HR before this task can be completed.",
                )
        if task.get("task_type") == "policy_ack" and payload.status == "completed":
            policy_sync = await sync_policy_acknowledgement_task(db, employee_id=emp_id)
            if policy_sync["published_count"] > 0 and not policy_sync["all_acknowledged"]:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Please read and explicitly acknowledge all published company policies before completing this task.",
                )
        if payload.status == "rejected":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Employees cannot mark tasks as rejected.",
            )
    elif role not in {"HR", "ADMIN"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not permitted to modify onboarding tasks.",
        )

    now = datetime.now(timezone.utc)
    updates: dict[str, Any] = {
        "status": payload.status,
        "updated_at": now,
        "completed_at": now if payload.status == "completed" else None,
    }
    if payload.submission_notes is not None:
        updates["submission_notes"] = payload.submission_notes.strip()
    if payload.rejection_reason is not None and role in {"HR", "ADMIN"}:
        updates["rejection_reason"] = payload.rejection_reason.strip()
    elif payload.status in {"submitted", "completed"}:
        updates["rejection_reason"] = ""

    await db["onboarding_tasks"].update_one({"_id": task_oid}, {"$set": updates})
    new_progress = await recalculate_employee_progress(db, emp_id)
    updated_task = await db["onboarding_tasks"].find_one({"_id": task_oid})

    await log_audit(
        db,
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        action="UPDATE_ONBOARDING_TASK",
        target_type="onboarding_task",
        target_id=task_id,
        details={"status": payload.status, "onboarding_progress": new_progress},
    )
    return {"task": serialize_doc(updated_task), "onboarding_progress": new_progress}


@router.put("/tasks/{task_id}")
async def put_onboarding_task(
    task_id: str,
    payload: UpdateTaskStatusRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    return await _update_task_handler(get_db(), task_id, payload, current_user)


@router.patch("/tasks/{task_id}")
async def patch_onboarding_task(
    task_id: str,
    payload: UpdateTaskStatusRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    return await _update_task_handler(get_db(), task_id, payload, current_user)


@router.put("/tasks/{task_id}/notes")
async def update_task_submission_notes(
    task_id: str,
    submission_notes: str = Body(..., embed=True, max_length=1000),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    db = get_db()
    task_oid = parse_object_id(task_id, "task ID")
    task = await db["onboarding_tasks"].find_one({"_id": task_oid})
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found.")

    role = current_user.get("role")
    if role == "EMPLOYEE":
        emp = await db["employees"].find_one({"user_id": current_user["id"]})
        if not emp or str(emp["_id"]) != task.get("employee_id"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You may only add notes to your own onboarding tasks.",
            )
    elif role not in {"HR", "ADMIN"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not permitted to update task notes.",
        )

    now = datetime.now(timezone.utc)
    cleaned_note = submission_notes.strip()
    await db["onboarding_tasks"].update_one(
        {"_id": task_oid},
        {"$set": {"submission_notes": cleaned_note, "updated_at": now}},
    )
    updated = await db["onboarding_tasks"].find_one({"_id": task_oid})
    return {"task": serialize_doc(updated)}
