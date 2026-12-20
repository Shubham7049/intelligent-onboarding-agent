"""HR-only employee management, onboarding tasks, document verification, policies, and analytics."""

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pymupdf
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from pymongo.errors import DuplicateKeyError

from app.config import get_settings
from app.db import get_db
from app.deps import parse_object_id, require_roles
from app.models import (
    CreateEmployeeRequest,
    CreatePolicyRequest,
    CreateTaskRequest,
    ReviewDocumentRequest,
    UpdateEmployeeRequest,
    serialize_doc,
)
from app.security import hash_password
from app.routers.employees import _apply_employee_update
from app.services.audit import create_notification, log_audit, recalculate_employee_progress
from app.services.onboarding import (
    create_employee_with_account,
    redact_employee_for_role,
    resolve_safe_stored_path,
    sync_task_on_document_verification,
)
from app.services.rag import delete_policy_from_index, index_policy_document

router = APIRouter(
    prefix="/hr",
    tags=["HR"],
    dependencies=[Depends(require_roles("HR"))],
)


@router.get("/managers")
async def list_managers() -> dict[str, Any]:
    db = get_db()
    managers = await db["users"].find({"role": "MANAGER", "is_active": True}).sort("full_name", 1).to_list(length=200)
    return {
        "managers": [
            {"id": str(m["_id"]), "full_name": m["full_name"], "email": m["email"]}
            for m in managers
        ]
    }


@router.get("/employees")
async def list_employees() -> dict[str, Any]:
    db = get_db()
    employees = await db["employees"].find({}).sort("created_at", -1).to_list(length=500)
    managers = await db["users"].find({"role": "MANAGER"}).to_list(length=200)
    manager_map = {str(m["_id"]): m["full_name"] for m in managers}

    tasks = await db["onboarding_tasks"].find({}).to_list(length=2000)
    docs = await db["documents"].find({}).to_list(length=2000)

    results = []
    for emp in employees:
        item = redact_employee_for_role(serialize_doc(emp), "HR")
        emp_id = item["id"]
        emp_tasks = [t for t in tasks if t.get("employee_id") == emp_id]
        emp_docs = [d for d in docs if d.get("employee_id") == emp_id]
        item["manager_name"] = manager_map.get(item.get("manager_id") or "", "Unassigned")
        item["task_stats"] = {
            "total": len(emp_tasks),
            "completed": sum(1 for t in emp_tasks if t.get("status") == "completed"),
        }
        item["document_stats"] = {
            "total": len(emp_docs),
            "pending": sum(1 for d in emp_docs if d.get("status") == "pending"),
            "approved": sum(1 for d in emp_docs if d.get("status") == "approved"),
        }
        results.append(item)

    return {"employees": results}


@router.post("/employees", status_code=status.HTTP_201_CREATED)
async def create_employee(
    payload: CreateEmployeeRequest,
    current_user: dict[str, Any] = Depends(require_roles("HR")),
) -> dict[str, Any]:
    designation = (payload.designation or payload.job_title or "").strip()
    joining_date = (payload.joining_date or payload.start_date or "").strip()
    if not designation or not joining_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Designation/job_title and joining_date/start_date are required.",
        )
    db = get_db()
    return await create_employee_with_account(
        db,
        actor=current_user,
        full_name=payload.full_name,
        email=payload.email,
        phone=payload.phone,
        department=payload.department,
        designation=designation,
        joining_date=joining_date,
        location=payload.location,
        manager_id=payload.manager_id,
        employment_status=payload.employment_status,
        initial_password=payload.initial_password,
    )


@router.patch("/employees/{employee_id}")
async def update_employee(
    employee_id: str,
    payload: UpdateEmployeeRequest,
    current_user: dict[str, Any] = Depends(require_roles("HR")),
) -> dict[str, Any]:
    return await _apply_employee_update(get_db(), employee_id, payload, current_user)


