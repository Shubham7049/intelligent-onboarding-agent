"""Employee management REST APIs (/api/v1/employees)."""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.db import get_db
from app.deps import get_current_user, parse_object_id, require_roles
from app.models import (
    CreateEmployeeRequest,
    UpdateEmployeeRequest,
    UpdatePersonalInfoRequest,
    serialize_doc,
)
from app.services.audit import create_notification, log_audit
from app.services.onboarding import create_employee_with_account

router = APIRouter(prefix="/employees", tags=["Employees"])


async def _enrich_employee_list(db: Any, employees: list[dict[str, Any]]) -> list[dict[str, Any]]:
    managers = await db["users"].find({"role": "MANAGER"}).to_list(length=200)
    manager_map = {str(m["_id"]): m["full_name"] for m in managers}
    users = await db["users"].find({"role": "EMPLOYEE"}).to_list(length=1000)
    user_map = {str(u["_id"]): u for u in users}
    tasks = await db["onboarding_tasks"].find({}).to_list(length=3000)
    docs = await db["documents"].find({}).to_list(length=3000)

    results = []
    for emp in employees:
        item = serialize_doc(emp)
        eid = item["id"]
        e_tasks = [t for t in tasks if t.get("employee_id") == eid]
        e_docs = [d for d in docs if d.get("employee_id") == eid]
        linked_user = user_map.get(item.get("user_id") or "")
        if linked_user:
            if linked_user.get("is_active"):
                account_status = "active"
            elif linked_user.get("activation_token_hash"):
                account_status = "pending_activation"
            else:
                account_status = "inactive"
        else:
            account_status = "unknown"
        item["account_status"] = account_status
        item["designation"] = item.get("designation") or item.get("job_title", "")
        item["joining_date"] = item.get("joining_date") or item.get("start_date", "")
        item["employment_status"] = item.get("employment_status") or "onboarding"
        item["manager_name"] = manager_map.get(item.get("manager_id") or "", "Unassigned")
        item["task_stats"] = {
            "total": len(e_tasks),
            "completed": sum(1 for t in e_tasks if t.get("status") == "completed"),
            "pending": sum(1 for t in e_tasks if t.get("status") != "completed"),
        }
        item["document_stats"] = {
            "total": len(e_docs),
            "pending": sum(1 for d in e_docs if d.get("status") == "pending"),
            "approved": sum(1 for d in e_docs if d.get("status") == "approved"),
            "rejected": sum(1 for d in e_docs if d.get("status") == "rejected"),
        }
        results.append(item)
    return results


@router.get("/managers")
async def list_available_managers(
    _current_user: dict[str, Any] = Depends(require_roles("HR", "ADMIN")),
) -> dict[str, Any]:
    db = get_db()
    managers = await db["users"].find({"role": "MANAGER", "is_active": True}).sort("full_name", 1).to_list(length=200)
    return {
        "managers": [
            {"id": str(m["_id"]), "full_name": m["full_name"], "email": m["email"]}
            for m in managers
        ]
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_employee_endpoint(
    payload: CreateEmployeeRequest,
    current_user: dict[str, Any] = Depends(require_roles("HR", "ADMIN")),
) -> dict[str, Any]:
    designation = (payload.designation or payload.job_title or "").strip()
    joining_date = (payload.joining_date or payload.start_date or "").strip()
    if not designation:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Designation (or job_title) is required.",
        )
    if not joining_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Joining date (or start_date) is required.",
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


@router.get("")
async def list_employees_endpoint(
    search: str | None = Query(default=None),
    department: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    _current_user: dict[str, Any] = Depends(require_roles("HR", "ADMIN")),
) -> dict[str, Any]:
    db = get_db()
    employees = await db["employees"].find({}).sort("created_at", -1).to_list(length=1000)

    if search and search.strip():
        q = search.strip().lower()
        employees = [
            e
            for e in employees
            if q in (e.get("full_name") or "").lower() or q in (e.get("email") or "").lower()
        ]
    if department and department.strip():
        dept_q = department.strip().lower()
        employees = [e for e in employees if (e.get("department") or "").lower() == dept_q]
    if status_filter and status_filter.strip():
        st_q = status_filter.strip().lower()
        employees = [
            e
            for e in employees
            if (e.get("employment_status") or "").lower() == st_q
            or (e.get("onboarding_status") or "").lower() == st_q
        ]

    return {"employees": await _enrich_employee_list(db, employees)}


