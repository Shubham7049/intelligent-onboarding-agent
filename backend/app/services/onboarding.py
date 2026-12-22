"""Shared onboarding, checklist, secure document storage, and deadline-notification services."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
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
            "assigned_by_role": "SYSTEM",
            "assigned_by_name": "Onboarding Checklist",
            "is_custom": False,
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


async def validate_active_hr_user(db: Any, hr_id: str) -> dict[str, Any]:
    """Validate that hr_id refers to an existing, active user with role HR."""
    clean_hr_id = hr_id.strip() if hr_id else ""
    if not clean_hr_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="HR representative ID is required.",
        )
    hr_oid = parse_object_id(clean_hr_id, "HR user ID")
    hr_user = await db["users"].find_one({"_id": hr_oid, "role": "HR", "is_active": True})
    if not hr_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Assigned HR representative not found or not an active HR user.",
        )
    return hr_user


def assert_hr_or_admin_employee_access(emp: dict[str, Any], current_user: dict[str, Any]) -> None:
    """Enforce that ADMIN has org-wide access while HR can only access employees assigned to them."""
    role = current_user.get("role")
    if role == "ADMIN":
        return
    if role == "HR":
        hr_owner = str(emp.get("hr_id") or "").strip()
        caller_id = str(current_user.get("id") or "").strip()
        if not hr_owner or hr_owner != caller_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="HR representatives may only access employees assigned to them.",
            )
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Access denied. Required role: ADMIN or HR.",
    )


async def get_assigned_hr_recipients(db: Any, emp: dict[str, Any]) -> list[dict[str, Any]]:
    """Resolve active HR owner notification recipient(s); falls back to active Admins if unassigned."""
    hr_id = (emp.get("hr_id") or "").strip()
    if hr_id:
        try:
            hr_oid = parse_object_id(hr_id, "HR user ID")
            assigned_hr = await db["users"].find_one(
                {"_id": hr_oid, "role": "HR", "is_active": True}
            )
            if assigned_hr:
                return [assigned_hr]
        except HTTPException:
            pass
    return await db["users"].find({"role": "ADMIN", "is_active": True}).to_list(length=25)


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
    hr_id: str | None = None,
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

    now = datetime.now(timezone.utc)
    actor_role = actor.get("role")
    requested_hr_id = hr_id.strip() if hr_id else ""
    if actor_role == "HR":
        if requested_hr_id and requested_hr_id != actor["id"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="HR representatives cannot assign employees to another HR.",
            )
        clean_hr_id: str | None = actor["id"]
        hr_assigned_at: datetime | None = now
        hr_assigned_by: str | None = actor["id"]
    elif actor_role == "ADMIN":
        if requested_hr_id:
            hr_user = await validate_active_hr_user(db, requested_hr_id)
            clean_hr_id = str(hr_user["_id"])
            hr_assigned_at = now
            hr_assigned_by = actor["id"]
        else:
            clean_hr_id = None
            hr_assigned_at = None
            hr_assigned_by = None
    else:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only HR or Admin users can create employees.",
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
        "hr_id": clean_hr_id,
        "hr_assigned_at": hr_assigned_at,
        "hr_assigned_by": hr_assigned_by,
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
            "hr_id": clean_hr_id,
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


CANONICAL_DOC_STATUSES = {"pending", "approved", "rejected", "reupload_requested"}


def normalize_doc_status(raw: str | None) -> str:
    s = str(raw or "").strip().lower().replace("-", "_").replace(" ", "_")
    while "__" in s:
        s = s.replace("__", "_")
    if s in {"re_upload_requested", "reupload_requested"}:
        return "reupload_requested"
    if s in CANONICAL_DOC_STATUSES:
        return s
    return s or "pending"


def doc_status_query_filter(raw_filter: str | None) -> Any:
    if not raw_filter:
        return None
    canonical = normalize_doc_status(raw_filter)
    if canonical in {"all", "all_documents"}:
        return None
    variants_map = {
        "pending": ["pending", "PENDING", "Pending"],
        "approved": ["approved", "APPROVED", "Approved"],
        "rejected": ["rejected", "REJECTED", "Rejected"],
        "reupload_requested": [
            "reupload_requested",
            "REUPLOAD_REQUESTED",
            "re-upload_requested",
            "re-upload requested",
            "Re-upload Requested",
            "re_upload_requested",
        ],
    }
    variants = variants_map.get(canonical, [canonical])
    return {"$in": variants}


def _extract_upload_relative_candidate(
    stored_path_str: str | None, upload_root: Path
) -> tuple[Path | None, bool]:
    """Parse stored_path safely. Returns (candidate_inside_upload_root, is_legacy_upload_location)."""
    if not stored_path_str or not str(stored_path_str).strip():
        return None, False

    raw = str(stored_path_str).strip()
    if "\x00" in raw:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid document storage path.")

    win_parts = [p for p in PureWindowsPath(raw).parts if p not in ("", "/", "\\")]
    posix_parts = [p for p in PurePosixPath(raw).parts if p not in ("", "/")]
    if ".." in win_parts or ".." in posix_parts:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid document storage path.")

    basename = PureWindowsPath(raw).name if "\\" in raw else PurePosixPath(raw).name
    if not basename or basename in (".", ".."):
        return None, False

    # Case 1: relative filename or relative path (preferred portable storage format)
    if not PureWindowsPath(raw).is_absolute() and not raw.startswith("/"):
        direct_rel = (upload_root / Path(raw.replace("\\", "/"))).resolve()
        if direct_rel.is_relative_to(upload_root) and direct_rel.is_file():
            return direct_rel, True
        by_name = (upload_root / basename).resolve()
        if by_name.is_relative_to(upload_root):
            return by_name, True
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid document storage path.")

    # Case 2: absolute path created in current upload_root
    resolved_direct = Path(raw).resolve()
    if resolved_direct.is_relative_to(upload_root):
        return resolved_direct, True

    # Case 3: legacy cross-OS / relocated container upload path (e.g. C:\...\uploads\uuid.pdf or /opt/.../protected_storage/uploads/uuid.pdf)
    lower_parents = [p.lower() for p in (win_parts[:-1] if "\\" in raw else posix_parts[:-1])]
    looks_like_upload_dir = any(
        p == "uploads" or p == "protected_storage" or p.startswith(".test_uploads")
        for p in lower_parents
    )
    if looks_like_upload_dir:
        mapped = (upload_root / basename).resolve()
        if mapped.is_relative_to(upload_root) and mapped != upload_root:
            return mapped, True

    return None, False


def resolve_safe_stored_path(stored_path_str: str | None) -> Path:
    settings = get_settings()
    upload_root = settings.upload_path.resolve()
    candidate, recognized_upload = _extract_upload_relative_candidate(stored_path_str, upload_root)
    if not recognized_upload and stored_path_str and str(stored_path_str).strip():
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid document storage path.")
    if candidate is None or not candidate.exists() or not candidate.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Stored file not found on disk. It may have been cleared on server restart or uploaded from another host; please request a re-upload.",
        )
    return candidate


def safe_delete_stored_file(stored_path_str: str | None) -> None:
    if not stored_path_str:
        return
    settings = get_settings()
    upload_root = settings.upload_path.resolve()
    try:
        candidate, recognized = _extract_upload_relative_candidate(stored_path_str, upload_root)
    except HTTPException:
        return
    if recognized and candidate is not None and candidate.is_relative_to(upload_root) and candidate.is_file():
        candidate.unlink(missing_ok=True)


async def perform_document_verification(
    db: Any,
    *,
    document_id: str,
    decision: str,
    reason_text: str,
    current_user: dict[str, Any],
    audit_action: str = "VERIFY_DOCUMENT",
) -> dict[str, Any]:
    """Validate ownership & pending state, atomically verify a document, sync checklist, notify, and audit."""
    doc_oid = parse_object_id(document_id, "document ID")
    doc = await db["documents"].find_one({"_id": doc_oid})
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")

    doc_emp_id = str(doc.get("employee_id") or "").strip()
    emp = await db["employees"].find_one({"_id": parse_object_id(doc_emp_id, "employee ID")})
    if not emp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found.")
    assert_hr_or_admin_employee_access(emp, current_user)

    current_status = normalize_doc_status(doc.get("status"))
    if current_status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Document has already been reviewed (current status: '{current_status}'). Only pending documents can be verified.",
        )

    clean_decision = normalize_doc_status(decision)
    clean_reason = reason_text.strip()
    if clean_decision == "rejected" and not clean_reason:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A rejection reason is required when rejecting a document.",
        )

    prev_updated = (
        doc.get("updated_at").isoformat()
        if isinstance(doc.get("updated_at"), datetime)
        else str(doc.get("updated_at") or "0")
    )
    now = datetime.now(timezone.utc)
    update_res = await db["documents"].update_one(
        {"_id": doc_oid, "status": doc.get("status")},
        {
            "$set": {
                "status": clean_decision,
                "review_notes": clean_reason,
                "rejection_reason": clean_reason if clean_decision == "rejected" else "",
                "reviewed_by": current_user["id"],
                "reviewed_at": now,
                "updated_at": now,
            }
        },
    )
    if getattr(update_res, "modified_count", 1) == 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Document was already verified concurrently. Please refresh.",
        )

    updated_doc = await db["documents"].find_one({"_id": doc_oid})
    await sync_task_on_document_verification(
        db,
        doc=updated_doc,
        decision=clean_decision,
        reason=clean_reason,
    )

    is_approved = clean_decision == "approved"
    title = "Document Approved" if is_approved else "Document Rejected"
    msg = (
        f"Your document '{doc['title']}' was approved."
        if is_approved
        else f"Your document '{doc['title']}' was rejected. Reason: {clean_reason}"
    )
    await create_notification(
        db,
        user_id=emp["user_id"],
        title=title,
        message=msg,
        notif_type="document",
        link="/employee",
        event_key=f"doc_verify:{document_id}:{clean_decision}:{prev_updated}",
    )

    await log_audit(
        db,
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        action=audit_action,
        target_type="document",
        target_id=document_id,
        details={"status": clean_decision, "reason": clean_reason, "review_notes": clean_reason},
    )
    out = serialize_doc(updated_doc, exclude={"stored_path"})
    out["status"] = normalize_doc_status(out.get("status"))
    out["employee_name"] = emp.get("full_name", "")
    out["employee_email"] = emp.get("email", "")
    out["employee_department"] = emp.get("department", "")
    return out


DOC_TYPE_ALIASES = {
    "government id": "identity proof",
    "id proof": "identity proof",
    "education certificate": "educational certificates",
    "educational certificate": "educational certificates",
    "cancelled cheque": "bank details",
    "bank passbook": "bank details",
    "bank proof": "bank details",
    "bank details": "bank details",
}

CONFIDENTIAL_MANAGER_FIELDS = {
    "bank_details",
    "bank_details_submitted",
    "bank_name",
    "bank_account_last4",
    "bank_account_masked",
    "personal_email",
    "date_of_birth",
    "current_address",
    "permanent_address",
    "address",
    "emergency_contact",
    "emergency_contact_name",
    "emergency_contact_relationship",
    "emergency_contact_phone",
    "personal_info_submitted",
}


def _canonical_doc_type(doc_type: str) -> str:
    norm = re.sub(r"\s+", " ", (doc_type or "").strip().lower())
    return DOC_TYPE_ALIASES.get(norm, norm)


def mask_account_number(account_number: str) -> str:
    digits = re.sub(r"[\s-]+", "", account_number.strip())
    if len(digits) <= 4:
        return "XXXX" + digits
    return ("X" * max(4, len(digits) - 4)) + digits[-4:]


def hash_sensitive_value(raw_value: str) -> str:
    secret = get_settings().JWT_SECRET.encode("utf-8")
    return hmac.new(secret, raw_value.encode("utf-8"), hashlib.sha256).hexdigest()


def redact_employee_for_role(emp_dict: dict[str, Any] | None, role: str | None) -> dict[str, Any] | None:
    """Ensure bank account hashes/secrets are never returned, and confidential PII/financial info is stripped for Managers."""
    if emp_dict is None:
        return None
    cleaned = dict(emp_dict)
    cleaned.pop("activation_token_hash", None)

    bank_details = cleaned.get("bank_details")
    if isinstance(bank_details, dict):
        safe_bank = dict(bank_details)
        safe_bank.pop("account_number", None)
        safe_bank.pop("account_number_hash", None)
        cleaned["bank_details"] = safe_bank

    if role == "MANAGER":
        for field in CONFIDENTIAL_MANAGER_FIELDS:
            cleaned.pop(field, None)
    return cleaned


async def recompute_doc_task_status(
    db: Any,
    *,
    employee_id: str,
    doc_type: str,
    latest_document_id: str | None = None,
    submission_notes: str | None = None,
) -> None:
    """Recompute linked onboarding task state across all uploaded documents of that doc_type."""
    canonical_target = _canonical_doc_type(doc_type)
    if not canonical_target:
        return

    tasks = await db["onboarding_tasks"].find({"employee_id": employee_id}).to_list(length=100)
    target_task = None
    for task in tasks:
        task_doc_type = _canonical_doc_type(task.get("doc_type") or "")
        if task_doc_type and task_doc_type == canonical_target:
            target_task = task
            break
        if canonical_target == "bank details" and task.get("task_type") == "bank_details":
            target_task = task
            break

    if not target_task:
        return

    all_docs = await db["documents"].find({"employee_id": employee_id}).to_list(length=500)
    matching_docs = [
        d for d in all_docs if _canonical_doc_type(d.get("doc_type") or "") == canonical_target
    ]

    now = datetime.now(timezone.utc)
    rejected_docs = [d for d in matching_docs if normalize_doc_status(d.get("status")) == "rejected"]
    reupload_docs = [d for d in matching_docs if normalize_doc_status(d.get("status")) == "reupload_requested"]
    pending_docs = [d for d in matching_docs if normalize_doc_status(d.get("status")) == "pending"]
    approved_docs = [d for d in matching_docs if normalize_doc_status(d.get("status")) == "approved"]

    updates: dict[str, Any] = {"updated_at": now}
    if submission_notes is not None and submission_notes.strip():
        updates["submission_notes"] = submission_notes.strip()
    if latest_document_id:
        updates["document_id"] = latest_document_id

    if target_task.get("task_type") == "bank_details":
        emp_oid = parse_object_id(employee_id, "employee ID")
        emp = await db["employees"].find_one({"_id": emp_oid})
        bank_submitted = bool(emp and (emp.get("bank_details_submitted") or emp.get("bank_details")))
        if rejected_docs or reupload_docs:
            reasons = [
                f"{d.get('title', 'Bank Proof')}: {d.get('rejection_reason') or d.get('review_notes') or 'Rejected'}"
                for d in [*rejected_docs, *reupload_docs]
            ]
            updates["status"] = "rejected"
            updates["rejection_reason"] = "; ".join(reasons)
            updates["completed_at"] = None
        elif pending_docs or (matching_docs and not bank_submitted):
            updates["status"] = "submitted"
            updates["rejection_reason"] = ""
            updates["completed_at"] = None
        elif bank_submitted:
            updates["status"] = "completed"
            updates["rejection_reason"] = ""
            updates["completed_at"] = now
    else:
        if rejected_docs or reupload_docs:
            reasons = [
                f"{d.get('title', 'Document')}: {d.get('rejection_reason') or d.get('review_notes') or 'Rejected'}"
                for d in [*rejected_docs, *reupload_docs]
            ]
            updates["status"] = "rejected"
            updates["rejection_reason"] = "; ".join(reasons)
            updates["completed_at"] = None
        elif pending_docs:
            updates["status"] = "submitted"
            updates["rejection_reason"] = ""
            updates["completed_at"] = None
        elif approved_docs and len(approved_docs) == len(matching_docs):
            updates["status"] = "completed"
            updates["rejection_reason"] = ""
            updates["completed_at"] = now

    await db["onboarding_tasks"].update_one({"_id": target_task["_id"]}, {"$set": updates})
    await recalculate_employee_progress(db, employee_id)


async def sync_task_on_document_upload(
    db: Any,
    *,
    employee_id: str,
    doc_type: str,
    document_id: str,
    submission_notes: str | None = None,
) -> None:
    """When an employee uploads or re-uploads a document, update the linked task cleanly."""
    await recompute_doc_task_status(
        db,
        employee_id=employee_id,
        doc_type=doc_type,
        latest_document_id=document_id,
        submission_notes=submission_notes,
    )


async def sync_task_on_document_verification(
    db: Any,
    *,
    doc: dict[str, Any],
    decision: str,
    reason: str,
) -> None:
    """When HR approves/rejects a document, recompute the linked onboarding task and progress."""
    employee_id = doc["employee_id"]
    doc_id = str(doc["_id"])
    doc_type = doc.get("doc_type") or ""
    await recompute_doc_task_status(
        db,
        employee_id=employee_id,
        doc_type=doc_type,
        latest_document_id=doc_id,
    )


async def sync_policy_acknowledgement_task(
    db: Any,
    *,
    employee_id: str,
    submission_notes: str | None = None,
) -> dict[str, Any]:
    """Check whether employee has acknowledged all current versions of published policies and update task."""
    published = await db["policies"].find({"is_published": {"$ne": False}}).to_list(length=500)
    acks = await db["policy_acknowledgements"].find({"employee_id": employee_id}).to_list(length=1000)

    ack_keys = {(a.get("policy_id"), int(a.get("policy_version", 1))) for a in acks}
    pending_policies = []
    acknowledged_count = 0
    for p in published:
        pid = str(p["_id"])
        pver = int(p.get("version", 1))
        if (pid, pver) in ack_keys:
            acknowledged_count += 1
        else:
            pending_policies.append({"policy_id": pid, "title": p.get("title", "Policy"), "version": pver})

    all_acknowledged = len(published) > 0 and len(pending_policies) == 0

    tasks = await db["onboarding_tasks"].find({"employee_id": employee_id}).to_list(length=100)
    policy_task = next((t for t in tasks if t.get("task_type") == "policy_ack"), None)
    now = datetime.now(timezone.utc)
    if policy_task:
        updates: dict[str, Any] = {"updated_at": now}
        if submission_notes is not None and submission_notes.strip():
            updates["submission_notes"] = submission_notes.strip()
        if all_acknowledged:
            updates["status"] = "completed"
            updates["completed_at"] = now
            updates["rejection_reason"] = ""
        elif acknowledged_count > 0 and policy_task.get("status") == "pending":
            updates["status"] = "in_progress"
            updates["completed_at"] = None
        await db["onboarding_tasks"].update_one({"_id": policy_task["_id"]}, {"$set": updates})
        await recalculate_employee_progress(db, employee_id)

    return {
        "published_count": len(published),
        "acknowledged_count": acknowledged_count,
        "all_acknowledged": all_acknowledged,
        "pending_policies": pending_policies,
    }


STANDARD_TASK_TYPES = {"personal_info", "document", "bank_details", "policy_ack"}


def enrich_task_metadata(task_dict: dict[str, Any] | None) -> dict[str, Any] | None:
    """Attach task_origin, assigner attribution, and is_overdue flag with backward compatibility for legacy tasks."""
    if task_dict is None:
        return None
    item = dict(task_dict)
    due = str(item.get("due_date") or "")[:10]
    today = datetime.now(timezone.utc).date().isoformat()
    item["is_overdue"] = bool(due and due < today and item.get("status") != "completed")

    role = item.get("assigned_by_role")
    if not role:
        is_std = item.get("task_type") in STANDARD_TASK_TYPES and int(item.get("order_index") or 0) <= 6
        role = "SYSTEM" if is_std else "HR"
        item["assigned_by_role"] = role

    if "is_custom" not in item:
        item["is_custom"] = role != "SYSTEM"

    if not item.get("assigned_by_name"):
        item["assigned_by_name"] = "Onboarding Checklist" if role == "SYSTEM" else role.title()

    if role == "MANAGER":
        item["task_origin"] = "manager_custom"
    elif role == "HR":
        item["task_origin"] = "hr_custom"
    elif role == "ADMIN":
        item["task_origin"] = "admin_custom"
    else:
        item["task_origin"] = "standard"
    return item


async def create_custom_onboarding_task(
    db: Any,
    *,
    employee_id: str,
    payload: Any,
    current_user: dict[str, Any],
) -> dict[str, Any]:
    """Create a custom onboarding task with strict HR/Admin/Manager authorization."""
    role = current_user.get("role")
    if role not in {"HR", "ADMIN", "MANAGER"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not permitted to assign onboarding tasks.",
        )

    emp_oid = parse_object_id(employee_id, "employee ID")
    emp = await db["employees"].find_one({"_id": emp_oid})
    if not emp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found.")

    if role == "MANAGER" and emp.get("manager_id") != current_user["id"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Managers can only assign onboarding tasks to directly assigned employees.",
        )
    if role == "HR":
        assert_hr_or_admin_employee_access(emp, current_user)

    now = datetime.now(timezone.utc)
    existing_count = await db["onboarding_tasks"].count_documents({"employee_id": employee_id})
    actor_name = current_user.get("full_name") or role

    # Managers cannot create document verification tasks or bypass HR controls
    task_type = "manager_custom" if role == "MANAGER" else (payload.task_type or "general")
    doc_type = None if role == "MANAGER" else payload.doc_type
    requires_hr = False if role == "MANAGER" else bool(payload.requires_hr_verification)

    task_doc = {
        "employee_id": employee_id,
        "assigned_by": current_user["id"],
        "assigned_by_role": role,
        "assigned_by_name": actor_name,
        "is_custom": True,
        "title": payload.title.strip(),
        "description": payload.description.strip(),
        "category": payload.category.strip() or "General",
        "priority": payload.priority,
        "status": "pending",
        "due_date": payload.due_date.strip(),
        "task_type": task_type,
        "doc_type": doc_type,
        "requires_hr_verification": requires_hr,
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

    notif_title = (
        "New Manager Onboarding Task Assigned"
        if role == "MANAGER"
        else "New Onboarding Task Assigned"
    )
    notif_msg = (
        f"Your manager ({actor_name}) assigned '{task_doc['title']}' ({task_doc['category']}) due by {task_doc['due_date']}."
        if role == "MANAGER"
        else f"Task '{task_doc['title']}' is due by {task_doc['due_date']}."
    )
    await create_notification(
        db,
        user_id=emp["user_id"],
        title=notif_title,
        message=notif_msg,
        notif_type="task",
        link="/employee",
        event_key=f"task_assigned:{task_id}",
    )

    await log_audit(
        db,
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=role,
        action="MANAGER_ASSIGN_TASK" if role == "MANAGER" else f"{role}_ASSIGN_TASK",
        target_type="onboarding_task",
        target_id=task_id,
        details={
            "employee_id": employee_id,
            "title": task_doc["title"],
            "category": task_doc["category"],
            "priority": task_doc["priority"],
            "due_date": task_doc["due_date"],
        },
    )

    created = await db["onboarding_tasks"].find_one({"_id": res.inserted_id})
    return enrich_task_metadata(serialize_doc(created))