@router.get("/tasks")
async def list_tasks(
    employee_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
) -> dict[str, Any]:
    db = get_db()
    query: dict[str, Any] = {}
    if employee_id:
        query["employee_id"] = employee_id
    if status_filter:
        query["status"] = status_filter

    tasks = await db["onboarding_tasks"].find(query).sort("created_at", -1).to_list(length=1000)
    employees = await db["employees"].find({}).to_list(length=500)
    emp_map = {str(e["_id"]): e for e in employees}

    enriched = []
    for task in tasks:
        item = serialize_doc(task)
        emp = emp_map.get(item.get("employee_id", ""))
        item["employee_name"] = emp["full_name"] if emp else "Unknown"
        item["employee_department"] = emp["department"] if emp else ""
        enriched.append(item)

    return {"tasks": enriched}


@router.post("/tasks", status_code=status.HTTP_201_CREATED)
async def create_task(
    payload: CreateTaskRequest,
    current_user: dict[str, Any] = Depends(require_roles("HR")),
) -> dict[str, Any]:
    db = get_db()
    emp_oid = parse_object_id(payload.employee_id, "employee ID")
    emp = await db["employees"].find_one({"_id": emp_oid})
    if not emp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found.")

    now = datetime.now(timezone.utc)
    existing_count = await db["onboarding_tasks"].count_documents({"employee_id": payload.employee_id})
    task_doc = {
        "employee_id": payload.employee_id,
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
    created = await db["onboarding_tasks"].find_one({"_id": res.inserted_id})

    await recalculate_employee_progress(db, payload.employee_id)
    await create_notification(
        db,
        user_id=emp["user_id"],
        title="New Onboarding Task Assigned",
        message=f"Task '{payload.title}' is due by {payload.due_date}.",
        notif_type="task",
        link="/employee",
        event_key=f"task_assigned:{str(res.inserted_id)}",
    )
    await log_audit(
        db,
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        action="HR_ASSIGN_TASK",
        target_type="onboarding_task",
        target_id=str(res.inserted_id),
        details={"employee_id": payload.employee_id, "title": payload.title},
    )
    return {"task": serialize_doc(created)}


@router.get("/documents")
async def list_documents(status_filter: str | None = Query(default=None, alias="status")) -> dict[str, Any]:
    db = get_db()
    query: dict[str, Any] = {}
    if status_filter:
        query["status"] = status_filter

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


@router.get("/documents/{doc_id}/download")
async def download_document_hr(doc_id: str):
    db = get_db()
    doc_oid = parse_object_id(doc_id, "document ID")
    doc = await db["documents"].find_one({"_id": doc_oid})
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")

    safe_path = resolve_safe_stored_path(doc["stored_path"])
    return FileResponse(
        path=str(safe_path),
        filename=doc["file_name"],
        media_type=doc.get("mime_type", "application/octet-stream"),
    )


@router.patch("/documents/{doc_id}/review")
async def review_document(
    doc_id: str,
    payload: ReviewDocumentRequest,
    current_user: dict[str, Any] = Depends(require_roles("HR")),
) -> dict[str, Any]:
    db = get_db()
    doc_oid = parse_object_id(doc_id, "document ID")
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
    updated = await db["documents"].find_one({"_id": doc_oid})
    await sync_task_on_document_verification(
        db,
        doc=updated,
        decision=payload.status,
        reason=reason_text,
    )

    emp_oid = parse_object_id(doc["employee_id"], "employee ID")
    emp = await db["employees"].find_one({"_id": emp_oid})
    if emp:
        is_approved = payload.status == "approved"
        await create_notification(
            db,
            user_id=emp["user_id"],
            title="Document Approved" if is_approved else "Document Rejected",
            message=(
                f"Your document '{doc['title']}' was approved."
                if is_approved
                else f"Your document '{doc['title']}' was rejected. Reason: {reason_text}"
            ),
            notif_type="document",
            link="/employee",
            event_key=f"doc_verify:{doc_id}:{payload.status}:{prev_updated}",
        )

    await log_audit(
        db,
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        action="HR_REVIEW_DOCUMENT",
        target_type="document",
        target_id=doc_id,
        details={"status": payload.status, "review_notes": reason_text},
    )
    return {"document": serialize_doc(updated, exclude={"stored_path"})}


@router.get("/policies")
async def list_policies() -> dict[str, Any]:
    db = get_db()
    policies = await db["policies"].find({}).sort("created_at", -1).to_list(length=200)
    return {"policies": [serialize_doc(p, exclude={"stored_path"}) for p in policies]}


@router.post("/policies", status_code=status.HTTP_201_CREATED)
async def create_policy(
    payload: CreatePolicyRequest,
    current_user: dict[str, Any] = Depends(require_roles("HR")),
) -> dict[str, Any]:
    db = get_db()
    now = datetime.now(timezone.utc)
    policy_doc = {
        "title": payload.title.strip(),
        "category": payload.category.strip() or "General",
        "content": payload.content.strip(),
        "version": payload.version,
        "source_type": "text",
        "is_published": payload.is_published,
        "created_by": current_user["id"],
        "created_at": now,
        "updated_at": now,
    }
    res = await db["policies"].insert_one(policy_doc)
    policy_id = str(res.inserted_id)

    chunks_indexed = (
        index_policy_document(
            policy_id=policy_id,
            title=policy_doc["title"],
            category=policy_doc["category"],
            content=policy_doc["content"],
            source_name=policy_doc["title"],
        )
        if payload.is_published
        else 0
    )

    created = await db["policies"].find_one({"_id": res.inserted_id})
    await log_audit(
        db,
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        action="HR_CREATE_POLICY",
        target_type="policy",
        target_id=policy_id,
        details={
            "title": policy_doc["title"],
            "is_published": payload.is_published,
            "chunks_indexed": chunks_indexed,
        },
    )
    return {"policy": serialize_doc(created), "chunks_indexed": chunks_indexed}


@router.post("/policies/upload-pdf", status_code=status.HTTP_201_CREATED)
async def upload_policy_pdf(
    title: str = Form(...),
    category: str = Form("General"),
    is_published: bool = Form(True),
    file: UploadFile = File(...),
    current_user: dict[str, Any] = Depends(require_roles("HR")),
) -> dict[str, Any]:
    if not file.filename or "\x00" in file.filename:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid PDF filename.")

    raw_name = file.filename.replace("\\", "/")
    if ".." in raw_name.split("/") or not raw_name.lower().endswith(".pdf"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only valid PDF files are supported.")

    raw_bytes = await file.read()
    if not raw_bytes or not raw_bytes.startswith(b"%PDF-"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is not a valid PDF document.")
    if len(raw_bytes) > 15 * 1024 * 1024:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="PDF file exceeds 15 MB limit.")

    try:
        pdf_doc = pymupdf.open(stream=raw_bytes, filetype="pdf")
        extracted_pages = [page.get_text("text").strip() for page in pdf_doc]
        pdf_doc.close()
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unable to extract text from PDF.") from exc

    content = "\n\n".join(p for p in extracted_pages if p)
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="PDF contains no extractable text.")

    from uuid import uuid4

    settings = get_settings()
    upload_root = settings.upload_path.resolve()
    upload_root.mkdir(parents=True, exist_ok=True)
    orig_name = Path(raw_name).name
    safe_name = f"policy_{uuid4().hex}.pdf"
    stored_path = (upload_root / safe_name).resolve()
    if not stored_path.is_relative_to(upload_root):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid storage path.")
    stored_path.write_bytes(raw_bytes)

    db = get_db()
    now = datetime.now(timezone.utc)
    policy_doc = {
        "title": title.strip(),
        "category": category.strip() or "General",
        "content": content,
        "version": 1,
        "source_type": "pdf",
        "file_name": orig_name,
        "stored_path": str(stored_path),
        "is_published": is_published,
        "created_by": current_user["id"],
        "created_at": now,
        "updated_at": now,
    }
    res = await db["policies"].insert_one(policy_doc)
    policy_id = str(res.inserted_id)

    chunks_indexed = (
        index_policy_document(
            policy_id=policy_id,
            title=policy_doc["title"],
            category=policy_doc["category"],
            content=content,
            source_name=orig_name,
        )
        if is_published
        else 0
    )

    created = await db["policies"].find_one({"_id": res.inserted_id})
    await log_audit(
        db,
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        action="HR_UPLOAD_POLICY_PDF",
        target_type="policy",
        target_id=policy_id,
        details={
            "title": policy_doc["title"],
            "is_published": is_published,
            "chunks_indexed": chunks_indexed,
        },
    )
    return {"policy": serialize_doc(created, exclude={"stored_path"}), "chunks_indexed": chunks_indexed}


@router.patch("/policies/{policy_id}/publish")
async def toggle_policy_publish(
    policy_id: str,
    is_published: bool = Query(...),
    current_user: dict[str, Any] = Depends(require_roles("HR")),
) -> dict[str, Any]:
    db = get_db()
    oid = parse_object_id(policy_id, "policy ID")
    policy = await db["policies"].find_one({"_id": oid})
    if not policy:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Policy not found.")

    await db["policies"].update_one(
        {"_id": oid},
        {"$set": {"is_published": is_published, "updated_at": datetime.now(timezone.utc)}},
    )
    if is_published:
        chunks_indexed = index_policy_document(
            policy_id=policy_id,
            title=policy.get("title", "Policy"),
            category=policy.get("category", "General"),
            content=policy.get("content", ""),
            source_name=policy.get("file_name") or policy.get("title"),
        )
    else:
        delete_policy_from_index(policy_id)
        chunks_indexed = 0

    updated = await db["policies"].find_one({"_id": oid})
    await log_audit(
        db,
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        action="HR_TOGGLE_POLICY_PUBLISH",
        target_type="policy",
        target_id=policy_id,
        details={"is_published": is_published, "chunks_indexed": chunks_indexed},
    )
    return {"policy": serialize_doc(updated, exclude={"stored_path"}), "chunks_indexed": chunks_indexed}


@router.delete("/policies/{policy_id}")
async def delete_policy(
    policy_id: str,
    current_user: dict[str, Any] = Depends(require_roles("HR")),
) -> dict[str, str]:
    db = get_db()
    oid = parse_object_id(policy_id, "policy ID")
    policy = await db["policies"].find_one({"_id": oid})
    if not policy:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Policy not found.")

    delete_policy_from_index(policy_id)
    stored_path = policy.get("stored_path")
    if stored_path:
        try:
            Path(stored_path).unlink(missing_ok=True)
        except Exception:
            pass
    await db["policies"].delete_one({"_id": oid})

    await log_audit(
        db,
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        action="HR_DELETE_POLICY",
        target_type="policy",
        target_id=policy_id,
        details={"title": policy.get("title")},
    )
    return {"message": "Policy deleted successfully."}


@router.get("/analytics")
async def get_onboarding_analytics() -> dict[str, Any]:
    db = get_db()
    employees = await db["employees"].find({}).to_list(length=1000)
    tasks = await db["onboarding_tasks"].find({}).to_list(length=5000)
    docs = await db["documents"].find({}).to_list(length=5000)
    policies_count = await db["policies"].count_documents({})

    total_employees = len(employees)
    avg_progress = (
        round(sum(e.get("onboarding_progress", 0) for e in employees) / total_employees)
        if total_employees
        else 0
    )

    emp_status = {"not_started": 0, "in_progress": 0, "completed": 0}
    dept_map: dict[str, list[int]] = {}
    for emp in employees:
        st = emp.get("onboarding_status", "not_started")
        emp_status[st] = emp_status.get(st, 0) + 1
        dept = emp.get("department", "General")
        dept_map.setdefault(dept, []).append(emp.get("onboarding_progress", 0))

    task_status = {"pending": 0, "in_progress": 0, "submitted": 0, "completed": 0, "rejected": 0}
    for task in tasks:
        st = task.get("status", "pending")
        task_status[st] = task_status.get(st, 0) + 1

    doc_status = {"pending": 0, "approved": 0, "rejected": 0}
    for doc in docs:
        st = doc.get("status", "pending")
        doc_status[st] = doc_status.get(st, 0) + 1

    departments = [
        {
            "department": dept,
            "employee_count": len(scores),
            "avg_progress": round(sum(scores) / len(scores)),
        }
        for dept, scores in sorted(dept_map.items())
    ]

    return {
        "summary": {
            "total_employees": total_employees,
            "average_progress": avg_progress,
            "total_tasks": len(tasks),
            "total_documents": len(docs),
            "total_policies": policies_count,
        },
        "employee_status": emp_status,
        "task_status": task_status,
        "document_status": doc_status,
        "departments": departments,
    }
