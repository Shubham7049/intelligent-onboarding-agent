"""Manager-only routes strictly scoped to employees assigned to the current manager."""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from app.db import get_db
from app.deps import parse_object_id, require_roles
from app.models import CreateTaskRequest, serialize_doc
from app.services.onboarding import (
    create_custom_onboarding_task,
    enrich_task_metadata,
    redact_employee_for_role,
)

router = APIRouter(
    prefix="/manager",
    tags=["Manager"],
    dependencies=[Depends(require_roles("MANAGER"))],
)


@router.get("/employees")
async def get_assigned_employees(
    current_user: dict[str, Any] = Depends(require_roles("MANAGER")),
) -> dict[str, Any]:
    db = get_db()
    manager_id = current_user["id"]
    employees = await db["employees"].find({"manager_id": manager_id}).sort("full_name", 1).to_list(length=500)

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

    today = datetime.now(timezone.utc).date().isoformat()
    results = []
    for emp in employees:
        item = redact_employee_for_role(serialize_doc(emp), "MANAGER")
        eid = item["id"]
        e_tasks = [t for t in tasks if t.get("employee_id") == eid]
        e_docs = [d for d in docs if d.get("employee_id") == eid]
        item["joining_date"] = item.get("joining_date") or item.get("start_date", "")
        item["designation"] = item.get("designation") or item.get("job_title", "")
        item["task_stats"] = {
            "total": len(e_tasks),
            "completed": sum(1 for t in e_tasks if t.get("status") == "completed"),
            "pending": sum(1 for t in e_tasks if t.get("status") != "completed"),
            "overdue": sum(
                1
                for t in e_tasks
                if t.get("status") != "completed" and str(t.get("due_date") or "")[:10] < today
            ),
            "manager_assigned": sum(1 for t in e_tasks if t.get("assigned_by_role") == "MANAGER"),
        }
        approved_docs = sum(1 for d in e_docs if d.get("status") == "approved")
        total_docs = len(e_docs)
        item["document_stats"] = {
            "total": total_docs,
            "pending": sum(1 for d in e_docs if d.get("status") == "pending"),
            "approved": approved_docs,
            "rejected": sum(1 for d in e_docs if d.get("status") == "rejected"),
            "verification_progress": round((approved_docs / total_docs) * 100) if total_docs else 0,
        }
        results.append(item)

    return {"employees": results}


@router.get("/employees/{employee_id}")
async def get_assigned_employee_detail(
    employee_id: str,
    current_user: dict[str, Any] = Depends(require_roles("MANAGER")),
) -> dict[str, Any]:
    db = get_db()
    emp_oid = parse_object_id(employee_id, "employee ID")
    emp = await db["employees"].find_one({"_id": emp_oid})
    if not emp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found.")

    if emp.get("manager_id") != current_user["id"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You may only view employees assigned to you.",
        )

    tasks = await db["onboarding_tasks"].find({"employee_id": employee_id}).sort("order_index", 1).to_list(length=200)
    docs = await db["documents"].find({"employee_id": employee_id}).sort("created_at", -1).to_list(length=200)

    return {
        "employee": redact_employee_for_role(serialize_doc(emp), "MANAGER"),
        "tasks": [enrich_task_metadata(serialize_doc(t, exclude={"submission_notes"})) for t in tasks],
        "documents": [
            {
                "id": str(d["_id"]),
                "title": d.get("title"),
                "doc_type": d.get("doc_type"),
                "status": d.get("status"),
                "created_at": serialize_doc(d).get("created_at"),
            }
            for d in docs
        ],
    }


@router.post("/employees/{employee_id}/tasks", status_code=status.HTTP_201_CREATED)
async def assign_task_to_direct_report(
    employee_id: str,
    payload: CreateTaskRequest,
    current_user: dict[str, Any] = Depends(require_roles("MANAGER")),
) -> dict[str, Any]:
    task = await create_custom_onboarding_task(
        get_db(),
        employee_id=employee_id,
        payload=payload,
        current_user=current_user,
    )
    return {"task": task}


