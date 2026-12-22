"""Employee-only routes: personal dashboard, task completion, document upload & status, policies."""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse

from app.db import get_db
from app.deps import parse_object_id, require_roles
from app.models import AcknowledgePolicyRequest, UpdateTaskStatusRequest, serialize_doc
from app.routers.onboarding import _update_task_handler
from app.services.audit import create_notification, log_audit
from app.services.onboarding import (
    check_upcoming_task_deadlines,
    enrich_task_metadata,
    get_assigned_hr_recipients,
    redact_employee_for_role,
    resolve_safe_stored_path,
    sync_policy_acknowledgement_task,
    sync_task_on_document_upload,
    validate_and_store_upload,
)

router = APIRouter(
    prefix="/employee",
    tags=["Employee"],
    dependencies=[Depends(require_roles("EMPLOYEE"))],
)


async def _get_my_employee(db: Any, user_id: str) -> dict[str, Any]:
    emp = await db["employees"].find_one({"user_id": user_id})
    if not emp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Employee profile not found for this account. Ask HR to create your profile.",
        )
    return emp


@router.get("/dashboard")
async def get_employee_dashboard(
    current_user: dict[str, Any] = Depends(require_roles("EMPLOYEE")),
) -> dict[str, Any]:
    db = get_db()
    emp = await _get_my_employee(db, current_user["id"])
    emp_id = str(emp["_id"])

    manager_info = None
    if emp.get("manager_id"):
        mgr_oid = parse_object_id(emp["manager_id"], "manager ID")
        mgr = await db["users"].find_one({"_id": mgr_oid})
        if mgr:
            manager_info = {"id": str(mgr["_id"]), "full_name": mgr["full_name"], "email": mgr["email"]}

    tasks = await db["onboarding_tasks"].find({"employee_id": emp_id}).to_list(length=500)
    await check_upcoming_task_deadlines(db, employee_id=emp_id, user_id=current_user["id"])
    docs = await db["documents"].find({"employee_id": emp_id}).to_list(length=500)
    published_policies = await db["policies"].find({"is_published": {"$ne": False}}).to_list(length=200)
    acks = await db["policy_acknowledgements"].find({"employee_id": emp_id}).to_list(length=500)
    ack_keys = {(a.get("policy_id"), int(a.get("policy_version", 1))) for a in acks}
    ack_count = sum(1 for p in published_policies if (str(p["_id"]), int(p.get("version", 1))) in ack_keys)

    return {
        "employee": redact_employee_for_role(serialize_doc(emp), "EMPLOYEE"),
        "manager": manager_info,
        "task_summary": {
            "total": len(tasks),
            "pending": sum(1 for t in tasks if t.get("status") == "pending"),
            "in_progress": sum(1 for t in tasks if t.get("status") == "in_progress"),
            "submitted": sum(1 for t in tasks if t.get("status") == "submitted"),
            "completed": sum(1 for t in tasks if t.get("status") == "completed"),
            "rejected": sum(1 for t in tasks if t.get("status") == "rejected"),
        },
        "document_summary": {
            "total": len(docs),
            "pending": sum(1 for d in docs if d.get("status") == "pending"),
            "approved": sum(1 for d in docs if d.get("status") == "approved"),
            "rejected": sum(1 for d in docs if d.get("status") == "rejected"),
        },
        "policies_count": len(published_policies),
        "policy_ack_summary": {
            "total": len(published_policies),
            "acknowledged": ack_count,
            "pending": max(0, len(published_policies) - ack_count),
            "all_acknowledged": len(published_policies) > 0 and ack_count == len(published_policies),
        },
    }


@router.get("/tasks")
async def list_my_tasks(
    current_user: dict[str, Any] = Depends(require_roles("EMPLOYEE")),
) -> dict[str, Any]:
    db = get_db()
    emp = await _get_my_employee(db, current_user["id"])
    tasks = (
        await db["onboarding_tasks"]
        .find({"employee_id": str(emp["_id"])})
        .sort("due_date", 1)
        .to_list(length=500)
    )
    return {"tasks": [enrich_task_metadata(serialize_doc(t)) for t in tasks]}


