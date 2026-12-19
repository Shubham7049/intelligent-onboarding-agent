"""Development seed script for Intelligent Onboarding Agent.

Creates demo accounts across all 4 roles (ADMIN, HR, MANAGER, EMPLOYEE),
sample employee profiles, onboarding tasks, company policies (indexed in ChromaDB),
and notifications for local demonstration.

Do NOT use these demo passwords in production.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from app.config import get_settings
from app.db import close_mongo_connection, connect_to_mongo, get_db
from app.security import hash_password
from app.services.audit import recalculate_employee_progress
from app.services.onboarding import generate_default_onboarding_tasks
from app.services.rag import index_policy_document

DEMO_POLICIES = [
    {
        "title": "Leave & Paid Time Off (PTO) Policy",
        "category": "Benefits & Leave",
        "content": (
            "Full-time employees receive 20 days of Paid Time Off (PTO) per calendar year, accruing monthly, "
            "plus 10 public holidays and 8 paid sick days. New hires may begin taking accrued PTO after completing "
            "their first 30 days. Submit leave requests in the HR portal at least 5 business days in advance for "
            "vacations longer than 2 days."
        ),
    },
    {
        "title": "IT Setup & Information Security Policy",
        "category": "IT & Security",
        "content": (
            "All employees must enable Multi-Factor Authentication (MFA) on their corporate Google Workspace, "
            "Slack, and VPN accounts within 48 hours of their start date. Laptops must have full-disk encryption "
            "enabled and auto-lock within 5 minutes. Never store company credentials or customer data in personal "
            "cloud drives."
        ),
    },
    {
        "title": "Remote Work & Equipment Reimbursement Policy",
        "category": "Workplace",
        "content": (
            "New hires are eligible for a one-time $750 home-office ergonomic equipment stipend during their first "
            "60 days. Eligible items include ergonomic chairs, external monitors, keyboards, and webcams. Submit "
            "itemized receipts to HR via the Onboarding portal for reimbursement on the next payroll cycle."
        ),
    },
]


async def seed_demo_data() -> None:
    await connect_to_mongo()
    db = get_db()
    settings = get_settings()
    now = datetime.now(timezone.utc)

    demo_users = [
        {
            "email": "admin@onboardai.com",
            "full_name": "System Administrator (Admin Demo)",
            "password": "AdminDemo!2026",
            "role": "ADMIN",
        },
        {
            "email": "hr@onboardai.com",
            "full_name": "Priya Nair (HR Demo)",
            "password": "HrDemo!2026",
            "role": "HR",
        },
        {
            "email": "manager@onboardai.com",
            "full_name": "Alex Rivera (Manager Demo)",
            "password": "ManagerDemo!2026",
            "role": "MANAGER",
        },
        {
            "email": "employee@onboardai.com",
            "full_name": "Jordan Patel (Employee Demo)",
            "password": "EmployeeDemo!2026",
            "role": "EMPLOYEE",
        },
        {
            "email": "maya.chen@onboardai.com",
            "full_name": "Maya Chen (Employee Demo)",
            "password": "EmployeeDemo!2026",
            "role": "EMPLOYEE",
        },
    ]

    user_ids: dict[str, str] = {}
    for u in demo_users:
        existing = await db["users"].find_one({"email": u["email"]})
        if existing:
            user_ids[u["email"]] = str(existing["_id"])
            continue
        res = await db["users"].insert_one(
            {
                "email": u["email"],
                "full_name": u["full_name"],
                "password_hash": hash_password(u["password"]),
                "role": u["role"],
                "is_active": True,
                "created_at": now,
                "updated_at": now,
            }
        )
        user_ids[u["email"]] = str(res.inserted_id)

    manager_id = user_ids["manager@onboardai.com"]
    hr_id = user_ids["hr@onboardai.com"]

    demo_employees = [
        {
            "user_id": user_ids["employee@onboardai.com"],
            "full_name": "Jordan Patel (Employee Demo)",
            "email": "employee@onboardai.com",
            "department": "Engineering",
            "designation": "Software Engineer",
            "job_title": "Software Engineer",
            "location": "Hybrid - Bengaluru",
            "joining_date": "2026-12-21",
            "start_date": "2026-12-21",
            "phone": "+1-555-0142",
            "employment_status": "onboarding",
            "manager_id": manager_id,
        },
        {
            "user_id": user_ids["maya.chen@onboardai.com"],
            "full_name": "Maya Chen (Employee Demo)",
            "email": "maya.chen@onboardai.com",
            "department": "Product",
            "designation": "Product Designer",
            "job_title": "Product Designer",
            "location": "Remote",
            "joining_date": "2026-12-28",
            "start_date": "2026-12-28",
            "phone": "+1-555-0198",
            "employment_status": "onboarding",
            "manager_id": manager_id,
        },
    ]

    emp_ids: dict[str, str] = {}
    for emp in demo_employees:
        existing_emp = await db["employees"].find_one({"email": emp["email"]})
        if existing_emp:
            emp_ids[emp["email"]] = str(existing_emp["_id"])
            continue
        res = await db["employees"].insert_one(
            {
                **emp,
                "onboarding_status": "not_started",
                "onboarding_progress": 0,
                "created_by": hr_id,
                "created_at": now,
                "updated_at": now,
            }
        )
        emp_ids[emp["email"]] = str(res.inserted_id)

    jordan_emp_id = emp_ids["employee@onboardai.com"]
    if await db["onboarding_tasks"].count_documents({"employee_id": jordan_emp_id}) == 0:
        await generate_default_onboarding_tasks(
            db,
            employee_id=jordan_emp_id,
            user_id=user_ids["employee@onboardai.com"],
            assigned_by=hr_id,
            joining_date="2026-12-21",
        )

    maya_emp_id = emp_ids["maya.chen@onboardai.com"]
    if await db["onboarding_tasks"].count_documents({"employee_id": maya_emp_id}) == 0:
        await generate_default_onboarding_tasks(
            db,
            employee_id=maya_emp_id,
            user_id=user_ids["maya.chen@onboardai.com"],
            assigned_by=hr_id,
            joining_date="2026-12-28",
        )

    for pol in DEMO_POLICIES:
        existing_pol = await db["policies"].find_one({"title": pol["title"]})
        if existing_pol:
            pol_id = str(existing_pol["_id"])
        else:
            res = await db["policies"].insert_one(
                {
                    **pol,
                    "source_type": "seed",
                    "created_by": hr_id,
                    "created_at": now,
                    "updated_at": now,
                }
            )
            pol_id = str(res.inserted_id)
        index_policy_document(pol_id, pol["title"], pol["category"], pol["content"])

    print("Demo seed completed successfully.")
    await close_mongo_connection()


if __name__ == "__main__":
    asyncio.run(seed_demo_data())
