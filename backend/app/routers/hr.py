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
    assert_hr_or_admin_employee_access,
    create_custom_onboarding_task,
    create_employee_with_account,
    doc_status_query_filter,
    enrich_task_metadata,
    normalize_doc_status,
    perform_document_verification,
    redact_employee_for_role,
    resolve_safe_stored_path,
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
async def list_employees(
    current_user: dict[str, Any] = Depends(require_roles("HR")),
) -> dict[str, Any]:
    db = get_db()
    employees = (
        await db["employees"]
        .find({"hr_id": current_user["id"]})
        .sort("created_at", -1)
        .to_list(length=500)
    )
    managers = await db["users"].find({"role": "MANAGER"}).to_list(length=200)
    manager_map = {str(m["_id"]): m["full_name"] for m in managers}

    emp_ids = [str(e["_id"]) for e in employees]
    tasks = (
        await db["onboarding_tasks"].find({"employee_id": {"$in": emp_ids}}).to_list(length=2000)
        if emp_ids
        else []
    )
    docs = (
        await db["documents"].find({"employee_id": {"$in": emp_ids}}).to_list(length=2000)
        if emp_ids
        else []
    )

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
        hr_id=payload.hr_id,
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
    current_user: dict[str, Any] = Depends(require_roles("HR")),
) -> dict[str, Any]:
    db = get_db()
    assigned_employees = (
        await db["employees"].find({"hr_id": current_user["id"]}).to_list(length=500)
    )
    emp_map = {str(e["_id"]): e for e in assigned_employees}

    if employee_id:
        if employee_id not in emp_map:
            emp_oid = parse_object_id(employee_id, "employee ID")
            emp = await db["employees"].find_one({"_id": emp_oid})
            if not emp:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found.")
            assert_hr_or_admin_employee_access(emp, current_user)
        target_ids = [employee_id]
    else:
        target_ids = list(emp_map.keys())

    if not target_ids:
        return {"tasks": []}

    query: dict[str, Any] = {"employee_id": {"$in": target_ids}}
    if status_filter:
        query["status"] = status_filter

    tasks = await db["onboarding_tasks"].find(query).sort("created_at", -1).to_list(length=1000)

    enriched = []
    for task in tasks:
        item = enrich_task_metadata(serialize_doc(task))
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
    if not payload.employee_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="employee_id is required.",
        )
    task = await create_custom_onboarding_task(
        get_db(),
        employee_id=payload.employee_id,
        payload=payload,
        current_user=current_user,
    )
    return {"task": task}


@router.get("/documents")
async def list_documents(
    status_filter: str | None = Query(default=None, alias="status"),
    current_user: dict[str, Any] = Depends(require_roles("HR")),
) -> dict[str, Any]:
    db = get_db()
    employees = await db["employees"].find({"hr_id": current_user["id"]}).to_list(length=500)
    emp_map = {str(e["_id"]): e for e in employees}
    if not emp_map:
        return {"documents": []}

    query: dict[str, Any] = {"employee_id": {"$in": list(emp_map.keys())}}
    status_clause = doc_status_query_filter(status_filter)
    if status_clause is not None:
        query["status"] = status_clause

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


@router.get("/documents/{doc_id}/download")
async def download_document_hr(
    doc_id: str,
    current_user: dict[str, Any] = Depends(require_roles("HR")),
):
    db = get_db()
    doc_oid = parse_object_id(doc_id, "document ID")
    doc = await db["documents"].find_one({"_id": doc_oid})
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")

    doc_emp_id = str(doc.get("employee_id") or "").strip()
    emp = await db["employees"].find_one({"_id": parse_object_id(doc_emp_id, "employee ID")})
    if not emp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found.")
    assert_hr_or_admin_employee_access(emp, current_user)

    safe_path = resolve_safe_stored_path(doc.get("stored_path"))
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
    updated = await perform_document_verification(
        get_db(),
        document_id=doc_id,
        decision=payload.status,
        reason_text=(payload.reason or payload.review_notes or "").strip(),
        current_user=current_user,
        audit_action="HR_REVIEW_DOCUMENT",
    )
    return {"document": updated}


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
async def get_onboarding_analytics(
    current_user: dict[str, Any] = Depends(require_roles("HR")),
) -> dict[str, Any]:
    db = get_db()
    employees = await db["employees"].find({"hr_id": current_user["id"]}).to_list(length=1000)
    emp_ids = [str(e["_id"]) for e in employees]
    tasks = (
        await db["onboarding_tasks"].find({"employee_id": {"$in": emp_ids}}).to_list(length=5000)
        if emp_ids
        else []
    )
    docs = (
        await db["documents"].find({"employee_id": {"$in": emp_ids}}).to_list(length=5000)
        if emp_ids
        else []
    )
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

    doc_status = {"pending": 0, "approved": 0, "rejected": 0, "reupload_requested": 0}
    for doc in docs:
        st = normalize_doc_status(doc.get("status"))
        doc_status[st] = doc_status.get(st, 0) + 1

    departments = [
        {
            "department": dept,
            "employee_count": len(scores),
            "avg_progress": round(sum(scores) / len(scores)),
        }
        for dept, scores in sorted(dept_map.items())
    ]

    today = datetime.now(timezone.utc).date().isoformat()
    new_joiners = [
        {
            "id": str(emp["_id"]),
            "full_name": emp.get("full_name", ""),
            "department": emp.get("department", ""),
            "designation": emp.get("designation") or emp.get("job_title", ""),
            "joining_date": emp.get("joining_date") or emp.get("start_date", ""),
            "onboarding_status": emp.get("onboarding_status", "not_started"),
            "onboarding_progress": emp.get("onboarding_progress", 0),
        }
        for emp in employees
        if ((emp.get("joining_date") or emp.get("start_date") or "")[:10] >= today)
    ]

    return {
        "summary": {
            "total_employees": total_employees,
            "average_progress": avg_progress,
            "total_tasks": len(tasks),
            "total_documents": len(docs),
            "total_policies": policies_count,
            "new_joiners_count": len(new_joiners),
            "in_progress_onboarding": emp_status.get("in_progress", 0),
            "completed_onboarding": emp_status.get("completed", 0),
            "pending_onboarding": emp_status.get("not_started", 0),
        },
        "employee_status": emp_status,
        "task_status": task_status,
        "document_status": doc_status,
        "departments": departments,
        "new_joiners": sorted(new_joiners, key=lambda x: x["joining_date"])[:10],
    }
