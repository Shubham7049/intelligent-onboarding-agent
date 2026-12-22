"""Authorized backend query functions and LangChain tools for the Onboarding Assistant."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from bson import ObjectId
from bson.errors import InvalidId
from langchain_core.tools import tool
from pydantic import BaseModel, Field, field_validator

from app.models import serialize_doc
from app.services.rag import search_policies

REQUIRED_DOCUMENT_TYPES = [
    "Identity Proof",
    "Address Proof",
    "Educational Certificates",
]

TOOL_ACTIVITY_MESSAGES = {
    "get_employee_details": "Checking your onboarding information...",
    "get_onboarding_status": "Checking your onboarding status...",
    "get_pending_tasks": "Retrieving pending tasks...",
    "get_document_status": "Checking document verification status...",
    "get_team_onboarding_status": "Checking team onboarding progress...",
    "get_employee_statistics": "Fetching onboarding and system statistics...",
    "get_company_policies": "Searching published company policies...",
    "get_policy_acknowledgements": "Checking company policy acknowledgement status...",
    "get_manager_assigned_tasks": "Checking manager-assigned onboarding tasks...",
}


def _safe_oid(value: str) -> ObjectId | None:
    try:
        return ObjectId(value.strip())
    except (InvalidId, AttributeError, TypeError):
        return None


def _today_iso() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _is_overdue(due_date_str: str | None, status_val: str | None) -> bool:
    if status_val == "completed" or not due_date_str:
        return False
    return due_date_str[:10] < _today_iso()


class EmployeeDetailsInput(BaseModel):
    employee_id: str | None = Field(
        default=None,
        max_length=64,
        description="Optional employee ID (HR or Manager only; ignored/blocked for other employees).",
    )
    search: str | None = Field(
        default=None,
        max_length=120,
        description="Optional name or email filter (HR or Manager only).",
    )


class OnboardingStatusInput(BaseModel):
    employee_id: str | None = Field(
        default=None,
        max_length=64,
        description="Optional employee ID (HR or Manager only).",
    )


class PendingTasksInput(BaseModel):
    employee_id: str | None = Field(
        default=None,
        max_length=64,
        description="Optional employee ID (HR or Manager only).",
    )
    overdue_only: bool = Field(
        default=False,
        description="Set true to return only overdue incomplete tasks.",
    )
    before_joining_only: bool = Field(
        default=False,
        description="Set true to return tasks due on or before the employee's joining date.",
    )


class DocumentStatusInput(BaseModel):
    employee_id: str | None = Field(
        default=None,
        max_length=64,
        description="Optional employee ID (HR or Manager only).",
    )
    status_filter: str | None = Field(
        default=None,
        description="Optional document status filter: pending, approved, or rejected.",
    )

    @field_validator("status_filter")
    @classmethod
    def validate_status_filter(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        norm = value.strip().lower()
        if norm not in {"pending", "approved", "rejected"}:
            raise ValueError("status_filter must be 'pending', 'approved', or 'rejected'.")
        return norm


class TeamOnboardingInput(BaseModel):
    upcoming_joining_only: bool = Field(
        default=False,
        description="Set true to filter or highlight employees with upcoming joining dates.",
    )
    department: str | None = Field(
        default=None,
        max_length=80,
        description="Optional department filter (HR only).",
    )


class EmployeeStatisticsInput(BaseModel):
    include_department_breakdown: bool = Field(
        default=True,
        description="Whether to include department-level progress breakdown for HR.",
    )


async def _get_authenticated_employee(db: Any, current_user: dict[str, Any]) -> dict[str, Any] | None:
    return await db["employees"].find_one({"user_id": current_user["id"]})


async def _manager_map(db: Any) -> dict[str, str]:
    mgrs = await db["users"].find({"role": "MANAGER"}).to_list(length=300)
    return {str(m["_id"]): m.get("full_name", "Unknown") for m in mgrs}


async def _hr_map(db: Any) -> dict[str, str]:
    hrs = await db["users"].find({"role": "HR"}).to_list(length=300)
    return {str(h["_id"]): h.get("full_name", "Unknown") for h in hrs}


async def query_employee_details(
    db: Any,
    current_user: dict[str, Any],
    *,
    employee_id: str | None = None,
    search: str | None = None,
) -> dict[str, Any]:
    role = current_user.get("role")
    mgr_names = await _manager_map(db)
    hr_names = await _hr_map(db)

    if role == "EMPLOYEE":
        own_emp = await _get_authenticated_employee(db, current_user)
        if not own_emp:
            return {"authorized": True, "error": "No employee profile found for your account."}
        own_id = str(own_emp["_id"])
        if employee_id and employee_id.strip() not in {own_id, current_user["id"]}:
            return {
                "authorized": False,
                "error": "Access denied: employees may only view their own employee details.",
            }
        if search and search.strip():
            q = search.strip().lower()
            if q not in (own_emp.get("full_name") or "").lower() and q not in (own_emp.get("email") or "").lower():
                return {
                    "authorized": False,
                    "error": "Access denied: employees cannot search other employees' records.",
                }
        bank = own_emp.get("bank_details")
        safe_bank = None
        if isinstance(bank, dict):
            safe_bank = {
                "bank_name": bank.get("bank_name"),
                "account_number_masked": bank.get("account_number_masked"),
                "ifsc_code": bank.get("ifsc_code"),
                "account_type": bank.get("account_type"),
                "branch_name": bank.get("branch_name"),
            }
        return {
            "authorized": True,
            "employee": {
                "id": own_id,
                "full_name": own_emp.get("full_name"),
                "email": own_emp.get("email"),
                "personal_email": own_emp.get("personal_email", ""),
                "phone": own_emp.get("phone", ""),
                "department": own_emp.get("department"),
                "designation": own_emp.get("designation") or own_emp.get("job_title"),
                "joining_date": own_emp.get("joining_date") or own_emp.get("start_date"),
                "location": own_emp.get("location", "Remote"),
                "employment_status": own_emp.get("employment_status", "onboarding"),
                "manager_name": mgr_names.get(own_emp.get("manager_id") or "", "Unassigned"),
                "onboarding_status": own_emp.get("onboarding_status", "not_started"),
                "onboarding_progress": own_emp.get("onboarding_progress", 0),
                "personal_info_submitted": bool(own_emp.get("personal_info_submitted")),
                "bank_details_submitted": bool(own_emp.get("bank_details_submitted") or safe_bank),
                "bank_details": safe_bank,
            },
        }

    if role not in {"ADMIN", "HR", "MANAGER"}:
        return {"authorized": False, "error": "Access denied."}

    base_query: dict[str, Any] = {}
    if role == "MANAGER":
        base_query["manager_id"] = current_user["id"]
    elif role == "HR":
        base_query["hr_id"] = current_user["id"]

    if employee_id and employee_id.strip():
        oid = _safe_oid(employee_id)
        if not oid:
            return {"authorized": True, "error": "Invalid employee ID format."}
        emp = await db["employees"].find_one({"_id": oid})
        if not emp:
            return {"authorized": True, "error": "Employee record not found."}
        if role == "MANAGER" and emp.get("manager_id") != current_user["id"]:
            return {
                "authorized": False,
                "error": "Access denied: this employee is not assigned to you.",
            }
        if role == "HR" and emp.get("hr_id") != current_user["id"]:
            return {
                "authorized": False,
                "error": "Access denied: this employee is not assigned to you.",
            }
        emps = [emp]
    else:
        emps = await db["employees"].find(base_query).sort("full_name", 1).to_list(length=100)
        if search and search.strip():
            q = search.strip().lower()
            emps = [
                e
                for e in emps
                if q in (e.get("full_name") or "").lower()
                or q in (e.get("email") or "").lower()
                or q in (e.get("department") or "").lower()
            ]

    return {
        "authorized": True,
        "count": len(emps),
        "employees": [
            {
                "id": str(e["_id"]),
                "full_name": e.get("full_name"),
                "email": e.get("email"),
                **({"phone": e.get("phone", "")} if role == "HR" else {}),
                "department": e.get("department"),
                "designation": e.get("designation") or e.get("job_title"),
                "joining_date": e.get("joining_date") or e.get("start_date"),
                "location": e.get("location", "Remote"),
                "employment_status": e.get("employment_status", "onboarding"),
                "manager_name": mgr_names.get(e.get("manager_id") or "", "Unassigned"),
                **(
                    {
                        "hr_id": e.get("hr_id"),
                        "hr_name": hr_names.get(e.get("hr_id") or "", "Unassigned"),
                    }
                    if role in {"ADMIN", "HR"}
                    else {}
                ),
                "onboarding_status": e.get("onboarding_status", "not_started"),
                "onboarding_progress": e.get("onboarding_progress", 0),
                **(
                    {
                        "personal_info_submitted": bool(e.get("personal_info_submitted")),
                        "bank_details_submitted": bool(e.get("bank_details_submitted")),
                        "bank_account_masked": (e.get("bank_details") or {}).get("account_number_masked")
                        or (f"XXXX{e.get('bank_account_last4')}" if e.get("bank_account_last4") else ""),
                    }
                    if role == "HR"
                    else {}
                ),
            }
            for e in emps[:25]
        ],
    }


async def query_onboarding_status(
    db: Any,
    current_user: dict[str, Any],
    *,
    employee_id: str | None = None,
) -> dict[str, Any]:
    role = current_user.get("role")

    if role == "EMPLOYEE":
        own_emp = await _get_authenticated_employee(db, current_user)
        if not own_emp:
            return {"authorized": True, "error": "No employee profile found for your account."}
        own_id = str(own_emp["_id"])
        if employee_id and employee_id.strip() not in {own_id, current_user["id"]}:
            return {
                "authorized": False,
                "error": "Access denied: employees may only check their own onboarding status.",
            }
        tasks = await db["onboarding_tasks"].find({"employee_id": own_id}).to_list(length=200)
        docs = await db["documents"].find({"employee_id": own_id}).to_list(length=200)
        published_policies = await db["policies"].find({"is_published": {"$ne": False}}).to_list(length=200)
        acks = await db["policy_acknowledgements"].find({"employee_id": own_id}).to_list(length=500)
        ack_keys = {(a.get("policy_id"), int(a.get("policy_version", 1))) for a in acks}
        ack_count = sum(1 for p in published_policies if (str(p["_id"]), int(p.get("version", 1))) in ack_keys)
        total_tasks = len(tasks)
        completed_tasks = sum(1 for t in tasks if t.get("status") == "completed")
        progress = round((completed_tasks / total_tasks) * 100) if total_tasks else 0
        bank_doc = own_emp.get("bank_details")
        bank_task = next((t for t in tasks if t.get("task_type") == "bank_details"), None)
        return {
            "authorized": True,
            "employee_name": own_emp.get("full_name"),
            "joining_date": own_emp.get("joining_date") or own_emp.get("start_date"),
            "onboarding_status": own_emp.get("onboarding_status", "not_started"),
            "onboarding_progress": progress,
            "personal_info_submitted": bool(own_emp.get("personal_info_submitted")),
            "bank_details_submitted": bool(own_emp.get("bank_details_submitted") or bank_doc),
            "bank_details_summary": {
                "bank_name": (bank_doc or {}).get("bank_name") or own_emp.get("bank_name", ""),
                "account_number_masked": (bank_doc or {}).get("account_number_masked", ""),
                "task_status": bank_task.get("status") if bank_task else "unknown",
            },
            "policy_acknowledgements": {
                "total_published": len(published_policies),
                "acknowledged": ack_count,
                "pending": max(0, len(published_policies) - ack_count),
                "all_acknowledged": len(published_policies) > 0 and ack_count == len(published_policies),
            },
            "tasks": {
                "total": total_tasks,
                "completed": completed_tasks,
                "pending": sum(1 for t in tasks if t.get("status") == "pending"),
                "in_progress": sum(1 for t in tasks if t.get("status") == "in_progress"),
                "submitted": sum(1 for t in tasks if t.get("status") == "submitted"),
                "rejected": sum(1 for t in tasks if t.get("status") == "rejected"),
            },
            "documents": {
                "total": len(docs),
                "approved": sum(1 for d in docs if d.get("status") == "approved"),
                "pending": sum(1 for d in docs if d.get("status") == "pending"),
                "rejected": sum(1 for d in docs if d.get("status") == "rejected"),
            },
        }

    if role == "ADMIN":
        employees = await db["employees"].find({}).sort("full_name", 1).to_list(length=1000)
        hr_names = await _hr_map(db)
        if employee_id and employee_id.strip():
            oid = _safe_oid(employee_id)
            if not oid:
                return {"authorized": True, "error": "Invalid employee ID format."}
            emp = await db["employees"].find_one({"_id": oid})
            if not emp:
                return {"authorized": True, "error": "Employee record not found."}
            eid = str(emp["_id"])
            tasks = await db["onboarding_tasks"].find({"employee_id": eid}).to_list(length=200)
            return {
                "authorized": True,
                "scope": "organization_employee_progress",
                "employee_id": eid,
                "employee_name": emp.get("full_name"),
                "department": emp.get("department"),
                "hr_name": hr_names.get(emp.get("hr_id") or "", "Unassigned"),
                "onboarding_status": emp.get("onboarding_status", "not_started"),
                "onboarding_progress": emp.get("onboarding_progress", 0),
                "completed_tasks": sum(1 for t in tasks if t.get("status") == "completed"),
                "total_tasks": len(tasks),
            }
        total = len(employees)
        avg_progress = round(sum(e.get("onboarding_progress", 0) for e in employees) / total) if total else 0
        return {
            "authorized": True,
            "scope": "system_aggregate",
            "total_employees": total,
            "not_started": sum(1 for e in employees if e.get("onboarding_status") == "not_started"),
            "in_progress": sum(1 for e in employees if e.get("onboarding_status") == "in_progress"),
            "completed": sum(1 for e in employees if e.get("onboarding_status") == "completed"),
            "average_progress": avg_progress,
            "employees": [
                {
                    "id": str(e["_id"]),
                    "full_name": e.get("full_name"),
                    "department": e.get("department"),
                    "hr_name": hr_names.get(e.get("hr_id") or "", "Unassigned"),
                    "onboarding_status": e.get("onboarding_status", "not_started"),
                    "onboarding_progress": e.get("onboarding_progress", 0),
                }
                for e in employees[:25]
            ],
        }

    if role not in {"HR", "MANAGER"}:
        return {"authorized": False, "error": "Access denied."}

    if employee_id and employee_id.strip():
        oid = _safe_oid(employee_id)
        if not oid:
            return {"authorized": True, "error": "Invalid employee ID format."}
        emp = await db["employees"].find_one({"_id": oid})
        if not emp:
            return {"authorized": True, "error": "Employee record not found."}
        if role == "MANAGER" and emp.get("manager_id") != current_user["id"]:
            return {
                "authorized": False,
                "error": "Access denied: this employee is not assigned to you.",
            }
        if role == "HR" and emp.get("hr_id") != current_user["id"]:
            return {
                "authorized": False,
                "error": "Access denied: this employee is not assigned to you.",
            }
        eid = str(emp["_id"])
        tasks = await db["onboarding_tasks"].find({"employee_id": eid}).to_list(length=200)
        return {
            "authorized": True,
            "employee_id": eid,
            "employee_name": emp.get("full_name"),
            "department": emp.get("department"),
            "joining_date": emp.get("joining_date") or emp.get("start_date"),
            "onboarding_status": emp.get("onboarding_status", "not_started"),
            "onboarding_progress": emp.get("onboarding_progress", 0),
            "completed_tasks": sum(1 for t in tasks if t.get("status") == "completed"),
            "total_tasks": len(tasks),
        }

    query = (
        {"manager_id": current_user["id"]}
        if role == "MANAGER"
        else ({"hr_id": current_user["id"]} if role == "HR" else {})
    )
    employees = await db["employees"].find(query).to_list(length=500)
    total = len(employees)
    avg_progress = round(sum(e.get("onboarding_progress", 0) for e in employees) / total) if total else 0
    onboarding_now = [e for e in employees if e.get("onboarding_status") != "completed"]
    return {
        "authorized": True,
        "total_employees": total,
        "onboarding_in_progress_or_not_started": len(onboarding_now),
        "completed_count": total - len(onboarding_now),
        "not_started_count": sum(1 for e in employees if e.get("onboarding_status") == "not_started"),
        "in_progress_count": sum(1 for e in employees if e.get("onboarding_status") == "in_progress"),
        "average_progress": avg_progress,
        "employees": [
            {
                "id": str(e["_id"]),
                "full_name": e.get("full_name"),
                "department": e.get("department"),
                "joining_date": e.get("joining_date") or e.get("start_date"),
                "onboarding_status": e.get("onboarding_status", "not_started"),
                "onboarding_progress": e.get("onboarding_progress", 0),
            }
            for e in onboarding_now[:25]
        ],
    }


async def query_pending_tasks(
    db: Any,
    current_user: dict[str, Any],
    *,
    employee_id: str | None = None,
    overdue_only: bool = False,
    before_joining_only: bool = False,
) -> dict[str, Any]:
    role = current_user.get("role")
    if role == "ADMIN":
        return {
            "authorized": False,
            "error": "Access denied: administrators cannot access individual employee task checklists.",
        }

    if role == "EMPLOYEE":
        own_emp = await _get_authenticated_employee(db, current_user)
        if not own_emp:
            return {"authorized": True, "error": "No employee profile found for your account."}
        own_id = str(own_emp["_id"])
        if employee_id and employee_id.strip() not in {own_id, current_user["id"]}:
            return {
                "authorized": False,
                "error": "Access denied: employees may only view their own onboarding tasks.",
            }
        target_emps = [own_emp]
    elif role in {"HR", "MANAGER"}:
        if employee_id and employee_id.strip():
            oid = _safe_oid(employee_id)
            if not oid:
                return {"authorized": True, "error": "Invalid employee ID format."}
            emp = await db["employees"].find_one({"_id": oid})
            if not emp:
                return {"authorized": True, "error": "Employee record not found."}
            if role == "MANAGER" and emp.get("manager_id") != current_user["id"]:
                return {
                    "authorized": False,
                    "error": "Access denied: this employee is not assigned to you.",
                }
            if role == "HR" and emp.get("hr_id") != current_user["id"]:
                return {
                    "authorized": False,
                    "error": "Access denied: this employee is not assigned to you.",
                }
            target_emps = [emp]
        else:
            q = (
                {"manager_id": current_user["id"]}
                if role == "MANAGER"
                else ({"hr_id": current_user["id"]} if role == "HR" else {})
            )
            target_emps = await db["employees"].find(q).to_list(length=500)
    else:
        return {"authorized": False, "error": "Access denied."}

    emp_map = {str(e["_id"]): e for e in target_emps}
    emp_ids = list(emp_map.keys())
    if not emp_ids:
        return {"authorized": True, "pending_count": 0, "tasks": []}

    raw_tasks = (
        await db["onboarding_tasks"]
        .find({"employee_id": {"$in": emp_ids}, "status": {"$ne": "completed"}})
        .sort("due_date", 1)
        .to_list(length=1000)
    )

    items = []
    for t in raw_tasks:
        emp = emp_map.get(t.get("employee_id", ""), {})
        due = (t.get("due_date") or "")[:10]
        joining = (emp.get("joining_date") or emp.get("start_date") or "")[:10]
        overdue = _is_overdue(due, t.get("status"))
        before_joining = bool(due and joining and due <= joining)
        if overdue_only and not overdue:
            continue
        if before_joining_only and not before_joining:
            continue
        items.append(
            {
                "task_id": str(t["_id"]),
                "employee_id": t.get("employee_id"),
                "employee_name": emp.get("full_name", "Unknown"),
                "department": emp.get("department", ""),
                "title": t.get("title"),
                "task_type": t.get("task_type", "general"),
                "category": t.get("category"),
                "status": t.get("status"),
                "priority": t.get("priority"),
                "due_date": due,
                "is_overdue": overdue,
                "due_before_joining": before_joining,
                "requires_hr_verification": bool(t.get("requires_hr_verification")),
                **({"submission_notes": t.get("submission_notes", "")} if role != "MANAGER" else {}),
                "rejection_reason": t.get("rejection_reason", ""),
            }
        )

    employees_with_pending = sorted({item["employee_name"] for item in items})
    return {
        "authorized": True,
        "pending_count": len(items),
        "overdue_count": sum(1 for i in items if i["is_overdue"]),
        "employees_with_incomplete_tasks": employees_with_pending,
        "tasks": items[:40],
    }


async def query_document_status(
    db: Any,
    current_user: dict[str, Any],
    *,
    employee_id: str | None = None,
    status_filter: str | None = None,
) -> dict[str, Any]:
    role = current_user.get("role")
    if role == "ADMIN":
        return {
            "authorized": False,
            "error": "Access denied: administrators do not have access to private employee documents.",
        }

    if role == "EMPLOYEE":
        own_emp = await _get_authenticated_employee(db, current_user)
        if not own_emp:
            return {"authorized": True, "error": "No employee profile found for your account."}
        own_id = str(own_emp["_id"])
        if employee_id and employee_id.strip() not in {own_id, current_user["id"]}:
            return {
                "authorized": False,
                "error": "Access denied: employees may only view their own document status.",
            }
        doc_query: dict[str, Any] = {"employee_id": own_id}
        if status_filter:
            doc_query["status"] = status_filter
        docs = await db["documents"].find(doc_query).sort("created_at", -1).to_list(length=100)
        all_own_docs = await db["documents"].find({"employee_id": own_id}).to_list(length=100)
        uploaded_types = {d.get("doc_type", "").strip().lower() for d in all_own_docs}
        missing_required = [
            dt for dt in REQUIRED_DOCUMENT_TYPES if dt.lower() not in uploaded_types
        ]
        return {
            "authorized": True,
            "required_document_types": REQUIRED_DOCUMENT_TYPES,
            "missing_required_documents": missing_required,
            "summary": {
                "total": len(all_own_docs),
                "pending": sum(1 for d in all_own_docs if d.get("status") == "pending"),
                "approved": sum(1 for d in all_own_docs if d.get("status") == "approved"),
                "rejected": sum(1 for d in all_own_docs if d.get("status") == "rejected"),
            },
            "pending_documents": [
                {"id": str(d["_id"]), "title": d.get("title"), "doc_type": d.get("doc_type")}
                for d in all_own_docs
                if d.get("status") == "pending"
            ],
            "rejected_documents": [
                {
                    "id": str(d["_id"]),
                    "title": d.get("title"),
                    "doc_type": d.get("doc_type"),
                    "rejection_reason": d.get("rejection_reason") or d.get("review_notes", ""),
                }
                for d in all_own_docs
                if d.get("status") == "rejected"
            ],
            "documents": [
                {
                    "id": str(d["_id"]),
                    "title": d.get("title"),
                    "doc_type": d.get("doc_type"),
                    "file_name": d.get("file_name"),
                    "status": d.get("status"),
                    "submission_notes": d.get("submission_notes", ""),
                    "rejection_reason": d.get("rejection_reason") or d.get("review_notes", ""),
                }
                for d in docs
            ],
        }

    if role not in {"HR", "MANAGER"}:
        return {"authorized": False, "error": "Access denied."}

    if employee_id and employee_id.strip():
        oid = _safe_oid(employee_id)
        if not oid:
            return {"authorized": True, "error": "Invalid employee ID format."}
        emp = await db["employees"].find_one({"_id": oid})
        if not emp:
            return {"authorized": True, "error": "Employee record not found."}
        if role == "MANAGER" and emp.get("manager_id") != current_user["id"]:
            return {
                "authorized": False,
                "error": "Access denied: this employee is not assigned to you.",
            }
        if role == "HR" and emp.get("hr_id") != current_user["id"]:
            return {
                "authorized": False,
                "error": "Access denied: this employee is not assigned to you.",
            }
        target_emps = [emp]
    else:
        q = (
            {"manager_id": current_user["id"]}
            if role == "MANAGER"
            else ({"hr_id": current_user["id"]} if role == "HR" else {})
        )
        target_emps = await db["employees"].find(q).to_list(length=500)

    emp_map = {str(e["_id"]): e for e in target_emps}
    emp_ids = list(emp_map.keys())
    if not emp_ids:
        return {"authorized": True, "total": 0, "documents": []}

    doc_query = {"employee_id": {"$in": emp_ids}}
    all_docs = await db["documents"].find(doc_query).sort("created_at", -1).to_list(length=1000)
    filtered = (
        [d for d in all_docs if d.get("status") == status_filter]
        if status_filter
        else all_docs
    )

    pending_employees = sorted(
        {
            emp_map.get(d.get("employee_id", ""), {}).get("full_name", "Unknown")
            for d in all_docs
            if d.get("status") == "pending"
        }
    )

    return {
        "authorized": True,
        "summary": {
            "total": len(all_docs),
            "pending": sum(1 for d in all_docs if d.get("status") == "pending"),
            "approved": sum(1 for d in all_docs if d.get("status") == "approved"),
            "rejected": sum(1 for d in all_docs if d.get("status") == "rejected"),
        },
        "employees_with_pending_documents": pending_employees,
        "documents": [
            {
                "id": str(d["_id"]),
                "employee_id": d.get("employee_id"),
                "employee_name": emp_map.get(d.get("employee_id", ""), {}).get("full_name", "Unknown"),
                "department": emp_map.get(d.get("employee_id", ""), {}).get("department", ""),
                "title": d.get("doc_type") if role == "MANAGER" else d.get("title"),
                "doc_type": d.get("doc_type"),
                "status": d.get("status"),
                **(
                    {
                        "submission_notes": d.get("submission_notes", ""),
                        "rejection_reason": d.get("rejection_reason") or d.get("review_notes", ""),
                    }
                    if role == "HR"
                    else {}
                ),
            }
            for d in filtered[:40]
        ],
    }


async def query_team_onboarding_status(
    db: Any,
    current_user: dict[str, Any],
    *,
    upcoming_joining_only: bool = False,
    department: str | None = None,
) -> dict[str, Any]:
    role = current_user.get("role")
    if role not in {"MANAGER", "HR"}:
        return {
            "authorized": False,
            "error": "Access denied: team onboarding status is restricted to Managers and HR.",
        }

    query: dict[str, Any] = {}
    if role == "MANAGER":
        query["manager_id"] = current_user["id"]
    elif role == "HR":
        query["hr_id"] = current_user["id"]
        if department and department.strip():
            query["department"] = department.strip()

    employees = await db["employees"].find(query).sort("joining_date", 1).to_list(length=500)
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

    today = _today_iso()
    members = []
    for e in employees:
        eid = str(e["_id"])
        jdate = (e.get("joining_date") or e.get("start_date") or "")[:10]
        is_upcoming = bool(jdate and jdate >= today)
        if upcoming_joining_only and not is_upcoming:
            continue
        e_tasks = [t for t in tasks if t.get("employee_id") == eid]
        e_docs = [d for d in docs if d.get("employee_id") == eid]
        approved_docs = sum(1 for d in e_docs if d.get("status") == "approved")
        total_docs = len(e_docs)
        pending_count = sum(1 for t in e_tasks if t.get("status") != "completed")
        overdue_count = sum(1 for t in e_tasks if _is_overdue(t.get("due_date"), t.get("status")))
        mgr_assigned = sum(1 for t in e_tasks if t.get("assigned_by_role") == "MANAGER")
        members.append(
            {
                "employee_id": eid,
                "full_name": e.get("full_name"),
                "department": e.get("department"),
                "designation": e.get("designation") or e.get("job_title"),
                "joining_date": jdate,
                "is_upcoming_joiner": is_upcoming,
                "onboarding_status": e.get("onboarding_status", "not_started"),
                "onboarding_progress": e.get("onboarding_progress", 0),
                "pending_tasks": pending_count,
                "overdue_tasks": overdue_count,
                "manager_assigned_tasks": mgr_assigned,
                "needs_follow_up": overdue_count > 0 or pending_count > 0,
                "completed_tasks": sum(1 for t in e_tasks if t.get("status") == "completed"),
                "total_tasks": len(e_tasks),
                "doc_approved": approved_docs,
                "doc_total": total_docs,
                "doc_verification_progress": round((approved_docs / total_docs) * 100) if total_docs else 0,
            }
        )

    team_size = len(members)
    avg_progress = round(sum(m["onboarding_progress"] for m in members) / team_size) if team_size else 0
    return {
        "authorized": True,
        "team_size": team_size,
        "average_progress": avg_progress,
        "completed_employees": sum(1 for m in members if m["onboarding_status"] == "completed"),
        "in_progress_employees": sum(1 for m in members if m["onboarding_status"] == "in_progress"),
        "members": members,
    }


async def query_employee_statistics(
    db: Any,
    current_user: dict[str, Any],
    *,
    include_department_breakdown: bool = True,
) -> dict[str, Any]:
    role = current_user.get("role")
    if role == "EMPLOYEE":
        return {
            "authorized": False,
            "error": "Access denied: organization and system statistics are restricted to HR, Managers, and Admins.",
        }

    if role == "ADMIN":
        users = await db["users"].find({}).to_list(length=1000)
        employees = await db["employees"].find({}).to_list(length=1000)
        pending_docs = await db["documents"].find({"status": "pending"}).to_list(length=5000)

        by_role = {"ADMIN": 0, "HR": 0, "MANAGER": 0, "EMPLOYEE": 0}
        active_users = 0
        for u in users:
            r = u.get("role", "EMPLOYEE")
            by_role[r] = by_role.get(r, 0) + 1
            if u.get("is_active", False):
                active_users += 1

        emp_hr_map = {str(e["_id"]): (e.get("hr_id") or "").strip() for e in employees}
        assigned_counts: dict[str, int] = {}
        unassigned_employees = 0
        for e in employees:
            hid = (e.get("hr_id") or "").strip()
            if hid:
                assigned_counts[hid] = assigned_counts.get(hid, 0) + 1
            else:
                unassigned_employees += 1

        pending_by_hr: dict[str, int] = {}
        for d in pending_docs:
            hid = emp_hr_map.get(d.get("employee_id") or "", "")
            if hid:
                pending_by_hr[hid] = pending_by_hr.get(hid, 0) + 1

        total_emps = len(employees)
        avg_prog = round(sum(e.get("onboarding_progress", 0) for e in employees) / total_emps) if total_emps else 0
        hr_reps = [
            {
                "id": str(u["_id"]),
                "full_name": u.get("full_name", ""),
                "email": u.get("email", ""),
                "is_active": bool(u.get("is_active", False)),
                "assigned_employees": assigned_counts.get(str(u["_id"]), 0),
                "pending_documents": pending_by_hr.get(str(u["_id"]), 0),
            }
            for u in sorted([u for u in users if u.get("role") == "HR"], key=lambda x: (x.get("full_name") or "").lower())
        ]

        return {
            "authorized": True,
            "scope": "system_statistics",
            "users": {
                "total": len(users),
                "active": active_users,
                "inactive": len(users) - active_users,
                "by_role": by_role,
            },
            "onboarding_summary": {
                "total_employees": total_emps,
                "average_progress": avg_prog,
                "not_started": sum(1 for e in employees if e.get("onboarding_status") == "not_started"),
                "in_progress": sum(1 for e in employees if e.get("onboarding_status") == "in_progress"),
                "completed": sum(1 for e in employees if e.get("onboarding_status") == "completed"),
            },
            "hr_workload": {
                "unassigned_employees": unassigned_employees,
                "hr_representatives": hr_reps,
            },
            "collections": {
                "employees": total_emps,
                "onboarding_tasks": await db["onboarding_tasks"].count_documents({}),
                "documents": await db["documents"].count_documents({}),
                "policies": await db["policies"].count_documents({}),
                "audit_logs": await db["audit_logs"].count_documents({}),
            },
        }

    if role == "MANAGER":
        team = await query_team_onboarding_status(db, current_user)
        members = team.get("members", [])
        return {
            "authorized": True,
            "scope": "manager_team_statistics",
            "team_size": team["team_size"],
            "average_progress": team["average_progress"],
            "completed_employees": team["completed_employees"],
            "in_progress_employees": team["in_progress_employees"],
            "total_pending_tasks": sum(m["pending_tasks"] for m in members),
            "upcoming_joiners_count": sum(1 for m in members if m["is_upcoming_joiner"]),
        }

    if role == "HR":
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
        today = _today_iso()
        total_emps = len(employees)
        avg_prog = round(sum(e.get("onboarding_progress", 0) for e in employees) / total_emps) if total_emps else 0
        dept_map: dict[str, list[int]] = {}
        for e in employees:
            dept_map.setdefault(e.get("department", "General"), []).append(e.get("onboarding_progress", 0))

        payload: dict[str, Any] = {
            "authorized": True,
            "scope": "hr_assigned_onboarding_statistics",
            "total_employees": total_emps,
            "average_progress": avg_prog,
            "employee_onboarding_status": {
                "not_started": sum(1 for e in employees if e.get("onboarding_status") == "not_started"),
                "in_progress": sum(1 for e in employees if e.get("onboarding_status") == "in_progress"),
                "completed": sum(1 for e in employees if e.get("onboarding_status") == "completed"),
            },
            "task_status": {
                "total": len(tasks),
                "pending": sum(1 for t in tasks if t.get("status") == "pending"),
                "in_progress": sum(1 for t in tasks if t.get("status") == "in_progress"),
                "submitted": sum(1 for t in tasks if t.get("status") == "submitted"),
                "completed": sum(1 for t in tasks if t.get("status") == "completed"),
                "rejected": sum(1 for t in tasks if t.get("status") == "rejected"),
                "overdue": sum(1 for t in tasks if _is_overdue(t.get("due_date"), t.get("status"))),
            },
            "document_status": {
                "total": len(docs),
                "pending": sum(1 for d in docs if d.get("status") == "pending"),
                "approved": sum(1 for d in docs if d.get("status") == "approved"),
                "rejected": sum(1 for d in docs if d.get("status") == "rejected"),
            },
            "upcoming_joiners_count": sum(
                1
                for e in employees
                if ((e.get("joining_date") or e.get("start_date") or "")[:10] >= today)
            ),
        }
        if include_department_breakdown:
            payload["departments"] = [
                {
                    "department": dept,
                    "employee_count": len(scores),
                    "avg_progress": round(sum(scores) / len(scores)),
                }
                for dept, scores in sorted(dept_map.items())
            ]
        return payload

    return {"authorized": False, "error": "Access denied."}


class CompanyPolicyInput(BaseModel):
    query: str = Field(
        min_length=2,
        max_length=500,
        description="Natural language question or topic to search in published company policies.",
    )


async def query_company_policies(
    db: Any,
    current_user: dict[str, Any],
    *,
    query: str,
) -> dict[str, Any]:
    """Retrieve published company policy chunks via ChromaDB RAG with safe published-only filtering."""
    published_docs = (
        await db["policies"].find({"is_published": {"$ne": False}}).to_list(length=200)
    )
    published_ids = {str(p["_id"]) for p in published_docs}
    published_by_id = {str(p["_id"]): p for p in published_docs}

    if not published_docs:
        return {
            "authorized": True,
            "found": False,
            "sources": [],
            "policies": [],
            "message": "No published company policies are currently available.",
        }

    hits = search_policies(query, top_k=5, min_score=0.18)
    # Enforce published-only access even if vector store has stale or unlinked entries
    filtered_hits = [
        h for h in hits if h.get("policy_id") in published_ids
    ][:3]

    if not filtered_hits:
        # Keyword fallback ONLY against published policies (no guessing on unrelated queries)
        words = [
            w
            for w in re.findall(r"[a-z0-9]{4,}", query.lower())
            if w not in {"what", "when", "where", "which", "have", "does", "this", "that", "with", "from", "about"}
        ]
        kw_matches = []
        for p in published_docs:
            hay = f"{p.get('title', '')} {p.get('category', '')} {p.get('content', '')}".lower()
            if words and any(w in hay for w in words):
                kw_matches.append(
                    {
                        "policy_id": str(p["_id"]),
                        "title": p.get("title", "Company Policy"),
                        "category": p.get("category", "General"),
                        "source": p.get("file_name") or p.get("title", "Company Policy"),
                        "excerpt": (p.get("content") or "")[:500],
                        "score": None,
                    }
                )
        filtered_hits = kw_matches[:3]

    if not filtered_hits:
        return {
            "authorized": True,
            "found": False,
            "sources": [],
            "policies": [],
            "message": "No relevant information was found in the published company policies.",
        }

    sources: list[dict[str, Any]] = []
    seen_titles: set[str] = set()
    for h in filtered_hits:
        pid = h.get("policy_id", "")
        p_doc = published_by_id.get(pid, {})
        src_title = h.get("title") or p_doc.get("title", "Company Policy")
        if src_title not in seen_titles:
            seen_titles.add(src_title)
            sources.append(
                {
                    "policy_id": pid,
                    "title": src_title,
                    "category": h.get("category", p_doc.get("category", "General")),
                    "source": h.get("source") or p_doc.get("file_name") or src_title,
                }
            )

    return {
        "authorized": True,
        "found": True,
        "sources": sources,
        "policies": filtered_hits,
    }


class PolicyAcknowledgementInput(BaseModel):
    employee_id: str | None = Field(
        default=None,
        max_length=64,
        description="Optional employee ID (HR only; employees automatically check their own acknowledgements).",
    )


async def query_policy_acknowledgements(
    db: Any,
    current_user: dict[str, Any],
    *,
    employee_id: str | None = None,
) -> dict[str, Any]:
    """Check which published company policies the employee has acknowledged and which remain pending."""
    role = current_user.get("role")
    if role == "ADMIN":
        return {
            "authorized": False,
            "error": "Access denied: administrators do not access individual employee policy acknowledgements.",
        }

    if role == "EMPLOYEE":
        own_emp = await _get_authenticated_employee(db, current_user)
        if not own_emp:
            return {"authorized": True, "error": "No employee profile found for your account."}
        own_id = str(own_emp["_id"])
        if employee_id and employee_id.strip() not in {own_id, current_user["id"]}:
            return {
                "authorized": False,
                "error": "Access denied: employees may only view their own policy acknowledgements.",
            }
        target_emp = own_emp
    elif role == "MANAGER":
        return {
            "authorized": False,
            "error": "Access denied: individual policy acknowledgement records are restricted to Employees and HR.",
        }
    elif role == "HR":
        if not employee_id or not employee_id.strip():
            return {"authorized": True, "error": "Please provide an employee_id to inspect HR acknowledgement records."}
        oid = _safe_oid(employee_id)
        if not oid:
            return {"authorized": True, "error": "Invalid employee ID format."}
        target_emp = await db["employees"].find_one({"_id": oid})
        if not target_emp:
            return {"authorized": True, "error": "Employee record not found."}
        if target_emp.get("hr_id") != current_user["id"]:
            return {
                "authorized": False,
                "error": "Access denied: this employee is not assigned to you.",
            }
    else:
        return {"authorized": False, "error": "Access denied."}

    emp_id = str(target_emp["_id"])
    published = await db["policies"].find({"is_published": {"$ne": False}}).sort("created_at", -1).to_list(length=200)
    acks = await db["policy_acknowledgements"].find({"employee_id": emp_id}).to_list(length=500)
    ack_map = {(a.get("policy_id"), int(a.get("policy_version", 1))): a for a in acks}

    acknowledged_list = []
    pending_list = []
    for p in published:
        pid = str(p["_id"])
        pver = int(p.get("version", 1))
        ack_doc = ack_map.get((pid, pver))
        if ack_doc:
            ts = ack_doc.get("acknowledged_at")
            acknowledged_list.append(
                {
                    "policy_id": pid,
                    "title": p.get("title"),
                    "version": pver,
                    "acknowledged_at": ts.isoformat() if isinstance(ts, datetime) else str(ts or ""),
                }
            )
        else:
            pending_list.append({"policy_id": pid, "title": p.get("title"), "version": pver})

    return {
        "authorized": True,
        "employee_name": target_emp.get("full_name"),
        "total_published": len(published),
        "acknowledged_count": len(acknowledged_list),
        "pending_count": len(pending_list),
        "all_acknowledged": len(published) > 0 and len(pending_list) == 0,
        "acknowledged_policies": acknowledged_list,
        "pending_policies": pending_list,
    }


class ManagerAssignedTasksInput(BaseModel):
    employee_name: str | None = Field(
        default=None,
        max_length=120,
        description="Optional employee name or partial name (e.g. 'Jordan') to filter assigned team tasks.",
    )
    overdue_only: bool = Field(
        default=False,
        description="Set true to return only overdue tasks.",
    )
    include_completed: bool = Field(
        default=True,
        description="Include completed tasks as well as pending tasks so completion questions can be answered.",
    )
    manager_assigned_only: bool = Field(
        default=False,
        description="Set true to return only custom tasks assigned by a Manager.",
    )


async def query_manager_assigned_tasks(
    db: Any,
    current_user: dict[str, Any],
    *,
    employee_name: str | None = None,
    overdue_only: bool = False,
    include_completed: bool = True,
    manager_assigned_only: bool = False,
) -> dict[str, Any]:
    """Query onboarding tasks (pending, overdue, and completed) for a Manager's direct reports or HR."""
    role = current_user.get("role")
    if role not in {"MANAGER", "HR"}:
        return {
            "authorized": False,
            "error": "Access denied: team task tracking is restricted to Managers and HR.",
        }

    emp_query: dict[str, Any] = (
        {"manager_id": current_user["id"]}
        if role == "MANAGER"
        else ({"hr_id": current_user["id"]} if role == "HR" else {})
    )
    assigned_emps = await db["employees"].find(emp_query).sort("full_name", 1).to_list(length=500)

    if employee_name and employee_name.strip():
        q = employee_name.strip().lower()
        assigned_emps = [e for e in assigned_emps if q in (e.get("full_name") or "").lower()]

    emp_map = {str(e["_id"]): e for e in assigned_emps}
    emp_ids = list(emp_map.keys())
    if not emp_ids:
        return {
            "authorized": True,
            "total_tasks": 0,
            "manager_assigned_count": 0,
            "overdue_count": 0,
            "employees_needing_follow_up": [],
            "tasks": [],
        }

    task_query: dict[str, Any] = {"employee_id": {"$in": emp_ids}}
    if manager_assigned_only:
        task_query["assigned_by_role"] = "MANAGER"
    if not include_completed:
        task_query["status"] = {"$ne": "completed"}

    raw_tasks = await db["onboarding_tasks"].find(task_query).sort("due_date", 1).to_list(length=1000)

    items = []
    follow_up_map: dict[str, dict[str, Any]] = {}
    for t in raw_tasks:
        due = (t.get("due_date") or "")[:10]
        status_val = t.get("status", "pending")
        overdue = _is_overdue(due, status_val)
        if overdue_only and not overdue:
            continue

        eid = t.get("employee_id", "")
        emp = emp_map.get(eid, {})
        emp_full = emp.get("full_name", "Unknown")
        comp_at = t.get("completed_at")
        items.append(
            {
                "task_id": str(t["_id"]),
                "employee_id": eid,
                "employee_name": emp_full,
                "title": t.get("title"),
                "category": t.get("category"),
                "priority": t.get("priority"),
                "status": status_val,
                "due_date": due,
                "is_overdue": overdue,
                "assigned_by_role": t.get("assigned_by_role", "SYSTEM"),
                "assigned_by_name": t.get("assigned_by_name", ""),
                "completed_at": comp_at.isoformat() if isinstance(comp_at, datetime) else comp_at,
            }
        )
        if status_val != "completed":
            entry = follow_up_map.setdefault(
                emp_full,
                {"employee_name": emp_full, "pending_tasks": 0, "overdue_tasks": 0},
            )
            entry["pending_tasks"] += 1
            if overdue:
                entry["overdue_tasks"] += 1

    follow_up_list = sorted(
        follow_up_map.values(),
        key=lambda x: (-x["overdue_tasks"], -x["pending_tasks"], x["employee_name"]),
    )

    return {
        "authorized": True,
        "total_tasks": len(items),
        "manager_assigned_count": sum(1 for i in items if i["assigned_by_role"] == "MANAGER"),
        "completed_count": sum(1 for i in items if i["status"] == "completed"),
        "pending_count": sum(1 for i in items if i["status"] != "completed"),
        "overdue_count": sum(1 for i in items if i["is_overdue"]),
        "employees_needing_follow_up": follow_up_list,
        "tasks": items[:60],
    }


