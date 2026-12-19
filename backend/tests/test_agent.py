"""Tests for the LangGraph Onboarding Assistant, 6 authorized tools, RBAC, and conversation persistence."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, ToolMessage

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ["MONGODB_URI"] = ""
os.environ["DATABASE_NAME"] = "intelligent_onboarding_agent_test"
os.environ["JWT_SECRET"] = "test-secret-key-for-agent-pytest-123456"
os.environ["ADMIN_EMAIL"] = "admin@agenttest.com"
os.environ["ADMIN_PASSWORD"] = "AdminAgent!2026"
os.environ["ADMIN_NAME"] = "Agent Admin"
os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_agent_uploads")
os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_agent_chroma")
os.environ["GROQ_API_KEY"] = ""

from app.config import get_settings

get_settings.cache_clear()

from app.db import get_db
from app.main import app
from app.services.agent import run_onboarding_assistant
from app.services.agent_tools import (
    query_document_status,
    query_employee_details,
    query_employee_statistics,
    query_onboarding_status,
    query_pending_tasks,
    query_team_onboarding_status,
)


class ScriptedToolCallingLLM:
    """Deterministic LLM test double that emits real LangChain tool_calls for LangGraph execution."""

    def __init__(self, tool_name: str, tool_args: dict[str, Any], loop_forever: bool = False):
        self.tool_name = tool_name
        self.tool_args = tool_args
        self.loop_forever = loop_forever
        self.calls = 0

    async def ainvoke(self, messages: list[Any]) -> AIMessage:
        self.calls += 1
        last = messages[-1]
        if self.loop_forever or not isinstance(last, ToolMessage):
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": f"call_{self.calls}",
                        "name": self.tool_name,
                        "args": self.tool_args,
                    }
                ],
            )
        return AIMessage(content=f"Tool {self.tool_name} returned: {last.content}")


@pytest.fixture(scope="module")
def client():
    os.environ["MONGODB_URI"] = ""
    os.environ["DATABASE_NAME"] = "intelligent_onboarding_agent_test"
    os.environ["JWT_SECRET"] = "test-secret-key-for-agent-pytest-123456"
    os.environ["ADMIN_EMAIL"] = "admin@agenttest.com"
    os.environ["ADMIN_PASSWORD"] = "AdminAgent!2026"
    os.environ["ADMIN_NAME"] = "Agent Admin"
    os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_agent_uploads")
    os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_agent_chroma")
    os.environ["GROQ_API_KEY"] = ""
    get_settings.cache_clear()
    with TestClient(app) as c:
        yield c


def login_as(client: TestClient, email: str, password: str) -> dict[str, Any]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()


def hdrs(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_agent_endpoints_rbac_tools_and_persistence(client: TestClient):
    # Unauthenticated access must be denied
    assert client.post("/api/v1/agent/chat", json={"message": "hello"}).status_code == 401
    assert client.get("/api/v1/agent/conversations").status_code == 401

    admin_login = login_as(client, "admin@agenttest.com", "AdminAgent!2026")
    admin_h = hdrs(admin_login["access_token"])

    # Provision HR, Manager 1, Manager 2
    assert (
        client.post(
            "/api/v1/admin/users",
            headers=admin_h,
            json={"email": "hr@agenttest.com", "full_name": "HR One", "password": "HrPass!2026", "role": "HR"},
        ).status_code
        == 201
    )
    mgr1 = client.post(
        "/api/v1/admin/users",
        headers=admin_h,
        json={"email": "mgr1@agenttest.com", "full_name": "Manager One", "password": "MgrPass!2026", "role": "MANAGER"},
    ).json()["user"]
    mgr2 = client.post(
        "/api/v1/admin/users",
        headers=admin_h,
        json={"email": "mgr2@agenttest.com", "full_name": "Manager Two", "password": "MgrPass!2026", "role": "MANAGER"},
    ).json()["user"]

    hr_login = login_as(client, "hr@agenttest.com", "HrPass!2026")
    hr_h = hdrs(hr_login["access_token"])

    # HR creates two employees: Emp1 under Mgr1, Emp2 under Mgr2
    emp1 = client.post(
        "/api/v1/employees",
        headers=hr_h,
        json={
            "full_name": "Alice Employee",
            "email": "alice@agenttest.com",
            "department": "Engineering",
            "designation": "Backend Engineer",
            "joining_date": "2026-12-20",
            "manager_id": mgr1["id"],
            "initial_password": "EmpPass!2026",
        },
    ).json()["employee"]

    emp2 = client.post(
        "/api/v1/employees",
        headers=hr_h,
        json={
            "full_name": "Bob Employee",
            "email": "bob@agenttest.com",
            "department": "Design",
            "designation": "Product Designer",
            "joining_date": "2026-12-22",
            "manager_id": mgr2["id"],
            "initial_password": "EmpPass!2026",
        },
    ).json()["employee"]

    alice_login = login_as(client, "alice@agenttest.com", "EmpPass!2026")
    alice_h = hdrs(alice_login["access_token"])
    mgr1_login = login_as(client, "mgr1@agenttest.com", "MgrPass!2026")
    mgr1_h = hdrs(mgr1_login["access_token"])

    # Alice uploads a valid PDF Identity Proof (pending review)
    pdf = pymupdf.open()
    pdf.new_page().insert_text((72, 72), "Alice Passport")
    pdf_bytes = pdf.tobytes()
    pdf.close()
    up = client.post(
        "/api/v1/documents/upload",
        headers=alice_h,
        data={"title": "Alice Passport", "doc_type": "Identity Proof"},
        files={"file": ("passport.pdf", pdf_bytes, "application/pdf")},
    )
    assert up.status_code == 201

    # 1 & 2. Employee asks for personal onboarding status & conversation persists
    c1 = client.post(
        "/api/v1/agent/chat",
        headers=alice_h,
        json={"message": "What is my onboarding status and which tasks are pending?"},
    )
    assert c1.status_code == 200, c1.text
    c1_data = c1.json()
    convo_id = c1_data["conversation_id"]
    assert "get_onboarding_status" in c1_data["tools_used"]
    assert "get_pending_tasks" in c1_data["tools_used"]
    assert len(c1_data["activities"]) >= 2

    # 3. Employee asks for document status in same conversation
    c2 = client.post(
        "/api/v1/agent/chat",
        headers=alice_h,
        json={"message": "Has my identity document been approved?", "conversation_id": convo_id},
    )
    assert c2.status_code == 200
    assert "get_document_status" in c2.json()["tools_used"]
    assert "1 pending" in c2.json()["reply"]

    # 8. Conversation history persists & cross-user access is denied (403)
    conv_list = client.get("/api/v1/agent/conversations", headers=alice_h)
    assert conv_list.status_code == 200
    assert any(c["id"] == convo_id for c in conv_list.json()["conversations"])

    conv_detail = client.get(f"/api/v1/agent/conversations/{convo_id}", headers=alice_h)
    assert conv_detail.status_code == 200
    convo = conv_detail.json()["conversation"]
    assert convo["user_role"] == "EMPLOYEE"
    assert len(convo["messages"]) == 4

    # HR or Manager cannot read Alice's private conversation
    assert client.get(f"/api/v1/agent/conversations/{convo_id}", headers=hr_h).status_code == 403
    assert client.get(f"/api/v1/agent/conversations/{convo_id}", headers=mgr1_h).status_code == 403

    # 4. HR requests pending document statistics
    hr_chat = client.post(
        "/api/v1/agent/chat",
        headers=hr_h,
        json={"message": "Which employees have pending documents?"},
    )
    assert hr_chat.status_code == 200
    assert "get_document_status" in hr_chat.json()["tools_used"]
    assert "1 pending" in hr_chat.json()["reply"]

    # 5. Manager requests team progress
    mgr_chat = client.post(
        "/api/v1/agent/chat",
        headers=mgr1_h,
        json={"message": "How is my team's onboarding progressing?"},
    )
    assert mgr_chat.status_code == 200
    assert "get_team_onboarding_status" in mgr_chat.json()["tools_used"]
    assert "Team size: 1" in mgr_chat.json()["reply"]

    # Admin requests system-level statistics
    adm_chat = client.post(
        "/api/v1/agent/chat",
        headers=admin_h,
        json={"message": "How many active users and HR/manager accounts exist?"},
    )
    assert adm_chat.status_code == 200
    assert "get_employee_statistics" in adm_chat.json()["tools_used"]
    assert "HR: 1" in adm_chat.json()["reply"]

    # Now verify REAL LangGraph StateGraph + ToolNode execution & RBAC enforcement via async loop
    import anyio

    async def verify_langgraph_and_tool_rbac():
        db = get_db()
        alice_user = alice_login["user"]
        hr_user = hr_login["user"]
        mgr1_user = mgr1_login["user"]
        admin_user = admin_login["user"]

        # 2. Verify actual LangGraph tool-calling loop executes get_onboarding_status
        res_ok = await run_onboarding_assistant(
            db=db,
            current_user=alice_user,
            history=[],
            user_message="What is my onboarding status?",
            llm_override=ScriptedToolCallingLLM("get_onboarding_status", {}),
        )
        assert res_ok["tools_used"] == ["get_onboarding_status"]
        assert "Alice Employee" in res_ok["reply"]

        # 6. Employee attempts to access another employee's information via LangGraph tool call -> DENIED
        res_cross = await run_onboarding_assistant(
            db=db,
            current_user=alice_user,
            history=[],
            user_message="Show me Bob's profile",
            llm_override=ScriptedToolCallingLLM("get_employee_details", {"employee_id": emp2["id"]}),
        )
        assert res_cross["tools_used"] == ["get_employee_details"]
        assert '"authorized": false' in res_cross["reply"].lower()

        # 7. Admin attempting to access private documents -> DENIED
        doc_admin = await query_document_status(db, admin_user)
        assert doc_admin["authorized"] is False

        # Manager 1 attempting to access Bob (assigned to Manager 2) -> DENIED
        mgr_cross = await query_employee_details(db, mgr1_user, employee_id=emp2["id"])
        assert mgr_cross["authorized"] is False

        # Employee attempting to access organization statistics -> DENIED
        emp_stats = await query_employee_statistics(db, alice_user)
        assert emp_stats["authorized"] is False

        # Verify all 6 authorized query functions return expected data for authorized callers
        assert (await query_onboarding_status(db, hr_user))["total_employees"] == 2
        assert (await query_pending_tasks(db, alice_user))["pending_count"] == 6
        assert (await query_team_onboarding_status(db, mgr1_user))["team_size"] == 1
        assert (await query_employee_statistics(db, admin_user))["users"]["by_role"]["MANAGER"] == 2

        # Verify max_iterations caps an infinite tool loop cleanly
        loop_llm = ScriptedToolCallingLLM("get_onboarding_status", {}, loop_forever=True)
        res_capped = await run_onboarding_assistant(
            db=db,
            current_user=alice_user,
            history=[],
            user_message="Loop test",
            llm_override=loop_llm,
            max_iterations=3,
        )
        assert loop_llm.calls == 3
        assert "tools_used" in res_capped

    anyio.run(verify_langgraph_and_tool_rbac)

    # Clear conversation endpoint works & deletes persisted conversation
    del_res = client.delete(f"/api/v1/agent/conversations/{convo_id}", headers=alice_h)
    assert del_res.status_code == 200
    assert client.get(f"/api/v1/agent/conversations/{convo_id}", headers=alice_h).status_code == 404
