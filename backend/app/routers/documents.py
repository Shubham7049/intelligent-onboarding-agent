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
    assert_hr_or_admin_employee_access,
    doc_status_query_filter,
    get_assigned_hr_recipients,
    normalize_doc_status,
    perform_document_verification,
    resolve_safe_stored_path,
    safe_delete_stored_file,
    sync_task_on_document_upload,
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
        if normalize_doc_status(existing.get("status")) not in {"rejected", "reupload_requested"}:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Only rejected or re-upload-requested documents can be re-uploaded in place.",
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
                    "stored_path": stored_path.name,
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

    hr_recipients = await get_assigned_hr_recipients(db, emp)
    for hr_user in hr_recipients:
        target_link = "/hr" if hr_user.get("role") == "HR" else "/admin"
        await create_notification(
            db,
            user_id=str(hr_user["_id"]),
            title="Document Submitted",
            message=f"{emp['full_name']} submitted '{title.strip()}' ({doc_type.strip()}) for review.",
            notif_type="document",
            link=target_link,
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
    current_user: dict[str, Any] = Depends(require_roles("HR", "ADMIN")),
) -> dict[str, Any]:
    db = get_db()
    role = current_user.get("role")
    emp_query = {"hr_id": current_user["id"]} if role == "HR" else {}
    employees = await db["employees"].find(emp_query).to_list(length=1000)
    emp_map = {str(e["_id"]): e for e in employees}

    query: dict[str, Any] = {}
    status_clause = doc_status_query_filter(status_filter)
    if status_clause is not None:
        query["status"] = status_clause

    if employee_id:
        if role == "HR" and employee_id not in emp_map:
            emp_oid = parse_object_id(employee_id, "employee ID")
            emp = await db["employees"].find_one({"_id": emp_oid})
            if not emp:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found.")
            assert_hr_or_admin_employee_access(emp, current_user)
        query["employee_id"] = employee_id
    elif role == "HR":
        if not emp_map:
            return {"documents": []}
        query["employee_id"] = {"$in": list(emp_map.keys())}

    docs = await db["documents"].find(query).sort("created_at", -1).to_list(length=1000)

    enriched = []
    for doc in docs:
        item = serialize_doc(doc, exclude={"stored_path"})
        item["status"] = normalize_doc_status(item.get("status"))
        emp = emp_map.get(str(item.get("employee_id") or ""))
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

    doc_emp_id = str(doc.get("employee_id") or "").strip()
    role = current_user.get("role")
    if role == "EMPLOYEE":
        emp = await db["employees"].find_one({"user_id": current_user["id"]})
        if not emp or str(emp["_id"]) != doc_emp_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")
    elif role in {"HR", "ADMIN"}:
        emp = await db["employees"].find_one({"_id": parse_object_id(doc_emp_id, "employee ID")})
        if not emp:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found.")
        assert_hr_or_admin_employee_access(emp, current_user)
    else:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only HR/Admin or the owning employee can download confidential onboarding documents.",
        )

    safe_path = resolve_safe_stored_path(doc.get("stored_path"))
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
    updated_doc = await perform_document_verification(
        get_db(),
        document_id=document_id,
        decision=payload.status,
        reason_text=(payload.reason or payload.review_notes or "").strip(),
        current_user=current_user,
        audit_action="VERIFY_DOCUMENT",
    )
    return {"document": updated_doc}