def build_authorized_tools(db: Any, current_user: dict[str, Any]) -> list[Any]:
    """Build the 6 required LangChain tools + policy search bound to the authenticated user."""

    @tool("get_employee_details", args_schema=EmployeeDetailsInput)
    async def get_employee_details(employee_id: str | None = None, search: str | None = None) -> str:
        """Retrieve authorized employee profile details (name, email, department, designation, joining date, manager, HR owner, and progress). Admin can search across the organization; HR only sees assigned employees; Managers only see direct reports; Employees only see themselves."""
        res = await query_employee_details(db, current_user, employee_id=employee_id, search=search)
        return json.dumps(res, ensure_ascii=False)

    @tool("get_onboarding_status", args_schema=OnboardingStatusInput)
    async def get_onboarding_status(employee_id: str | None = None) -> str:
        """Get onboarding progress percentage, completion status, and task/document summary scoped to the caller's role (Admin org-wide, HR assigned employees only, Manager direct reports only, Employee self only)."""
        res = await query_onboarding_status(db, current_user, employee_id=employee_id)
        return json.dumps(res, ensure_ascii=False)

    @tool("get_pending_tasks", args_schema=PendingTasksInput)
    async def get_pending_tasks(
        employee_id: str | None = None,
        overdue_only: bool = False,
        before_joining_only: bool = False,
    ) -> str:
        """List incomplete/pending onboarding tasks, priorities, due dates, and overdue flags within the caller's authorized scope."""
        res = await query_pending_tasks(
            db,
            current_user,
            employee_id=employee_id,
            overdue_only=overdue_only,
            before_joining_only=before_joining_only,
        )
        return json.dumps(res, ensure_ascii=False)

    @tool("get_document_status", args_schema=DocumentStatusInput)
    async def get_document_status(
        employee_id: str | None = None,
        status_filter: str | None = None,
    ) -> str:
        """Check uploaded onboarding documents, HR verification status (pending, approved, rejected), rejection reasons, and missing required documents within authorized scope. Denied for Admin."""
        res = await query_document_status(
            db,
            current_user,
            employee_id=employee_id,
            status_filter=status_filter,
        )
        return json.dumps(res, ensure_ascii=False)

    @tool("get_team_onboarding_status", args_schema=TeamOnboardingInput)
    async def get_team_onboarding_status(
        upcoming_joining_only: bool = False,
        department: str | None = None,
    ) -> str:
        """Get team-level onboarding progress, pending task counts, document verification rates, and upcoming joining dates for assigned direct reports (Manager and HR only)."""
        res = await query_team_onboarding_status(
            db,
            current_user,
            upcoming_joining_only=upcoming_joining_only,
            department=department,
        )
        return json.dumps(res, ensure_ascii=False)

    @tool("get_employee_statistics", args_schema=EmployeeStatisticsInput)
    async def get_employee_statistics(include_department_breakdown: bool = True) -> str:
        """Get aggregate user and onboarding statistics. Returns system-wide user counts for Admin, organization analytics for HR, and team metrics for Managers."""
        res = await query_employee_statistics(
            db,
            current_user,
            include_department_breakdown=include_department_breakdown,
        )
        return json.dumps(res, ensure_ascii=False)

    @tool("get_company_policies", args_schema=CompanyPolicyInput)
    async def get_company_policies(query: str) -> str:
        """Search published company onboarding policies, leave/PTO rules, required joining documents, IT setup, and handbook guidelines. Returns excerpts and source policy references."""
        res = await query_company_policies(db, current_user, query=query)
        return json.dumps(res, ensure_ascii=False)

    @tool("get_policy_acknowledgements", args_schema=PolicyAcknowledgementInput)
    async def get_policy_acknowledgements(employee_id: str | None = None) -> str:
        """Check whether the authenticated employee has read and acknowledged all published company policies, including policy versions, timestamps, and any remaining pending policies."""
        res = await query_policy_acknowledgements(db, current_user, employee_id=employee_id)
        return json.dumps(res, ensure_ascii=False)

    @tool("get_manager_assigned_tasks", args_schema=ManagerAssignedTasksInput)
    async def get_manager_assigned_tasks(
        employee_name: str | None = None,
        overdue_only: bool = False,
        include_completed: bool = True,
        manager_assigned_only: bool = False,
    ) -> str:
        """Retrieve onboarding tasks (pending, overdue, and completed) and follow-up needs for a Manager's directly assigned employees. Supports filtering by employee name (e.g. Jordan) and overdue status."""
        res = await query_manager_assigned_tasks(
            db,
            current_user,
            employee_name=employee_name,
            overdue_only=overdue_only,
            include_completed=include_completed,
            manager_assigned_only=manager_assigned_only,
        )
        return json.dumps(res, ensure_ascii=False)

    return [
        get_employee_details,
        get_onboarding_status,
        get_pending_tasks,
        get_document_status,
        get_team_onboarding_status,
        get_employee_statistics,
        get_company_policies,
        get_policy_acknowledgements,
        get_manager_assigned_tasks,
    ]