@router.patch("/tasks/{task_id}")
async def update_my_task_status(
    task_id: str,
    payload: UpdateTaskStatusRequest,
    current_user: dict[str, Any] = Depends(require_roles("EMPLOYEE")),
) -> dict[str, Any]:
    return await _update_task_handler(get_db(), task_id, payload, current_user)


@router.get("/documents")
async def list_my_documents(
    current_user: dict[str, Any] = Depends(require_roles("EMPLOYEE")),
) -> dict[str, Any]:
    db = get_db()
    emp = await _get_my_employee(db, current_user["id"])
    docs = (
        await db["documents"]
        .find({"employee_id": str(emp["_id"])})
        .sort("created_at", -1)
        .to_list(length=500)
    )
    return {"documents": [serialize_doc(d, exclude={"stored_path"}) for d in docs]}


@router.post("/documents", status_code=status.HTTP_201_CREATED)
async def upload_document(
    title: str = Form(..., min_length=2, max_length=120),
    doc_type: str = Form(..., min_length=2, max_length=60),
    submission_notes: str | None = Form(default=None, max_length=1000),
    file: UploadFile = File(...),
    current_user: dict[str, Any] = Depends(require_roles("EMPLOYEE")),
) -> dict[str, Any]:
    original_name, stored_path, mime_type, file_size = await validate_and_store_upload(file)
    db = get_db()
    emp = await _get_my_employee(db, current_user["id"])
    emp_id = str(emp["_id"])

    now = datetime.now(timezone.utc)
    note_clean = (submission_notes or "").strip()
    doc_record = {
        "employee_id": emp_id,
        "uploaded_by": current_user["id"],
        "title": title.strip(),
        "doc_type": doc_type.strip(),
        "file_name": original_name,
        "stored_path": stored_path.name,
        "mime_type": mime_type,
        "file_size": file_size,
        "submission_notes": note_clean,
        "status": "pending",
        "review_notes": "",
        "rejection_reason": "",
        "reviewed_by": None,
        "reviewed_at": None,
        "created_at": now,
        "updated_at": now,
    }
    res = await db["documents"].insert_one(doc_record)
    doc_id = str(res.inserted_id)
    created = await db["documents"].find_one({"_id": res.inserted_id})

    await sync_task_on_document_upload(
        db,
        employee_id=emp_id,
        doc_type=doc_type.strip(),
        document_id=doc_id,
        submission_notes=note_clean if note_clean else None,
    )

    hr_recipients = await get_assigned_hr_recipients(db, emp)
    for hr_user in hr_recipients:
        target_link = "/hr" if hr_user.get("role") == "HR" else "/admin"
        await create_notification(
            db,
            user_id=str(hr_user["_id"]),
            title="Document Submitted",
            message=f"{emp['full_name']} uploaded '{title.strip()}' ({doc_type.strip()}) for review.",
            notif_type="document",
            link=target_link,
            event_key=f"doc_submitted:{doc_id}:{now.isoformat()}:{hr_user['_id']}",
        )

    await log_audit(
        db,
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        action="EMPLOYEE_UPLOAD_DOCUMENT",
        target_type="document",
        target_id=doc_id,
        details={"title": title.strip(), "doc_type": doc_type.strip(), "file_name": original_name},
    )
    return {"document": serialize_doc(created, exclude={"stored_path"})}


@router.get("/documents/{doc_id}/download")
async def download_my_document(
    doc_id: str,
    current_user: dict[str, Any] = Depends(require_roles("EMPLOYEE")),
):
    db = get_db()
    emp = await _get_my_employee(db, current_user["id"])
    doc_oid = parse_object_id(doc_id, "document ID")
    doc = await db["documents"].find_one({"_id": doc_oid})
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    if str(doc.get("employee_id") or "").strip() != str(emp["_id"]):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    safe_path = resolve_safe_stored_path(doc.get("stored_path"))
    return FileResponse(
        path=str(safe_path),
        filename=doc["file_name"],
        media_type=doc.get("mime_type", "application/octet-stream"),
    )


