"""Shared onboarding, checklist, secure document storage, and deadline-notification services."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from bson import ObjectId
from fastapi import HTTPException, UploadFile, status
from pymongo.errors import DuplicateKeyError

from app.config import get_settings
from app.deps import parse_object_id
from app.models import serialize_doc
from app.security import hash_password
from app.services.audit import create_notification, log_audit, recalculate_employee_progress

ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".docx", ".txt"}
MAX_UPLOAD_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB

DEFAULT_ONBOARDING_TASKS = [
    {
        "title": "Complete personal information",
        "description": "Review and complete your phone number, address, and emergency contact details.",
        "category": "Profile",
        "priority": "high",
        "days_offset": 3,
        "task_type": "personal_info",
        "doc_type": None,
        "requires_hr_verification": False,
    },
    {
        "title": "Upload identity proof",
        "description": "Upload a valid government-issued photo ID (Passport, National ID, or Driver's License).",
        "category": "Documents",
        "priority": "high",
        "days_offset": 5,
        "task_type": "document",
        "doc_type": "Identity Proof",
        "requires_hr_verification": True,
    },
    {
        "title": "Upload address proof",
        "description": "Upload a recent utility bill, lease agreement, or bank statement showing your address.",
        "category": "Documents",
        "priority": "high",
        "days_offset": 5,
        "task_type": "document",
        "doc_type": "Address Proof",
        "requires_hr_verification": True,
    },
    {
        "title": "Upload educational certificates",
        "description": "Upload degree certificates or relevant academic transcripts for verification.",
        "category": "Documents",
        "priority": "medium",
        "days_offset": 7,
        "task_type": "document",
        "doc_type": "Educational Certificates",
        "requires_hr_verification": True,
    },
    {
        "title": "Submit bank details",
        "description": "Provide your payroll bank name and account verification details.",
        "category": "Payroll",
        "priority": "high",
        "days_offset": 7,
        "task_type": "bank_details",
        "doc_type": None,
        "requires_hr_verification": False,
    },
    {
        "title": "Read and acknowledge company policies",
        "description": "Review all company policies and confirm your acknowledgement.",
        "category": "Compliance",
        "priority": "medium",
        "days_offset": 7,
        "task_type": "policy_ack",
        "doc_type": None,
        "requires_hr_verification": False,
    },
]


def hash_setup_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _compute_due_date(joining_date_str: str, offset_days: int) -> str:
    try:
        base = datetime.strptime(joining_date_str[:10], "%Y-%m-%d").date()
    except ValueError:
        base = datetime.now(timezone.utc).date()
    return (base + timedelta(days=offset_days)).isoformat()


async def generate_default_onboarding_tasks(
    db: Any,
    *,
    employee_id: str,
    user_id: str,
    assigned_by: str,
    joining_date: str,
) -> list[dict[str, Any]]:
    now = datetime.now(timezone.utc)
    created_tasks: list[dict[str, Any]] = []
    for idx, template in enumerate(DEFAULT_ONBOARDING_TASKS, start=1):
        due_date = _compute_due_date(joining_date, template["days_offset"])
        doc = {
            "employee_id": employee_id,
            "assigned_by": assigned_by,
            "title": template["title"],
            "description": template["description"],
            "category": template["category"],
            "priority": template["priority"],
            "status": "pending",
            "due_date": due_date,
            "task_type": template["task_type"],
            "doc_type": template["doc_type"],
            "requires_hr_verification": template["requires_hr_verification"],
            "document_id": None,
            "submission_notes": "",
            "rejection_reason": "",
            "order_index": idx,
            "completed_at": None,
            "created_at": now,
            "updated_at": now,
        }
        res = await db["onboarding_tasks"].insert_one(doc)
        doc["_id"] = res.inserted_id
        created_tasks.append(doc)

    await recalculate_employee_progress(db, employee_id)
    await create_notification(
        db,
        user_id=user_id,
        title="New Onboarding Tasks Assigned",
        message=f"{len(created_tasks)} onboarding checklist tasks have been assigned to you.",
        notif_type="task",
        link="/employee",
        event_key=f"checklist_assigned:{employee_id}",
    )
    return created_tasks


async def create_employee_with_account(
    db: Any,
    *,
    actor: dict[str, Any],
    full_name: str,
    email: str,
    phone: str,
    department: str,
    designation: str,
    joining_date: str,
    location: str,
    manager_id: str | None,
    employment_status: str,
    initial_password: str | None,
) -> dict[str, Any]:
    clean_email = email.strip().lower()
    if await db["users"].find_one({"email": clean_email}):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user account with this email already exists.",
        )
    if await db["employees"].find_one({"email": clean_email}):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An employee profile with this email already exists.",
        )

    clean_manager_id = manager_id.strip() if manager_id else None
    if clean_manager_id:
        mgr_oid = parse_object_id(clean_manager_id, "manager ID")
        mgr = await db["users"].find_one({"_id": mgr_oid, "role": "MANAGER", "is_active": True})
        if not mgr:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Assigned manager not found or not an active MANAGER.",
            )

    now = datetime.now(timezone.utc)
    setup_token: str | None = None
    if initial_password:
        password_hash = hash_password(initial_password)
        is_active = True
        activation_token_hash = None
        activation_expires_at = None
    else:
        setup_token = secrets.token_urlsafe(24)
        password_hash = hash_password(secrets.token_urlsafe(32))
        is_active = False
        activation_token_hash = hash_setup_token(setup_token)
        activation_expires_at = now + timedelta(days=7)

    user_doc = {
        "email": clean_email,
        "full_name": full_name.strip(),
        "password_hash": password_hash,
        "role": "EMPLOYEE",
        "is_active": is_active,
        "activation_token_hash": activation_token_hash,
        "activation_expires_at": activation_expires_at,
        "created_at": now,
        "updated_at": now,
    }
    try:
        user_res = await db["users"].insert_one(user_doc)
    except DuplicateKeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user account with this email already exists.",
        ) from exc

    user_id_str = str(user_res.inserted_id)
    emp_doc = {
        "user_id": user_id_str,
        "full_name": full_name.strip(),
        "email": clean_email,
        "phone": phone.strip(),
        "department": department.strip(),
        "designation": designation.strip(),
        "job_title": designation.strip(),
        "location": location.strip() or "Remote",
        "joining_date": joining_date.strip(),
        "start_date": joining_date.strip(),
        "manager_id": clean_manager_id,
        "employment_status": employment_status.strip() or "onboarding",
        "address": "",
        "emergency_contact": "",
        "bank_name": "",
        "bank_account_last4": "",
        "onboarding_status": "not_started",
        "onboarding_progress": 0,
        "created_by": actor["id"],
        "created_at": now,
        "updated_at": now,
    }
    emp_res = await db["employees"].insert_one(emp_doc)
    employee_id_str = str(emp_res.inserted_id)

    tasks = await generate_default_onboarding_tasks(
        db,
        employee_id=employee_id_str,
        user_id=user_id_str,
        assigned_by=actor["id"],
        joining_date=joining_date.strip(),
    )

    if clean_manager_id:
        await create_notification(
            db,
            user_id=clean_manager_id,
            title="New Team Member Assigned",
            message=f"{full_name.strip()} ({designation.strip()}) was assigned to your team.",
            notif_type="team",
            link="/manager",
            event_key=f"manager_assigned:{clean_manager_id}:{employee_id_str}",
        )

    await log_audit(
        db,
        actor_id=actor["id"],
        actor_email=actor["email"],
        actor_role=actor["role"],
        action="CREATE_EMPLOYEE",
        target_type="employee",
        target_id=employee_id_str,
        details={
            "email": clean_email,
            "department": department.strip(),
            "designation": designation.strip(),
            "manager_id": clean_manager_id,
            "tasks_generated": len(tasks),
        },
    )

    created_emp = await db["employees"].find_one({"_id": emp_res.inserted_id})
    result: dict[str, Any] = {
        "employee": serialize_doc(created_emp),
        "tasks_generated": len(tasks),
        "account_status": "active" if is_active else "pending_activation",
    }
    if setup_token:
        # Development-only activation token so no password is ever returned or hardcoded
        result["dev_setup_token"] = setup_token
    return result


async def check_upcoming_task_deadlines(db: Any, *, employee_id: str, user_id: str) -> None:
    """Emit deduplicated deadline-approaching notifications for tasks due within 48 hours."""
    today = datetime.now(timezone.utc).date()
    threshold = today + timedelta(days=2)
    tasks = await db["onboarding_tasks"].find({"employee_id": employee_id}).to_list(length=200)
    for task in tasks:
        if task.get("status") in {"completed", "submitted"}:
            continue
        due_str = (task.get("due_date") or "")[:10]
        try:
            due_date = datetime.strptime(due_str, "%Y-%m-%d").date()
        except ValueError:
            continue
        if due_date <= threshold:
            task_id = str(task["_id"])
            await create_notification(
                db,
                user_id=user_id,
                title="Task Deadline Approaching",
                message=f"'{task.get('title')}' is due on {due_str}.",
                notif_type="deadline",
                link="/employee",
                event_key=f"deadline:{task_id}:{due_str}",
            )


def _validate_file_magic(ext: str, raw_bytes: bytes) -> bool:
    if ext == ".pdf":
        return raw_bytes.startswith(b"%PDF-")
    if ext == ".png":
        return raw_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in {".jpg", ".jpeg"}:
        return raw_bytes.startswith(b"\xff\xd8\xff")
    if ext == ".docx":
        return raw_bytes.startswith(b"PK\x03\x04")
    if ext == ".txt":
        if b"\x00" in raw_bytes:
            return False
        try:
            raw_bytes.decode("utf-8")
            return True
        except UnicodeDecodeError:
            return False
    return False


async def validate_and_store_upload(file: UploadFile) -> tuple[str, Path, str, int]:
    if not file.filename:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File name is missing.")

    if "\x00" in file.filename:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid filename.")

    raw_name = file.filename.replace("\\", "/")
    if ".." in raw_name.split("/"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid filename.")

    original_name = Path(raw_name).name
    ext = Path(original_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file extension '{ext}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty.")
    if len(raw_bytes) > MAX_UPLOAD_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File exceeds the 5 MB upload size limit.",
        )

    if not _validate_file_magic(ext, raw_bytes):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File content does not match the '{ext}' file type.",
        )

    settings = get_settings()
    upload_root = settings.upload_path.resolve()
    upload_root.mkdir(parents=True, exist_ok=True)

    safe_filename = f"{uuid4().hex}{ext}"
    target_path = (upload_root / safe_filename).resolve()
    if not target_path.is_relative_to(upload_root):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid storage path.")

    target_path.write_bytes(raw_bytes)
    return original_name, target_path, file.content_type or "application/octet-stream", len(raw_bytes)


def resolve_safe_stored_path(stored_path_str: str) -> Path:
    settings = get_settings()
    upload_root = settings.upload_path.resolve()
    candidate = Path(stored_path_str).resolve()
    if not candidate.is_relative_to(upload_root):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid document storage path.")
    if not candidate.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stored file not found on disk.")
    return candidate


def safe_delete_stored_file(stored_path_str: str | None) -> None:
    if not stored_path_str:
        return
    settings = get_settings()
    upload_root = settings.upload_path.resolve()
    candidate = Path(stored_path_str).resolve()
    if candidate.is_relative_to(upload_root) and candidate.is_file():
        candidate.unlink(missing_ok=True)


DOC_TYPE_ALIASES = {
    "government id": "identity proof",
    "id proof": "identity proof",
    "education certificate": "educational certificates",
    "educational certificate": "educational certificates",
}


def _canonical_doc_type(doc_type: str) -> str:
    norm = doc_type.strip().lower()
    return DOC_TYPE_ALIASES.get(norm, norm)


async def sync_task_on_document_upload(
    db: Any,
    *,
    employee_id: str,
    doc_type: str,
    document_id: str,
) -> None:
    """When an employee uploads a required proof document, mark the matching checklist task submitted."""
    tasks = await db["onboarding_tasks"].find({"employee_id": employee_id}).to_list(length=100)
    normalized_type = _canonical_doc_type(doc_type)
    now = datetime.now(timezone.utc)
    for task in tasks:
        task_doc_type = _canonical_doc_type(task.get("doc_type") or "")
        if task_doc_type and task_doc_type == normalized_type:
            await db["onboarding_tasks"].update_one(
                {"_id": task["_id"]},
                {
                    "$set": {
                        "status": "submitted",
                        "document_id": document_id,
                        "rejection_reason": "",
                        "updated_at": now,
                    }
                },
            )
            await recalculate_employee_progress(db, employee_id)
            return


async def sync_task_on_document_verification(
    db: Any,
    *,
    doc: dict[str, Any],
    decision: str,
    reason: str,
) -> None:
    """When HR approves/rejects a document, update the linked onboarding task and progress."""
    employee_id = doc["employee_id"]
    doc_id = str(doc["_id"])
    doc_type = _canonical_doc_type(doc.get("doc_type") or "")
    tasks = await db["onboarding_tasks"].find({"employee_id": employee_id}).to_list(length=100)
    now = datetime.now(timezone.utc)

    for task in tasks:
        matches_id = task.get("document_id") == doc_id
        matches_type = _canonical_doc_type(task.get("doc_type") or "") == doc_type and bool(doc_type)
        if matches_id or matches_type:
            if decision == "approved":
                updates = {
                    "status": "completed",
                    "document_id": doc_id,
                    "rejection_reason": "",
                    "completed_at": now,
                    "updated_at": now,
                }
            else:
                updates = {
                    "status": "rejected",
                    "document_id": doc_id,
                    "rejection_reason": reason,
                    "completed_at": None,
                    "updated_at": now,
                }
            await db["onboarding_tasks"].update_one({"_id": task["_id"]}, {"$set": updates})
            break

    await recalculate_employee_progress(db, employee_id)
