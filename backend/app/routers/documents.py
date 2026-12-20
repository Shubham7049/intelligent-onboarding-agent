"""Document management & HR verification REST APIs (/api/v1/documents)."""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse

from app.db import get_db
from app.deps import get_current_user, parse_object_id, require_roles
from app.models import ReviewDocumentRequest, serialize_doc
from app.services.audit import create_notification, log_audit
from app.services.onboarding import (
    resolve_safe_stored_path,
    safe_delete_stored_file,
    sync_task_on_document_upload,
    sync_task_on_document_verification,
    validate_and_store_upload,
)

router = APIRouter(prefix="/documents", tags=["Documents"])


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_or_reupload_document(
    title: str = Form(..., min_length=2, max_length=120),
    doc_type: str = Form(..., min_length=2, max_length=60),
    replace_document_id: str | None = Form(default=None),
    submission_notes: str | None = Form(default=None, max_length=1000),
    file: UploadFile = File(...),
    current_user: dict[str, Any] = Depends(require_roles("EMPLOYEE")),
) -> dict[str, Any]:
    db = get_db()
    emp = await db["employees"].find_one({"user_id": current_user["id"]})
    if not emp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee profile not found.")
    emp_id = str(emp["_id"])

    original_name, stored_path, mime_type, file_size = await validate_and_store_upload(file)
    now = datetime.now(timezone.utc)

    if replace_document_id:
        rep_oid = parse_object_id(replace_document_id, "document ID")
        existing = await db["documents"].find_one({"_id": rep_oid})
        if not existing:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document to replace not found.")
        if existing.get("employee_id") != emp_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")
        if existing.get("status") != "rejected":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Only rejected documents can be re-uploaded in place.",
            )

        old_stored_path = existing.get("stored_path")
        note_clean = (submission_notes or "").strip()
        await db["documents"].update_one(
            {"_id": rep_oid},
            {
                "$set": {
                    "title": title.strip(),
                    "doc_type": doc_type.strip(),
                    "file_name": original_name,
                    "stored_path": str(stored_path),
                    "mime_type": mime_type,
                    "file_size": file_size,
                    "submission_notes": note_clean,
                    "status": "pending",
                    "review_notes": "",
                    "rejection_reason": "",
                    "reviewed_by": None,
                    "reviewed_at": None,
                    "updated_at": now,
                }
            },
        )
        safe_delete_stored_file(old_stored_path)
        doc_id = str(rep_oid)
        action_name = "EMPLOYEE_REUPLOAD_DOCUMENT"
    else:
        note_clean = (submission_notes or "").strip()
        res = await db["documents"].insert_one(
            {
                "employee_id": emp_id,
                "uploaded_by": current_user["id"],
                "title": title.strip(),
                "doc_type": doc_type.strip(),
                "file_name": original_name,
                "stored_path": str(stored_path),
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
        )
        doc_id = str(res.inserted_id)
        action_name = "EMPLOYEE_UPLOAD_DOCUMENT"

    await sync_task_on_document_upload(
        db,
        employee_id=emp_id,
        doc_type=doc_type.strip(),
        document_id=doc_id,
        submission_notes=note_clean if note_clean else None,
    )

    hr_users = await db["users"].find({"role": "HR", "is_active": True}).to_list(length=50)
    for hr_user in hr_users:
        await create_notification(
            db,
            user_id=str(hr_user["_id"]),
            title="Document Submitted",
            message=f"{emp['full_name']} submitted '{title.strip()}' ({doc_type.strip()}) for review.",
            notif_type="document",
            link="/hr",
            event_key=f"doc_submitted:{doc_id}:{now.isoformat()}:{hr_user['_id']}",
        )

    await log_audit(
        db,
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        action=action_name,
        target_type="document",
        target_id=doc_id,
        details={"title": title.strip(), "doc_type": doc_type.strip(), "file_name": original_name},
    )
    saved = await db["documents"].find_one({"_id": parse_object_id(doc_id, "document ID")})
    return {"document": serialize_doc(saved, exclude={"stored_path"})}


@router.get("/my-documents")
async def list_my_documents(
    current_user: dict[str, Any] = Depends(require_roles("EMPLOYEE")),
) -> dict[str, Any]:
    db = get_db()
    emp = await db["employees"].find_one({"user_id": current_user["id"]})
    if not emp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee profile not found.")
    docs = (
        await db["documents"]
        .find({"employee_id": str(emp["_id"])})
        .sort("created_at", -1)
        .to_list(length=500)
    )
    return {"documents": [serialize_doc(d, exclude={"stored_path"}) for d in docs]}


@router.get("")
async def list_all_documents(
    status_filter: str | None = Query(default=None, alias="status"),
    employee_id: str | None = Query(default=None),
    _current_user: dict[str, Any] = Depends(require_roles("HR", "ADMIN")),
) -> dict[str, Any]:
    db = get_db()
    query: dict[str, Any] = {}
    if status_filter:
        query["status"] = status_filter.strip().lower()
    if employee_id:
        query["employee_id"] = employee_id

    docs = await db["documents"].find(query).sort("created_at", -1).to_list(length=1000)
    employees = await db["employees"].find({}).to_list(length=500)
    emp_map = {str(e["_id"]): e for e in employees}

    enriched = []
    for doc in docs:
        item = serialize_doc(doc, exclude={"stored_path"})
        emp = emp_map.get(item.get("employee_id", ""))
        item["employee_name"] = emp["full_name"] if emp else "Unknown"
        item["employee_email"] = emp["email"] if emp else ""
        item["employee_department"] = emp["department"] if emp else ""
        enriched.append(item)

    return {"documents": enriched}


@router.get("/{document_id}/download")
async def download_document_authenticated(
    document_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    db = get_db()
    doc_oid = parse_object_id(document_id, "document ID")
    doc = await db["documents"].find_one({"_id": doc_oid})
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")

    role = current_user.get("role")
    if role == "EMPLOYEE":
        emp = await db["employees"].find_one({"user_id": current_user["id"]})
        if not emp or str(emp["_id"]) != doc.get("employee_id"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")
    elif role not in {"HR", "ADMIN"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only HR/Admin or the owning employee can download confidential onboarding documents.",
        )

    safe_path = resolve_safe_stored_path(doc["stored_path"])
    return FileResponse(
        path=str(safe_path),
        filename=doc["file_name"],
        media_type=doc.get("mime_type", "application/octet-stream"),
    )


@router.put("/{document_id}/verify")
async def verify_document(
    document_id: str,
    payload: ReviewDocumentRequest,
    current_user: dict[str, Any] = Depends(require_roles("HR", "ADMIN")),
) -> dict[str, Any]:
    db = get_db()
    doc_oid = parse_object_id(document_id, "document ID")
    doc = await db["documents"].find_one({"_id": doc_oid})
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")

    reason_text = (payload.reason or payload.review_notes or "").strip()
    if payload.status == "rejected" and not reason_text:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A rejection reason is required when rejecting a document.",
        )

    prev_updated = doc.get("updated_at").isoformat() if isinstance(doc.get("updated_at"), datetime) else str(doc.get("updated_at") or "0")
    now = datetime.now(timezone.utc)
    await db["documents"].update_one(
        {"_id": doc_oid},
        {
            "$set": {
                "status": payload.status,
                "review_notes": reason_text,
                "rejection_reason": reason_text if payload.status == "rejected" else "",
                "reviewed_by": current_user["id"],
                "reviewed_at": now,
                "updated_at": now,
            }
        },
    )
    updated_doc = await db["documents"].find_one({"_id": doc_oid})
    await sync_task_on_document_verification(
        db,
        doc=updated_doc,
        decision=payload.status,
        reason=reason_text,
    )

    emp = await db["employees"].find_one({"_id": parse_object_id(doc["employee_id"], "employee ID")})
    if emp:
        is_approved = payload.status == "approved"
        title = "Document Approved" if is_approved else "Document Rejected"
        msg = (
            f"Your document '{doc['title']}' was approved."
            if is_approved
            else f"Your document '{doc['title']}' was rejected. Reason: {reason_text}"
        )
        await create_notification(
            db,
            user_id=emp["user_id"],
            title=title,
            message=msg,
            notif_type="document",
            link="/employee",
            event_key=f"doc_verify:{document_id}:{payload.status}:{prev_updated}",
        )

    await log_audit(
        db,
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        action="VERIFY_DOCUMENT",
        target_type="document",
        target_id=document_id,
        details={"status": payload.status, "reason": reason_text},
    )
    return {"document": serialize_doc(updated_doc, exclude={"stored_path"})}