@router.put("/me/personal-info")
async def update_my_personal_info(
    payload: UpdatePersonalInfoRequest,
    current_user: dict[str, Any] = Depends(require_roles("EMPLOYEE")),
) -> dict[str, Any]:
    db = get_db()
    emp = await db["employees"].find_one({"user_id": current_user["id"]})
    if not emp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee profile not found.")

    updates: dict[str, Any] = {}
    for field in ("phone", "location", "address", "emergency_contact", "bank_name", "bank_account_last4"):
        val = getattr(payload, field)
        if val is not None:
            updates[field] = val.strip()

    if updates:
        updates["updated_at"] = datetime.now(timezone.utc)
        await db["employees"].update_one({"_id": emp["_id"]}, {"$set": updates})

    updated = await db["employees"].find_one({"_id": emp["_id"]})
    await log_audit(
        db,
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        action="EMPLOYEE_UPDATE_PERSONAL_INFO",
        target_type="employee",
        target_id=str(emp["_id"]),
        details={"fields": list(updates.keys())},
    )
    return {"employee": serialize_doc(updated)}


@router.get("/{employee_id}")
async def get_employee_detail_endpoint(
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
            detail="Managers may only view assigned employees.",
        )
    if role == "EMPLOYEE" and emp.get("user_id") != current_user["id"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Employees may only view their own profile.",
        )

    enriched = (await _enrich_employee_list(db, [emp]))[0]
    tasks = (
        await db["onboarding_tasks"]
        .find({"employee_id": employee_id})
        .sort("order_index", 1)
        .to_list(length=200)
    )
    docs = (
        await db["documents"]
        .find({"employee_id": employee_id})
        .sort("created_at", -1)
        .to_list(length=200)
    )
    return {
        "employee": enriched,
        "tasks": [serialize_doc(t) for t in tasks],
        "documents": [serialize_doc(d, exclude={"stored_path"}) for d in docs],
    }


async def _apply_employee_update(
    db: Any,
    employee_id: str,
    payload: UpdateEmployeeRequest,
    current_user: dict[str, Any],
) -> dict[str, Any]:
    emp_oid = parse_object_id(employee_id, "employee ID")
    existing = await db["employees"].find_one({"_id": emp_oid})
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found.")

    updates: dict[str, Any] = {}
    if payload.full_name is not None:
        updates["full_name"] = payload.full_name.strip()
        await db["users"].update_one(
            {"_id": parse_object_id(existing["user_id"], "user ID")},
            {"$set": {"full_name": updates["full_name"], "updated_at": datetime.now(timezone.utc)}},
        )
    if payload.phone is not None:
        updates["phone"] = payload.phone.strip()
    if payload.department is not None:
        updates["department"] = payload.department.strip()
    if payload.location is not None:
        updates["location"] = payload.location.strip()
    if payload.employment_status is not None:
        updates["employment_status"] = payload.employment_status.strip()
    if payload.onboarding_status is not None:
        updates["onboarding_status"] = payload.onboarding_status

    desig = payload.designation if payload.designation is not None else payload.job_title
    if desig is not None:
        updates["designation"] = desig.strip()
        updates["job_title"] = desig.strip()

    jdate = payload.joining_date if payload.joining_date is not None else payload.start_date
    if jdate is not None:
        updates["joining_date"] = jdate.strip()
        updates["start_date"] = jdate.strip()

    new_manager_assigned = None
    if payload.manager_id is not None:
        mgr_val = payload.manager_id.strip()
        if mgr_val == "":
            updates["manager_id"] = None
        else:
            mgr_oid = parse_object_id(mgr_val, "manager ID")
            mgr = await db["users"].find_one({"_id": mgr_oid, "role": "MANAGER", "is_active": True})
            if not mgr:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Assigned manager not found or not an active MANAGER.",
                )
            updates["manager_id"] = mgr_val
            if mgr_val != existing.get("manager_id"):
                new_manager_assigned = mgr_val

    if updates:
        updates["updated_at"] = datetime.now(timezone.utc)
        await db["employees"].update_one({"_id": emp_oid}, {"$set": updates})

    if new_manager_assigned:
        await create_notification(
            db,
            user_id=new_manager_assigned,
            title="New Team Member Assigned",
            message=f"{existing.get('full_name')} has been assigned to your team.",
            notif_type="team",
            link="/manager",
            event_key=f"manager_assigned:{new_manager_assigned}:{employee_id}",
        )

    await log_audit(
        db,
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        action="UPDATE_EMPLOYEE",
        target_type="employee",
        target_id=employee_id,
        details=updates,
    )
    updated = await db["employees"].find_one({"_id": emp_oid})
    return {"employee": (await _enrich_employee_list(db, [updated]))[0]}


@router.put("/{employee_id}")
async def put_employee_endpoint(
    employee_id: str,
    payload: UpdateEmployeeRequest,
    current_user: dict[str, Any] = Depends(require_roles("HR", "ADMIN")),
) -> dict[str, Any]:
    return await _apply_employee_update(get_db(), employee_id, payload, current_user)


@router.patch("/{employee_id}")
async def patch_employee_endpoint(
    employee_id: str,
    payload: UpdateEmployeeRequest,
    current_user: dict[str, Any] = Depends(require_roles("HR", "ADMIN")),
) -> dict[str, Any]:
    return await _apply_employee_update(get_db(), employee_id, payload, current_user)