@router.get("/progress")
async def get_team_progress(
    current_user: dict[str, Any] = Depends(require_roles("MANAGER")),
) -> dict[str, Any]:
    db = get_db()
    employees = await db["employees"].find({"manager_id": current_user["id"]}).to_list(length=500)
    team_size = len(employees)
    avg_progress = (
        round(sum(e.get("onboarding_progress", 0) for e in employees) / team_size)
        if team_size
        else 0
    )
    completed_count = sum(1 for e in employees if e.get("onboarding_status") == "completed")
    in_progress_count = sum(1 for e in employees if e.get("onboarding_status") == "in_progress")
    not_started_count = team_size - completed_count - in_progress_count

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

    today = datetime.now(timezone.utc).date().isoformat()
    members = []
    for e in employees:
        eid = str(e["_id"])
        e_tasks = [t for t in tasks if t.get("employee_id") == eid]
        e_docs = [d for d in docs if d.get("employee_id") == eid]
        members.append(
            {
                "id": eid,
                "full_name": e["full_name"],
                "designation": e.get("designation") or e.get("job_title", ""),
                "job_title": e.get("job_title") or e.get("designation", ""),
                "department": e["department"],
                "joining_date": e.get("joining_date") or e.get("start_date", ""),
                "start_date": e.get("start_date") or e.get("joining_date", ""),
                "onboarding_status": e.get("onboarding_status", "not_started"),
                "onboarding_progress": e.get("onboarding_progress", 0),
                "pending_tasks": sum(1 for t in e_tasks if t.get("status") != "completed"),
                "overdue_tasks": sum(
                    1
                    for t in e_tasks
                    if t.get("status") != "completed" and str(t.get("due_date") or "")[:10] < today
                ),
                "total_tasks": len(e_tasks),
                "doc_approved": sum(1 for d in e_docs if d.get("status") == "approved"),
                "doc_total": len(e_docs),
            }
        )

    return {
        "team_size": team_size,
        "average_progress": avg_progress,
        "completed_employees": completed_count,
        "in_progress_employees": in_progress_count,
        "not_started_employees": not_started_count,
        "members": members,
    }


@router.get("/pending-activities")
async def get_pending_activities(
    current_user: dict[str, Any] = Depends(require_roles("MANAGER")),
) -> dict[str, Any]:
    db = get_db()
    employees = await db["employees"].find({"manager_id": current_user["id"]}).to_list(length=500)
    emp_map = {str(e["_id"]): e for e in employees}
    emp_ids = list(emp_map.keys())

    if not emp_ids:
        return {"pending_tasks": [], "pending_documents": []}

    pending_tasks_raw = (
        await db["onboarding_tasks"]
        .find({"employee_id": {"$in": emp_ids}, "status": {"$ne": "completed"}})
        .sort("due_date", 1)
        .to_list(length=500)
    )
    pending_docs_raw = (
        await db["documents"]
        .find({"employee_id": {"$in": emp_ids}, "status": {"$in": ["pending", "rejected"]}})
        .sort("created_at", -1)
        .to_list(length=500)
    )

    pending_tasks = []
    for t in pending_tasks_raw:
        item = enrich_task_metadata(serialize_doc(t, exclude={"submission_notes"}))
        emp = emp_map.get(item.get("employee_id", ""))
        item["employee_name"] = emp["full_name"] if emp else "Unknown"
        pending_tasks.append(item)

    pending_docs = []
    for d in pending_docs_raw:
        emp = emp_map.get(d.get("employee_id", ""))
        pending_docs.append(
            {
                "id": str(d["_id"]),
                "employee_id": d.get("employee_id"),
                "employee_name": emp["full_name"] if emp else "Unknown",
                "title": d.get("title"),
                "doc_type": d.get("doc_type"),
                "status": d.get("status"),
                "created_at": serialize_doc(d).get("created_at"),
            }
        )

    return {
        "pending_tasks": pending_tasks,
        "pending_documents": pending_docs,
    }


@router.get("/policies")
async def list_published_policies_for_manager() -> dict[str, Any]:
    db = get_db()
    policies = (
        await db["policies"]
        .find({"is_published": {"$ne": False}})
        .sort("created_at", -1)
        .to_list(length=200)
    )
    return {"policies": [serialize_doc(p, exclude={"stored_path"}) for p in policies]}
