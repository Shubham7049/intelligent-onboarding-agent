"""Stage 2 tests: Multi-HR ownership isolation across APIs, analytics, notifications, tasks, documents, and AI assistant."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ["MONGODB_URI"] = ""
os.environ["DATABASE_NAME"] = "intelligent_onboarding_hr_stage2_test"
os.environ["JWT_SECRET"] = "test-secret-key-for-pytest-only-123456"
os.environ["ADMIN_EMAIL"] = "admin.hrstage2@example.com"
os.environ["ADMIN_PASSWORD"] = "AdminTest!2026"
os.environ["ADMIN_NAME"] = "Stage2 Admin"
os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_uploads_hrstage2")
os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_chroma_hrstage2")
os.environ["GROQ_API_KEY"] = ""

from app.config import get_settings

get_settings.cache_clear()

from app.db import get_db
from app.main import app
from app.services.agent_tools import (
    query_document_status,
    query_employee_details,
    query_onboarding_status,
    query_pending_tasks,
    query_policy_acknowledgements,
)


@pytest.fixture(scope="module")
def client():
    os.environ["MONGODB_URI"] = ""
    os.environ["DATABASE_NAME"] = "intelligent_onboarding_hr_stage2_test"
    os.environ["JWT_SECRET"] = "test-secret-key-for-pytest-only-123456"
    os.environ["ADMIN_EMAIL"] = "admin.hrstage2@example.com"
    os.environ["ADMIN_PASSWORD"] = "AdminTest!2026"
    os.environ["ADMIN_NAME"] = "Stage2 Admin"
    os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_uploads_hrstage2")
    os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_chroma_hrstage2")
    os.environ["GROQ_API_KEY"] = ""
    get_settings.cache_clear()
    with TestClient(app) as c:
        yield c


def login_as(client: TestClient, email: str, password: str) -> dict:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()


def hdrs(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def make_pdf(text: str) -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), text)
    return doc.tobytes()


def test_stage2_multi_hr_isolation_rbac_notifications_and_ai(client: TestClient):
    admin_login = login_as(client, "admin.hrstage2@example.com", "AdminTest!2026")
    admin_h = hdrs(admin_login["access_token"])

    # Create HR 1, HR 2, and Manager
    hr1 = client.post(
        "/api/v1/admin/users",
        headers=admin_h,
        json={"email": "hr1.s2@example.com", "full_name": "HR Alpha", "role": "HR", "password": "HrPass!2026"},
    ).json()["user"]
    hr2 = client.post(
        "/api/v1/admin/users",
        headers=admin_h,
        json={"email": "hr2.s2@example.com", "full_name": "HR Beta", "role": "HR", "password": "HrPass!2026"},
    ).json()["user"]
    mgr = client.post(
        "/api/v1/admin/users",
        headers=admin_h,
        json={"email": "mgr.s2@example.com", "full_name": "Team Lead", "role": "MANAGER", "password": "MgrPass!2026"},
    ).json()["user"]

    hr1_h = hdrs(login_as(client, "hr1.s2@example.com", "HrPass!2026")["access_token"])
    hr2_h = hdrs(login_as(client, "hr2.s2@example.com", "HrPass!2026")["access_token"])
    mgr_h = hdrs(login_as(client, "mgr.s2@example.com", "MgrPass!2026")["access_token"])

    # HR 1 publishes a policy for acknowledgement notification check
    pol = client.post(
        "/api/v1/hr/policies",
        headers=hr1_h,
        json={
            "title": "Stage 2 Policy",
            "category": "Compliance",
            "content": "Follow onboarding confidentiality and security guidelines at all times.",
            "is_published": True,
        },
    ).json()["policy"]

    # HR 1 creates Emp 1 (owned by HR 1)
    emp1 = client.post(
        "/api/v1/employees",
        headers=hr1_h,
        json={
            "full_name": "Alice Alpha",
            "email": "alice.s2@example.com",
            "department": "Engineering",
            "designation": "Backend Dev",
            "joining_date": "2026-12-28",
            "manager_id": mgr["id"],
            "initial_password": "EmpPass!2026",
        },
    ).json()["employee"]

    # Admin creates Emp 2 assigned to HR 2, and Emp 3 unassigned
    emp2 = client.post(
        "/api/v1/employees",
        headers=admin_h,
        json={
            "full_name": "Bob Beta",
            "email": "bob.s2@example.com",
            "department": "Design",
            "designation": "UI Designer",
            "joining_date": "2026-12-29",
            "hr_id": hr2["id"],
            "manager_id": mgr["id"],
            "initial_password": "EmpPass!2026",
        },
    ).json()["employee"]

    emp3 = client.post(
        "/api/v1/employees",
        headers=admin_h,
        json={
            "full_name": "Charlie Unassigned",
            "email": "charlie.s2@example.com",
            "department": "Operations",
            "designation": "Ops Specialist",
            "joining_date": "2026-12-30",
            "manager_id": mgr["id"],
            "initial_password": "EmpPass!2026",
        },
    ).json()["employee"]

    emp1_h = hdrs(login_as(client, "alice.s2@example.com", "EmpPass!2026")["access_token"])
    emp2_h = hdrs(login_as(client, "bob.s2@example.com", "EmpPass!2026")["access_token"])
    emp3_h = hdrs(login_as(client, "charlie.s2@example.com", "EmpPass!2026")["access_token"])

    # 1. Employee directory isolation (+ client-supplied ?hr_id spoof ignored for HR)
    hr1_list = client.get(f"/api/v1/employees?hr_id={hr2['id']}", headers=hr1_h).json()["employees"]
    assert [e["id"] for e in hr1_list] == [emp1["id"]]
    hr1_alt_list = client.get("/api/v1/hr/employees", headers=hr1_h).json()["employees"]
    assert [e["id"] for e in hr1_alt_list] == [emp1["id"]]

    hr2_list = client.get("/api/v1/employees", headers=hr2_h).json()["employees"]
    assert [e["id"] for e in hr2_list] == [emp2["id"]]

    # Admin retains org-wide access and can filter by hr_id / unassigned
    adm_all = client.get("/api/v1/employees", headers=admin_h).json()["employees"]
    assert {e["id"] for e in adm_all} >= {emp1["id"], emp2["id"], emp3["id"]}
    adm_unassigned = client.get("/api/v1/employees?hr_id=unassigned", headers=admin_h).json()["employees"]
    assert [e["id"] for e in adm_unassigned] == [emp3["id"]]

    # 2. HR 1 cannot view or edit HR 2's or unassigned employee; cannot reassign hr_id
    assert client.get(f"/api/v1/employees/{emp2['id']}", headers=hr1_h).status_code == 403
    assert client.get(f"/api/v1/employees/{emp3['id']}", headers=hr1_h).status_code == 403
    assert client.put(f"/api/v1/employees/{emp2['id']}", headers=hr1_h, json={"location": "NYC"}).status_code == 403
    assert client.patch(f"/api/v1/hr/employees/{emp2['id']}", headers=hr1_h, json={"location": "NYC"}).status_code == 403
    assert (
        client.put(
            f"/api/v1/employees/{emp1['id']}",
            headers=hr1_h,
            json={"hr_id": hr2["id"]},
        ).status_code
        == 403
    )

    # 3. Document upload notifications + isolation + cross-HR download/verify blocking
    doc1 = client.post(
        "/api/v1/documents/upload",
        headers=emp1_h,
        data={"title": "Alice ID", "doc_type": "Identity Proof"},
        files={"file": ("alice_id.pdf", make_pdf("Alice ID"), "application/pdf")},
    ).json()["document"]
    doc2 = client.post(
        "/api/v1/documents/upload",
        headers=emp2_h,
        data={"title": "Bob ID", "doc_type": "Identity Proof"},
        files={"file": ("bob_id.pdf", make_pdf("Bob ID"), "application/pdf")},
    ).json()["document"]
    doc3 = client.post(
        "/api/v1/documents/upload",
        headers=emp3_h,
        data={"title": "Charlie ID", "doc_type": "Identity Proof"},
        files={"file": ("charlie_id.pdf", make_pdf("Charlie ID"), "application/pdf")},
    ).json()["document"]

    # Emp 1 rich personal info (completes personal_info task -> 1/6) & Emp 2 policy ack (completes policy_ack task -> 1/6)
    assert (
        client.put(
            "/api/v1/employees/me/personal-info",
            headers=emp1_h,
            json={
                "personal_email": "alice.personal@example.com",
                "phone": "+1-555-1111",
                "date_of_birth": "1996-05-10",
                "current_address": "10 Alpha St",
                "permanent_address": "10 Alpha St",
                "emergency_contact_name": "Sam Alpha",
                "emergency_contact_relationship": "Sibling",
                "emergency_contact_phone": "+1-555-9999",
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/employee/policies/acknowledge",
            headers=emp2_h,
            json={"policy_id": pol["id"], "acknowledged": True},
        ).status_code
        == 200
    )

    hr1_notifs = client.get("/api/v1/notifications", headers=hr1_h).json()["notifications"]
    hr2_notifs = client.get("/api/v1/notifications", headers=hr2_h).json()["notifications"]
    adm_notifs = client.get("/api/v1/notifications", headers=admin_h).json()["notifications"]

    assert any("Alice Alpha" in n["message"] for n in hr1_notifs)
    assert not any("Bob Beta" in n["message"] or "Charlie Unassigned" in n["message"] for n in hr1_notifs)

    assert any("Bob Beta" in n["message"] for n in hr2_notifs)
    assert not any("Alice Alpha" in n["message"] or "Charlie Unassigned" in n["message"] for n in hr2_notifs)

    assert any("Charlie Unassigned" in n["message"] for n in adm_notifs)

    # Document listing, download & verification isolation
    assert [d["id"] for d in client.get("/api/v1/documents", headers=hr1_h).json()["documents"]] == [doc1["id"]]
    assert [d["id"] for d in client.get("/api/v1/hr/documents", headers=hr2_h).json()["documents"]] == [doc2["id"]]
    assert client.get(f"/api/v1/documents?employee_id={emp2['id']}", headers=hr1_h).status_code == 403

    assert client.get(f"/api/v1/documents/{doc2['id']}/download", headers=hr1_h).status_code == 403
    assert client.get(f"/api/v1/hr/documents/{doc2['id']}/download", headers=hr1_h).status_code == 403
    assert (
        client.put(
            f"/api/v1/documents/{doc2['id']}/verify",
            headers=hr1_h,
            json={"status": "approved"},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/hr/documents/{doc2['id']}/review",
            headers=hr1_h,
            json={"status": "approved"},
        ).status_code
        == 403
    )

    # Admin can access any document
    assert client.get(f"/api/v1/documents/{doc3['id']}/download", headers=admin_h).status_code == 200

    # HR 1 approves Alice's doc -> Alice reaches 17%, Bob stays 0%
    assert (
        client.put(
            f"/api/v1/documents/{doc1['id']}/verify",
            headers=hr1_h,
            json={"status": "approved", "review_notes": "Valid ID"},
        ).status_code
        == 200
    )

    # 4. Onboarding tasks isolation
    hr1_tasks = client.get("/api/v1/hr/tasks", headers=hr1_h).json()["tasks"]
    assert all(t["employee_id"] == emp1["id"] for t in hr1_tasks)
    assert client.get(f"/api/v1/hr/tasks?employee_id={emp2['id']}", headers=hr1_h).status_code == 403
    assert client.get(f"/api/v1/onboarding/{emp2['id']}/tasks", headers=hr1_h).status_code == 403
    assert (
        client.post(
            f"/api/v1/onboarding/{emp2['id']}/tasks",
            headers=hr1_h,
            json={"title": "Cross HR Task", "category": "Compliance", "priority": "low", "due_date": "2026-12-31"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/hr/tasks",
            headers=hr1_h,
            json={
                "employee_id": emp2["id"],
                "title": "Cross HR Task 2",
                "category": "Compliance",
                "priority": "low",
                "due_date": "2026-12-31",
            },
        ).status_code
        == 403
    )

    emp2_tasks = client.get("/api/v1/hr/tasks", headers=hr2_h).json()["tasks"]
    assert all(t["employee_id"] == emp2["id"] for t in emp2_tasks)
    target_emp2_task = emp2_tasks[0]
    assert (
        client.put(
            f"/api/v1/onboarding/tasks/{target_emp2_task['id']}",
            headers=hr1_h,
            json={"status": "in_progress"},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/onboarding/tasks/{target_emp2_task['id']}",
            headers=hr1_h,
            json={"status": "in_progress"},
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"/api/v1/onboarding/tasks/{target_emp2_task['id']}/notes",
            headers=hr1_h,
            json={"submission_notes": "Cross HR note"},
        ).status_code
        == 403
    )

    # 5. HR analytics isolation (emp1 has personal_info + ID proof = 2/6 -> 33%; emp2 has policy_ack = 1/6 -> 17%)
    an1 = client.get("/api/v1/hr/analytics", headers=hr1_h).json()
    assert an1["summary"]["total_employees"] == 1
    assert an1["summary"]["average_progress"] == 33
    assert an1["document_status"]["approved"] == 1
    assert an1["document_status"]["pending"] == 0
    assert an1["task_status"]["completed"] == 2
    assert [d["department"] for d in an1["departments"]] == ["Engineering"]

    an2 = client.get("/api/v1/hr/analytics", headers=hr2_h).json()
    assert an2["summary"]["total_employees"] == 1
    assert an2["summary"]["average_progress"] == 17
    assert an2["document_status"]["pending"] == 1
    assert an2["document_status"]["approved"] == 0
    assert an2["task_status"]["completed"] == 1
    assert [d["department"] for d in an2["departments"]] == ["Design"]

    # 6. HR AI assistant scoping + direct tool ID spoofing prevention
    chat_hr1 = client.post(
        "/api/v1/agent/chat",
        headers=hr1_h,
        json={"message": "How many employees are onboarding and which documents are pending?"},
    )
    assert chat_hr1.status_code == 200
    assert "Total employees: 1" in chat_hr1.json()["reply"]
    assert "0 pending" in chat_hr1.json()["reply"]
    assert "Bob Beta" not in chat_hr1.json()["reply"]

    chat_hr2 = client.post(
        "/api/v1/agent/chat",
        headers=hr2_h,
        json={"message": "How many employees are onboarding and which documents are pending?"},
    )
    assert chat_hr2.status_code == 200
    assert "Total employees: 1" in chat_hr2.json()["reply"]
    assert "1 pending" in chat_hr2.json()["reply"]
    assert "Alice Alpha" not in chat_hr2.json()["reply"]

    async def check_ai_tool_isolation() -> None:
        db = get_db()
        hr1_user = {"id": hr1["id"], "role": "HR"}
        for fn in (
            query_employee_details,
            query_onboarding_status,
            query_pending_tasks,
            query_document_status,
            query_policy_acknowledgements,
        ):
            res = await fn(db, hr1_user, employee_id=emp2["id"])
            assert res["authorized"] is False

    asyncio.run(check_ai_tool_isolation())

    # 7. Manager & Employee workflows remain intact
    mgr_emps = client.get("/api/v1/manager/employees", headers=mgr_h).json()["employees"]
    assert {e["id"] for e in mgr_emps} == {emp1["id"], emp2["id"], emp3["id"]}
    mgr_assign = client.post(
        f"/api/v1/manager/employees/{emp2['id']}/tasks",
        headers=mgr_h,
        json={
            "title": "UI Tooling Setup",
            "category": "IT Setup",
            "priority": "medium",
            "due_date": "2026-12-31",
        },
    )
    assert mgr_assign.status_code == 201
