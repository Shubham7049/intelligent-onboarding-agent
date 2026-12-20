"""Tests for Manager Assign Custom Onboarding Tasks, RBAC isolation, Employee/Manager sync, and AI Assistant queries."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ["MONGODB_URI"] = ""
os.environ["DATABASE_NAME"] = "intelligent_onboarding_mgr_tasks_test"
os.environ["JWT_SECRET"] = "test-secret-key-for-pytest-only-123456"
os.environ["ADMIN_EMAIL"] = "admin.mgrtask@example.com"
os.environ["ADMIN_PASSWORD"] = "AdminTest!2026"
os.environ["ADMIN_NAME"] = "MgrTask Admin"
os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_uploads_mgrtask")
os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_chroma_mgrtask")
os.environ["GROQ_API_KEY"] = ""

from app.config import get_settings

get_settings.cache_clear()

from app.main import app


@pytest.fixture(scope="module")
def client():
    os.environ["MONGODB_URI"] = ""
    os.environ["DATABASE_NAME"] = "intelligent_onboarding_mgr_tasks_test"
    os.environ["JWT_SECRET"] = "test-secret-key-for-pytest-only-123456"
    os.environ["ADMIN_EMAIL"] = "admin.mgrtask@example.com"
    os.environ["ADMIN_PASSWORD"] = "AdminTest!2026"
    os.environ["ADMIN_NAME"] = "MgrTask Admin"
    os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_uploads_mgrtask")
    os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_chroma_mgrtask")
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


def test_manager_custom_onboarding_tasks_workflow_and_rbac(client: TestClient):
    admin_tok = login_as(client, "admin.mgrtask@example.com", "AdminTest!2026")["access_token"]

    # Provision HR, Manager 1, Manager 2
    assert (
        client.post(
            "/api/v1/admin/users",
            headers=hdrs(admin_tok),
            json={"email": "hr.mt@example.com", "full_name": "HR Specialist", "role": "HR", "password": "HrPass!2026"},
        ).status_code
        == 201
    )
    mgr1_res = client.post(
        "/api/v1/admin/users",
        headers=hdrs(admin_tok),
        json={"email": "mgr1.mt@example.com", "full_name": "Alex Morgan", "role": "MANAGER", "password": "MgrPass!2026"},
    )
    assert mgr1_res.status_code == 201
    mgr1_id = mgr1_res.json()["user"]["id"]

    mgr2_res = client.post(
        "/api/v1/admin/users",
        headers=hdrs(admin_tok),
        json={"email": "mgr2.mt@example.com", "full_name": "Other Manager", "role": "MANAGER", "password": "MgrPass!2026"},
    )
    assert mgr2_res.status_code == 201
    mgr2_id = mgr2_res.json()["user"]["id"]

    hr_tok = login_as(client, "hr.mt@example.com", "HrPass!2026")["access_token"]
    mgr1_tok = login_as(client, "mgr1.mt@example.com", "MgrPass!2026")["access_token"]
    mgr2_tok = login_as(client, "mgr2.mt@example.com", "MgrPass!2026")["access_token"]

    # HR creates Jordan Patel assigned to Manager 1, and Sam Lee assigned to Manager 2
    jordan_res = client.post(
        "/api/v1/employees",
        headers=hdrs(hr_tok),
        json={
            "full_name": "Jordan Patel",
            "email": "jordan.patel@example.com",
            "department": "Engineering",
            "designation": "Software Engineer",
            "joining_date": "2026-12-28",
            "manager_id": mgr1_id,
            "initial_password": "JordanPass!2026",
        },
    )
    assert jordan_res.status_code == 201
    jordan_id = jordan_res.json()["employee"]["id"]

    sam_res = client.post(
        "/api/v1/employees",
        headers=hdrs(hr_tok),
        json={
            "full_name": "Sam Lee",
            "email": "sam.lee@example.com",
            "department": "Design",
            "designation": "Product Designer",
            "joining_date": "2026-12-29",
            "manager_id": mgr2_id,
            "initial_password": "SamPass!2026",
        },
    )
    assert sam_res.status_code == 201
    sam_id = sam_res.json()["employee"]["id"]

    jordan_tok = login_as(client, "jordan.patel@example.com", "JordanPass!2026")["access_token"]

    # 1. Manager 1 assigns "Development Environment Setup" to Jordan Patel
    assign_res = client.post(
        f"/api/v1/onboarding/{jordan_id}/tasks",
        headers=hdrs(mgr1_tok),
        json={
            "employee_id": jordan_id,
            "title": "Development Environment Setup",
            "description": "Install VS Code and required development tools. Configure Git and GitHub. Understand the team's development workflow.",
            "category": "IT Setup",
            "priority": "high",
            "due_date": "2026-12-30",
        },
    )
    assert assign_res.status_code == 201, assign_res.text
    assigned_task = assign_res.json()["task"]
    assert assigned_task["title"] == "Development Environment Setup"
    assert assigned_task["assigned_by_role"] == "MANAGER"
    assert assigned_task["assigned_by_name"] == "Alex Morgan"
    assert assigned_task["is_custom"] is True
    assert assigned_task["task_origin"] == "manager_custom"
    assert assigned_task["requires_hr_verification"] is False

    # Also assign an overdue Team Orientation task via manager endpoint alias
    overdue_res = client.post(
        f"/api/v1/manager/employees/{jordan_id}/tasks",
        headers=hdrs(mgr1_tok),
        json={
            "title": "Team Orientation",
            "description": "Attend team introduction session.",
            "category": "Team Orientation",
            "priority": "medium",
            "due_date": "2025-01-15",
        },
    )
    assert overdue_res.status_code == 201
    assert overdue_res.json()["task"]["is_overdue"] is True

    # HR existing task assignment still works & records HR attribution
    hr_task_res = client.post(
        "/api/v1/hr/tasks",
        headers=hdrs(hr_tok),
        json={
            "employee_id": jordan_id,
            "title": "HR Security Briefing",
            "description": "Complete annual compliance security video.",
            "category": "Compliance",
            "priority": "medium",
            "due_date": "2026-12-31",
        },
    )
    assert hr_task_res.status_code == 201
    assert hr_task_res.json()["task"]["assigned_by_role"] == "HR"
    assert hr_task_res.json()["task"]["task_origin"] == "hr_custom"

    # Security checks:
    # - Manager 2 cannot assign tasks to Manager 1's direct report Jordan Patel
    assert (
        client.post(
            f"/api/v1/onboarding/{jordan_id}/tasks",
            headers=hdrs(mgr2_tok),
            json={
                "title": "Unauthorized Task",
                "category": "Other",
                "priority": "low",
                "due_date": "2026-12-31",
            },
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/manager/employees/{jordan_id}/tasks",
            headers=hdrs(mgr2_tok),
            json={
                "title": "Unauthorized Task 2",
                "category": "Other",
                "priority": "low",
                "due_date": "2026-12-31",
            },
        ).status_code
        == 403
    )
    # - Employee cannot assign tasks to themselves or others via Manager or onboarding endpoints
    assert (
        client.post(
            f"/api/v1/onboarding/{jordan_id}/tasks",
            headers=hdrs(jordan_tok),
            json={
                "title": "Self Assigned",
                "category": "Other",
                "priority": "low",
                "due_date": "2026-12-31",
            },
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/manager/employees/{jordan_id}/tasks",
            headers=hdrs(jordan_tok),
            json={
                "title": "Self Assigned 2",
                "category": "Other",
                "priority": "low",
                "due_date": "2026-12-31",
            },
        ).status_code
        == 403
    )

    # 2. Employee Jordan logs in -> sees Standard (6) + 2 Manager + 1 HR tasks (9 total), plus notification
    my_tasks = client.get("/api/v1/onboarding/my-tasks", headers=hdrs(jordan_tok)).json()["tasks"]
    assert len(my_tasks) == 9
    dev_task = next(t for t in my_tasks if t["title"] == "Development Environment Setup")
    assert dev_task["assigned_by_role"] == "MANAGER"
    assert dev_task["task_origin"] == "manager_custom"

    notifs = client.get("/api/v1/notifications", headers=hdrs(jordan_tok)).json()["notifications"]
    assert any(
        n["title"] == "New Manager Onboarding Task Assigned"
        and "Development Environment Setup" in n["message"]
        for n in notifs
    )

    # Jordan completes "Development Environment Setup" with optional submission note
    complete_res = client.put(
        f"/api/v1/onboarding/tasks/{dev_task['id']}",
        headers=hdrs(jordan_tok),
        json={
            "status": "completed",
            "submission_notes": "VS Code, Python venv, and Git SSH configured cleanly.",
        },
    )
    assert complete_res.status_code == 200, complete_res.text
    assert complete_res.json()["task"]["status"] == "completed"
    assert complete_res.json()["onboarding_progress"] == round((1 / 9) * 100)

    # 3. Manager 1 sees updated status, task history, and overdue flag (submission_notes stays confidential)
    mgr_detail = client.get(f"/api/v1/manager/employees/{jordan_id}", headers=hdrs(mgr1_tok)).json()
    assert mgr_detail["employee"]["onboarding_progress"] == round((1 / 9) * 100)
    mgr_dev_task = next(t for t in mgr_detail["tasks"] if t["id"] == dev_task["id"])
    assert mgr_dev_task["status"] == "completed"
    assert mgr_dev_task["completed_at"] is not None
    assert "submission_notes" not in mgr_dev_task

    pending_act = client.get("/api/v1/manager/pending-activities", headers=hdrs(mgr1_tok)).json()
    overdue_orient = next(
        t for t in pending_act["pending_tasks"] if t["title"] == "Team Orientation"
    )
    assert overdue_orient["is_overdue"] is True

    # 4. Manager AI Assistant tests (covering all 5 prompt questions + cross-manager isolation)
    for msg, expected_snippet in [
        ("Which tasks have I assigned to Jordan?", "Development Environment Setup"),
        ("Which of my employees have pending onboarding tasks?", "Jordan Patel"),
        ("Are any assigned tasks overdue?", "Team Orientation"),
        ("Has Jordan completed the development environment setup?", "completed"),
        ("Which employees need follow-up?", "Jordan Patel"),
    ]:
        ai_res = client.post(
            "/api/v1/agent/chat",
            headers=hdrs(mgr1_tok),
            json={"message": msg},
        )
        assert ai_res.status_code == 200, ai_res.text
        body = ai_res.json()
        assert expected_snippet in body["reply"]
        assert "Sam Lee" not in body["reply"]
        assert any(
            t in body["tools_used"]
            for t in ("get_manager_assigned_tasks", "get_team_onboarding_status", "get_pending_tasks")
        )

    # Manager 2's AI queries must not see Jordan Patel
    mgr2_ai = client.post(
        "/api/v1/agent/chat",
        headers=hdrs(mgr2_tok),
        json={"message": "Which tasks have I assigned to Jordan?"},
    )
    assert mgr2_ai.status_code == 200
    assert "Jordan Patel" not in mgr2_ai.json()["reply"]
    assert "0 total" in mgr2_ai.json()["reply"]

    mgr2_team_ai = client.post(
        "/api/v1/agent/chat",
        headers=hdrs(mgr2_tok),
        json={"message": "Which of my employees have pending onboarding tasks?"},
    )
    assert mgr2_team_ai.status_code == 200
    assert "Sam Lee" in mgr2_team_ai.json()["reply"]
    assert "Jordan Patel" not in mgr2_team_ai.json()["reply"]

    # Unused sam_id assertion sanity check (HR can still view Sam)
    assert client.get(f"/api/v1/employees/{sam_id}", headers=hdrs(hr_tok)).status_code == 200