@router.get("/policies")
async def list_company_policies(
    current_user: dict[str, Any] = Depends(require_roles("EMPLOYEE")),
) -> dict[str, Any]:
    db = get_db()
    emp = await _get_my_employee(db, current_user["id"])
    emp_id = str(emp["_id"])
    policies = (
        await db["policies"]
        .find({"is_published": {"$ne": False}})
        .sort("created_at", -1)
        .to_list(length=200)
    )
    acks = await db["policy_acknowledgements"].find({"employee_id": emp_id}).to_list(length=500)
    ack_map = {(a.get("policy_id"), int(a.get("policy_version", 1))): a for a in acks}

    enriched = []
    acknowledged_count = 0
    for p in policies:
        item = serialize_doc(p, exclude={"stored_path"})
        pver = int(p.get("version", 1))
        item["version"] = pver
        ack = ack_map.get((item["id"], pver))
        is_ack = ack is not None
        if is_ack:
            acknowledged_count += 1
        item["acknowledged"] = is_ack
        item["acknowledged_at"] = serialize_doc(ack).get("acknowledged_at") if ack else None
        item["acknowledgement_notes"] = ack.get("submission_notes", "") if ack else ""
        enriched.append(item)

    return {
        "policies": enriched,
        "acknowledgement_summary": {
            "total": len(enriched),
            "acknowledged": acknowledged_count,
            "pending": max(0, len(enriched) - acknowledged_count),
            "all_acknowledged": len(enriched) > 0 and acknowledged_count == len(enriched),
        },
    }


@router.post("/policies/acknowledge")
async def acknowledge_company_policy(
    payload: AcknowledgePolicyRequest,
    current_user: dict[str, Any] = Depends(require_roles("EMPLOYEE")),
) -> dict[str, Any]:
    db = get_db()
    emp = await _get_my_employee(db, current_user["id"])
    emp_id = str(emp["_id"])

    policy_oid = parse_object_id(payload.policy_id, "policy ID")
    policy = await db["policies"].find_one({"_id": policy_oid, "is_published": {"$ne": False}})
    if not policy:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Published policy not found.")

    policy_id = str(policy["_id"])
    policy_version = int(policy.get("version", 1))
    now = datetime.now(timezone.utc)
    note_clean = (payload.submission_notes or "").strip()

    await db["policy_acknowledgements"].update_one(
        {
            "employee_id": emp_id,
            "policy_id": policy_id,
            "policy_version": policy_version,
        },
        {
            "$set": {
                "employee_id": emp_id,
                "user_id": current_user["id"],
                "policy_id": policy_id,
                "policy_title": policy.get("title", "Company Policy"),
                "policy_version": policy_version,
                "acknowledged": True,
                "acknowledged_at": now,
                "submission_notes": note_clean,
                "updated_at": now,
            },
            "$setOnInsert": {"created_at": now},
        },
        upsert=True,
    )

    saved_ack = await db["policy_acknowledgements"].find_one(
        {"employee_id": emp_id, "policy_id": policy_id, "policy_version": policy_version}
    )
    sync_result = await sync_policy_acknowledgement_task(
        db,
        employee_id=emp_id,
        submission_notes=note_clean if note_clean else None,
    )

    hr_recipients = await get_assigned_hr_recipients(db, emp)
    for hr_user in hr_recipients:
        target_link = "/hr" if hr_user.get("role") == "HR" else "/admin"
        await create_notification(
            db,
            user_id=str(hr_user["_id"]),
            title="Policy Acknowledged" if not sync_result["all_acknowledged"] else "All Policies Acknowledged",
            message=(
                f"{emp['full_name']} acknowledged all published company policies."
                if sync_result["all_acknowledged"]
                else f"{emp['full_name']} acknowledged policy '{policy.get('title')}' (v{policy_version})."
            ),
            notif_type="policy",
            link=target_link,
            event_key=f"policy_ack:{emp_id}:{policy_id}:v{policy_version}:{hr_user['_id']}",
        )

    await log_audit(
        db,
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        action="EMPLOYEE_ACKNOWLEDGE_POLICY",
        target_type="policy_acknowledgement",
        target_id=str(saved_ack["_id"]) if saved_ack else policy_id,
        details={
            "policy_id": policy_id,
            "policy_version": policy_version,
            "all_acknowledged": sync_result["all_acknowledged"],
        },
    )

    updated_emp = await db["employees"].find_one({"_id": emp["_id"]})
    return {
        "acknowledgement": serialize_doc(saved_ack),
        "summary": sync_result,
        "onboarding_progress": updated_emp.get("onboarding_progress", 0),
    }
