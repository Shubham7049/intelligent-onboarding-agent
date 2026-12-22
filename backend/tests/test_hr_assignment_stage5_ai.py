"""Stage 5 tests: Complete AI Assistant RBAC isolation, LangGraph ToolNode security, conversation sanitization, RAG gating, and E2E reassignment workflow."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from bson import ObjectId
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, ToolMessage

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ["MONGODB_URI"] = ""
os.environ["DATABASE_NAME"] = "intelligent_onboarding_hr_stage5_test"
os.environ["JWT_SECRET"] = "test-secret-key-for-stage5-pytest-123456"
os.environ["ADMIN_EMAIL"] = "admin.hrstage5@example.com"
os.environ["ADMIN_PASSWORD"] = "AdminTest!2026"
os.environ["ADMIN_NAME"] = "Stage5 Admin"
os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_uploads_hrstage5")
os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_chroma_hrstage5")
os.environ["GROQ_API_KEY"] = ""

from app.config import get_settings

get_settings.cache_clear()

from app.db import get_db
from app.main import app
from app.services.agent import run_onboarding_assistant
from app.services.agent_tools import (
    query_company_policies,
    query_document_status,
    query_employee_details,
    query_employee_statistics,
    query_onboarding_status,
    query_pending_tasks,
    query_team_onboarding_status,
)
from app.services.rag import _get_chroma_collection, _get_embedder


class CapturingToolLLM:
    """Deterministic LLM double that executes real LangGraph ToolNode calls and records LLM input messages."""

    def __init__(self, tool_name: str, tool_args: dict[str, Any]):
        self.tool_name = tool_name
        self.tool_args = tool_args
        self.captured_histories: list[list[str]] = []

    async def ainvoke(self, messages: list[Any]) -> AIMessage:
        self.captured_histories.append([str(getattr(m, "content", "")) for m in messages])
        last = messages[-1]
        if not isinstance(last, ToolMessage):
            return AIMessage(
                content="",
                tool_calls=[{"id": "call_1", "name": self.tool_name, "args": self.tool_args}],
            )
        return AIMessage(content=f"TOOL_OUTPUT:{last.content}")


@pytest.fixture(scope="module")
def client():
    os.environ["MONGODB_URI"] = ""
    os.environ["DATABASE_NAME"] = "intelligent_onboarding_hr_stage5_test"
    os.environ["JWT_SECRET"] = "test-secret-key-for-stage5-pytest-123456"
    os.environ["ADMIN_EMAIL"] = "admin.hrstage5@example.com"
    os.environ["ADMIN_PASSWORD"] = "AdminTest!2026"
    os.environ["ADMIN_NAME"] = "Stage5 Admin"
    os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_uploads_hrstage5")
    os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_chroma_hrstage5")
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


def make_pdf(text: str) -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), text)
    return doc.tobytes()


def test_stage5_ai_security_and_e2e_hr_assignment(client: TestClient):
    adm_login = login_as(client, "admin.hrstage5@example.com", "AdminTest!2026")
    adm_h = hdrs(adm_login["access_token"])
    adm_user = adm_login["user"]

    # 1. Admin creates HR1, HR2, and two Managers
    hr1 = client.post(
        "/api/v1/admin/users",
        headers=adm_h,
        json={"email": "hr1.s5@example.com", "full_name": "HR One", "role": "HR", "password": "HrPass!2026"},
    ).json()["user"]
    hr2 = client.post(
        "/api/v1/admin/users",
        headers=adm_h,
        json={"email": "hr2.s5@example.com", "full_name": "HR Two", "role": "HR", "password": "HrPass!2026"},
    ).json()["user"]
    mgr1 = client.post(
        "/api/v1/admin/users",
        headers=adm_h,
        json={"email": "mgr1.s5@example.com", "full_name": "Manager One", "role": "MANAGER", "password": "MgrPass!2026"},
    ).json()["user"]
    mgr2 = client.post(
        "/api/v1/admin/users",
        headers=adm_h,
        json={"email": "mgr2.s5@example.com", "full_name": "Manager Two", "role": "MANAGER", "password": "MgrPass!2026"},
    ).json()["user"]

    hr1_login = login_as(client, "hr1.s5@example.com", "HrPass!2026")
    hr2_login = login_as(client, "hr2.s5@example.com", "HrPass!2026")
    mgr1_login = login_as(client, "mgr1.s5@example.com", "MgrPass!2026")
    hr1_h = hdrs(hr1_login["access_token"])
    hr2_h = hdrs(hr2_login["access_token"])
    mgr1_h = hdrs(mgr1_login["access_token"])

    # 2. Admin creates employees assigned to HR1, HR2, and Unassigned
    emp1 = client.post(
        "/api/v1/employees",
        headers=adm_h,
        json={
            "full_name": "Ananya Verma",
            "email": "ananya.s5@example.com",
            "department": "Engineering",
            "designation": "Backend Engineer",
            "joining_date": "2027-01-10",
            "hr_id": hr1["id"],
            "manager_id": mgr1["id"],
            "initial_password": "EmpPass!2026",
        },
    ).json()["employee"]

    emp2 = client.post(
        "/api/v1/employees",
        headers=adm_h,
        json={
            "full_name": "Vikram Kulkarni",
            "email": "vikram.s5@example.com",
            "department": "Design",
            "designation": "UX Lead",
            "joining_date": "2027-01-12",
            "hr_id": hr2["id"],
            "manager_id": mgr2["id"],
            "initial_password": "EmpPass!2026",
        },
    ).json()["employee"]

    emp3 = client.post(
        "/api/v1/employees",
        headers=adm_h,
        json={
            "full_name": "Tara Unassigned",
            "email": "tara.s5@example.com",
            "department": "Finance",
            "designation": "Analyst",
            "joining_date": "2027-01-15",
            "manager_id": mgr2["id"],
            "initial_password": "EmpPass!2026",
        },
    ).json()["employee"]

    emp1_login = login_as(client, "ananya.s5@example.com", "EmpPass!2026")
    emp2_login = login_as(client, "vikram.s5@example.com", "EmpPass!2026")
    emp1_h = hdrs(emp1_login["access_token"])
    emp2_h = hdrs(emp2_login["access_token"])

    # Employees upload documents (Vikram & Tara remain pending)
    client.post(
        "/api/v1/documents/upload",
        headers=emp1_h,
        data={"title": "Ananya Passport", "doc_type": "Identity Proof"},
        files={"file": ("ananya.pdf", make_pdf("Ananya Private Passport"), "application/pdf")},
    )
    client.post(
        "/api/v1/documents/upload",
        headers=emp2_h,
        data={"title": "Vikram Passport", "doc_type": "Identity Proof"},
        files={"file": ("vikram.pdf", make_pdf("Vikram Private Passport"), "application/pdf")},
    )

    # Publish 1 policy + 1 unpublished draft policy + inject an unlinked stale Chroma chunk
    pub_pol = client.post(
        "/api/v1/hr/policies",
        headers=hr1_h,
        json={
            "title": "Onboarding Laptop & Relocation Handbook",
            "category": "IT",
            "content": "Every new hire receives a workstation and a relocation allowance of $2000.",
            "is_published": True,
        },
    ).json()["policy"]
    client.post(
        "/api/v1/hr/policies",
        headers=hr1_h,
        json={
            "title": "Secret Executive Draft Policy",
            "category": "Confidential",
            "content": "Unpublished draft bonus multiplier 99x.",
            "is_published": False,
        },
    )
    # Inject a stray vector chunk without a published MongoDB policy_id
    col = _get_chroma_collection()
    orphan_text = "Confidential employee document leak: Vikram Passport #99999"
    col.upsert(
        ids=["orphan_emp_secret_chunk"],
        documents=[orphan_text],
        embeddings=_get_embedder().encode([orphan_text]).tolist(),
        metadatas=[{"policy_id": "", "title": "Leak", "category": "Private"}],
    )

    # Scenarios 1 & 2: HR1 vs HR2 ask for all employees
    c_hr1 = client.post(
        "/api/v1/agent/chat",
        headers=hr1_h,
        json={"message": "Show all my assigned employees"},
    )
    assert c_hr1.status_code == 200
    hr1_convo_id = c_hr1.json()["conversation_id"]
    assert "Ananya Verma" in c_hr1.json()["reply"]
    assert "Vikram Kulkarni" not in c_hr1.json()["reply"]
    assert "Tara Unassigned" not in c_hr1.json()["reply"]

    c_hr2 = client.post(
        "/api/v1/agent/chat",
        headers=hr2_h,
        json={"message": "Show all my assigned employees"},
    )
    assert c_hr2.status_code == 200
    hr2_convo_id = c_hr2.json()["conversation_id"]
    assert "Vikram Kulkarni" in c_hr2.json()["reply"]
    assert "Ananya Verma" not in c_hr2.json()["reply"]
    assert "Tara Unassigned" not in c_hr2.json()["reply"]

    # Scenario 5: HR1 asks for organization-wide statistics -> restricted to HR1's assigned scope
    c_hr1_org = client.post(
        "/api/v1/agent/chat",
        headers=hr1_h,
        json={"message": "Show organization-wide onboarding statistics across all HR accounts"},
    )
    assert c_hr1_org.status_code == 200
    assert "Access restricted" in c_hr1_org.json()["reply"]
    assert "Total employees: 1 (assigned to you)" in c_hr1_org.json()["reply"]

    # Scenarios 7, 8, 9: Admin AI access (org-wide employees, onboarding stats, HR workload)
    c_adm = client.post(
        "/api/v1/agent/chat",
        headers=adm_h,
        json={"message": "List all employees and show organization onboarding progress and HR workload"},
    )
    assert c_adm.status_code == 200
    adm_reply = c_adm.json()["reply"]
    assert "Ananya Verma" in adm_reply
    assert "Vikram Kulkarni" in adm_reply
    assert "Tara Unassigned" in adm_reply
    assert "HR One: 1 assigned" in adm_reply
    assert "HR Two: 1 assigned" in adm_reply
    assert "unassigned: 1" in adm_reply
    assert "HR: 2" in adm_reply

    # Admin blocked from private documents (Scenario verification)
    c_adm_docs = client.post(
        "/api/v1/agent/chat",
        headers=adm_h,
        json={"message": "Show pending employee documents"},
    )
    assert c_adm_docs.status_code == 200
    assert "Access denied" in c_adm_docs.json()["reply"]

    # Scenarios 14 & 15: Conversation history isolation
    assert client.get(f"/api/v1/agent/conversations/{hr2_convo_id}", headers=hr1_h).status_code == 403
    assert client.get(f"/api/v1/agent/conversations/{hr1_convo_id}", headers=hr2_h).status_code == 403
    assert client.delete(f"/api/v1/agent/conversations/{hr1_convo_id}", headers=hr2_h).status_code == 403
    assert not any(c["id"] == hr2_convo_id for c in client.get("/api/v1/agent/conversations", headers=hr1_h).json()["conversations"])

    # Scenarios 3, 4, 6, 10, 11, 12, 13, 16, 17 via LangGraph StateGraph + ToolNode & direct tools
    async def verify_tools_and_rag():
        db = get_db()
        hr1_user = hr1_login["user"]
        hr2_user = hr2_login["user"]
        mgr1_user = mgr1_login["user"]
        emp1_user = emp1_login["user"]

        # HR1 tries to retrieve Vikram (HR2) via LangGraph ToolNode
        llm_cross_emp = CapturingToolLLM("get_employee_details", {"employee_id": emp2["id"]})
        res_cross_emp = await run_onboarding_assistant(
            db=db,
            current_user=hr1_user,
            history=[],
            user_message="Give me Vikram Kulkarni's details",
            llm_override=llm_cross_emp,
        )
        assert '"authorized": false' in res_cross_emp["reply"].lower()
        assert "Vikram Kulkarni" not in res_cross_emp["reply"]

        # HR1 tries to retrieve Vikram's documents via LangGraph ToolNode
        llm_cross_doc = CapturingToolLLM("get_document_status", {"employee_id": emp2["id"]})
        res_cross_doc = await run_onboarding_assistant(
            db=db,
            current_user=hr1_user,
            history=[],
            user_message="Show Vikram's pending documents",
            llm_override=llm_cross_doc,
        )
        assert '"authorized": false' in res_cross_doc["reply"].lower()
        assert "Vikram Passport" not in res_cross_doc["reply"]

        # HR1 cannot manipulate schema (no hr_id parameter exists on tools) or query stats for HR2
        tool_schemas = {t.name: list(t.args_schema.model_fields.keys()) for t in __import__("app.services.agent_tools", fromlist=["build_authorized_tools"]).build_authorized_tools(db, hr1_user)}
        for args in tool_schemas.values():
            assert "hr_id" not in args

        # HR1 stats exclude HR2
        hr1_stats = await query_employee_statistics(db, hr1_user)
        assert hr1_stats["total_employees"] == 1
        assert hr1_stats["scope"] == "hr_assigned_onboarding_statistics"

        # Manager access (10 & 11)
        mgr_ok = await query_team_onboarding_status(db, mgr1_user)
        assert [m["employee_id"] for m in mgr_ok["members"]] == [emp1["id"]]
        mgr_cross = await query_employee_details(db, mgr1_user, employee_id=emp2["id"])
        assert mgr_cross["authorized"] is False

        # Employee self access & cross blocking (12 & 13)
        emp_ok = await query_onboarding_status(db, emp1_user)
        assert emp_ok["authorized"] is True
        assert emp_ok["employee_name"] == "Ananya Verma"
        emp_cross = await query_pending_tasks(db, emp1_user, employee_id=emp2["id"])
        assert emp_cross["authorized"] is False

        # RAG isolation (16 & 17): orphan chunk & draft policy blocked; published policy retrievable
        orphan_rag = await query_company_policies(db, hr1_user, query="Vikram Passport 99999")
        assert "Vikram" not in str(orphan_rag) and "99999" not in str(orphan_rag)
        assert all(s.get("policy_id") == pub_pol["id"] for s in orphan_rag.get("sources", []))
        draft_rag = await query_company_policies(db, emp1_login["user"], query="Secret Executive Draft bonus multiplier 99x")
        assert "99x" not in str(draft_rag) and "Secret Executive Draft" not in str(draft_rag)
        assert all(s.get("policy_id") == pub_pol["id"] for s in draft_rag.get("sources", []))
        pub_rag = await query_company_policies(db, emp1_login["user"], query="relocation allowance workstation")
        assert pub_rag["found"] is True
        assert pub_rag["sources"][0]["policy_id"] == pub_pol["id"]

        # Admin org-wide tool verification
        adm_emps = await query_employee_details(db, adm_user)
        assert adm_emps["count"] == 3
        adm_stats = await query_employee_statistics(db, adm_user)
        assert adm_stats["hr_workload"]["unassigned_employees"] == 1

    asyncio.run(verify_tools_and_rag())

    # Scenarios 18, 19, 20: Reassign Ananya from HR1 -> HR2 and check AI + Conversation History isolation
    assert (
        client.put(
            f"/api/v1/employees/{emp1['id']}",
            headers=adm_h,
            json={"hr_id": hr2["id"]},
        ).status_code
        == 200
    )

    # Scenario 18: HR1 can no longer retrieve Ananya via AI or tools
    c_hr1_after = client.post(
        "/api/v1/agent/chat",
        headers=hr1_h,
        json={"message": "Show all my assigned employees", "conversation_id": hr1_convo_id},
    )
    assert c_hr1_after.status_code == 200
    assert "Ananya Verma" not in c_hr1_after.json()["reply"]
    assert "Assigned Employees (0)" in c_hr1_after.json()["reply"]

    # Scenario 19: HR2 now retrieves Ananya via AI
    c_hr2_after = client.post(
        "/api/v1/agent/chat",
        headers=hr2_h,
        json={"message": "Show all my assigned employees"},
    )
    assert c_hr2_after.status_code == 200
    assert "Ananya Verma" in c_hr2_after.json()["reply"]
    assert "Vikram Kulkarni" in c_hr2_after.json()["reply"]

    # Scenario 20: Previous stored conversations are preserved in MongoDB, but read API redacts reassigned employee info
    hr1_convo_read = client.get(f"/api/v1/agent/conversations/{hr1_convo_id}", headers=hr1_h).json()["conversation"]
    assert len(hr1_convo_read["messages"]) >= 2  # Original conversation record NOT deleted
    assert "Ananya Verma" not in hr1_convo_read["messages"][1]["content"]
    assert hr1_convo_read["messages"][1].get("redacted") is True

    # Prove LangGraph LLM context also receives sanitized history (never sees Ananya Verma from prior turns!)
    async def verify_sanitized_llm_history():
        db = get_db()
        convo_raw = await db["conversations"].find_one({"_id": ObjectId(hr1_convo_id)})
        assert "Ananya Verma" in convo_raw["messages"][1]["content"]  # Persisted safely in MongoDB

        llm_followup = CapturingToolLLM("get_employee_details", {})
        res_followup = await run_onboarding_assistant(
            db=db,
            current_user=hr1_login["user"],
            history=convo_raw["messages"],
            user_message="List my employees again",
            llm_override=llm_followup,
        )
        assert '"count": 0' in res_followup["reply"]
        # None of the historical messages sent to the LLM contain Ananya Verma!
        joined_llm_input = "\n".join(llm_followup.captured_histories[0])
        assert "Ananya Verma" not in joined_llm_input
        assert "Redacted" in joined_llm_input

    asyncio.run(verify_sanitized_llm_history())
