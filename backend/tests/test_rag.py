"""Phase 4 RAG tests: PyMuPDF extraction, HuggingFace embeddings, ChromaDB storage, grounding, sources, and unpublished policy access control."""

from __future__ import annotations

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

from app.config import get_settings
from app.db import get_db
from app.main import app
from app.services.agent import run_onboarding_assistant
from app.services.rag import _get_chroma_collection, _get_embedder, get_indexed_chunk_count


class MultiToolScriptedLLM:
    """Deterministic LLM double that executes get_company_policies via LangGraph ToolNode."""

    def __init__(self, tool_name: str, tool_args: dict[str, Any]):
        self.tool_name = tool_name
        self.tool_args = tool_args
        self.calls = 0

    async def ainvoke(self, messages: list[Any]) -> AIMessage:
        self.calls += 1
        last = messages[-1]
        if not isinstance(last, ToolMessage):
            return AIMessage(
                content="",
                tool_calls=[{"id": f"call_{self.calls}", "name": self.tool_name, "args": self.tool_args}],
            )
        return AIMessage(content=f"Grounded answer from {self.tool_name}: {last.content}")


@pytest.fixture(scope="module")
def client():
    os.environ["MONGODB_URI"] = ""
    os.environ["DATABASE_NAME"] = "intelligent_onboarding_rag_test"
    os.environ["JWT_SECRET"] = "test-secret-key-for-rag-pytest-123456"
    os.environ["ADMIN_EMAIL"] = "admin@ragtest.com"
    os.environ["ADMIN_PASSWORD"] = "AdminRag!2026"
    os.environ["ADMIN_NAME"] = "RAG Admin"
    os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_rag_uploads")
    os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_rag_chroma")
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


def _make_pdf(text: str) -> bytes:
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_textbox(pymupdf.Rect(50, 50, 545, 750), text, fontsize=11)
    raw = pdf.tobytes()
    pdf.close()
    return raw


def test_phase4_rag_pipeline_and_security(client: TestClient):
    adm_h = hdrs(login_as(client, "admin@ragtest.com", "AdminRag!2026")["access_token"])
    assert (
        client.post(
            "/api/v1/admin/users",
            headers=adm_h,
            json={"email": "hr@ragtest.com", "full_name": "HR RAG", "password": "HrPass!2026", "role": "HR"},
        ).status_code
        == 201
    )
    mgr = client.post(
        "/api/v1/admin/users",
        headers=adm_h,
        json={"email": "mgr@ragtest.com", "full_name": "Mgr RAG", "password": "MgrPass!2026", "role": "MANAGER"},
    ).json()["user"]

    hr_h = hdrs(login_as(client, "hr@ragtest.com", "HrPass!2026")["access_token"])
    client.post(
        "/api/v1/employees",
        headers=hr_h,
        json={
            "full_name": "Nadia Hire",
            "email": "nadia@ragtest.com",
            "department": "Engineering",
            "designation": "Engineer",
            "joining_date": "2026-12-20",
            "manager_id": mgr["id"],
            "initial_password": "EmpPass!2026",
        },
    )
    emp_login = login_as(client, "nadia@ragtest.com", "EmpPass!2026")
    emp_h = hdrs(emp_login["access_token"])
    mgr_h = hdrs(login_as(client, "mgr@ragtest.com", "MgrPass!2026")["access_token"])

    # 1. HR uploads a sample published company policy PDF
    pub_pdf = _make_pdf(
        "Onboarding Leave & Relocation Policy: New full-time employees receive 22 days of Paid Time Off (PTO) "
        "annually and a $1,500 home-office stipend. Before joining, employees must upload government ID and address proof."
    )
    up_pub = client.post(
        "/api/v1/hr/policies/upload-pdf",
        headers=hr_h,
        data={"title": "Employee PTO & Joining Guide", "category": "Benefits", "is_published": "true"},
        files={"file": ("joining_guide.pdf", pub_pdf, "application/pdf")},
    )
    assert up_pub.status_code == 201, up_pub.text
    pub_body = up_pub.json()
    pub_policy_id = pub_body["policy"]["id"]

    # 2. Confirm PyMuPDF text extraction
    assert "22 days of Paid Time Off" in pub_body["policy"]["content"]
    assert pub_body["chunks_indexed"] >= 1

    # 3. Confirm HuggingFace embedding generation
    embedder = _get_embedder()
    assert embedder is not None
    vec = embedder.encode(["Paid Time Off policy"], normalize_embeddings=True)
    assert len(vec[0]) > 100

    # 4. Confirm ChromaDB storage
    assert get_indexed_chunk_count() >= 1
    col_data = _get_chroma_collection().get(where={"policy_id": pub_policy_id}, include=["embeddings", "documents"])
    assert len(col_data["ids"]) >= 1
    assert col_data["embeddings"] is not None and len(col_data["embeddings"][0]) > 100

    # 5, 6, 7. Employee & Manager ask about policy -> relevant content retrieved + source citation present
    emp_ask = client.post(
        "/api/v1/agent/chat",
        headers=emp_h,
        json={"message": "What is the Paid Time Off PTO and stipend policy?"},
    )
    assert emp_ask.status_code == 200, emp_ask.text
    emp_data = emp_ask.json()
    assert "get_company_policies" in emp_data["tools_used"]
    assert "22 days of Paid Time Off" in emp_data["reply"]
    assert len(emp_data["sources"]) >= 1
    assert emp_data["sources"][0]["title"] == "Employee PTO & Joining Guide"
    assert "Employee PTO & Joining Guide" in emp_data["reply"]

    mgr_ask = client.post(
        "/api/v1/agent/chat",
        headers=mgr_h,
        json={"message": "What documents are required before joining?"},
    )
    assert mgr_ask.status_code == 200
    assert "get_company_policies" in mgr_ask.json()["tools_used"]
    assert len(mgr_ask.json()["sources"]) >= 1

    # 8, 9. Ask an unrelated question -> system must NOT invent an answer or return unrelated policies
    unrelated = client.post(
        "/api/v1/agent/chat",
        headers=emp_h,
        json={"message": "How do I bake a chocolate lava cake?"},
    )
    assert unrelated.status_code == 200
    unrel_reply = unrelated.json()["reply"]
    assert "No relevant information was found" in unrel_reply
    assert unrelated.json()["sources"] == []

    # 10. Verify unauthorized users cannot access unpublished policies
    draft_pdf = _make_pdf("CONFIDENTIAL EXECUTIVE BONUS SECRET_DRAFT_TOKEN_999: Only for board eyes.")
    up_draft = client.post(
        "/api/v1/hr/policies/upload-pdf",
        headers=hr_h,
        data={"title": "Confidential Bonus Draft", "category": "Executive", "is_published": "false"},
        files={"file": ("secret_draft.pdf", draft_pdf, "application/pdf")},
    )
    assert up_draft.status_code == 201
    draft_id = up_draft.json()["policy"]["id"]
    assert up_draft.json()["chunks_indexed"] == 0

    # Employee & Manager policy endpoints must exclude unpublished drafts and block HR policy management
    emp_pols = client.get("/api/v1/employee/policies", headers=emp_h).json()["policies"]
    mgr_pols = client.get("/api/v1/manager/policies", headers=mgr_h).json()["policies"]
    assert all(p["id"] != draft_id for p in emp_pols)
    assert all(p["id"] != draft_id for p in mgr_pols)
    assert client.get("/api/v1/hr/policies", headers=emp_h).status_code == 403
    assert client.get("/api/v1/hr/policies", headers=mgr_h).status_code == 403
    assert client.delete(f"/api/v1/hr/policies/{pub_policy_id}", headers=emp_h).status_code == 403

    # Asking the agent about the unpublished draft returns NO secret content
    draft_query = client.post(
        "/api/v1/agent/chat",
        headers=emp_h,
        json={"message": "Tell me about SECRET_DRAFT_TOKEN_999 executive bonus policy"},
    )
    assert draft_query.status_code == 200
    assert "SECRET_DRAFT_TOKEN_999" not in draft_query.json()["reply"]

    # Verify LangGraph StateGraph executes get_company_policies tool directly
    import anyio

    async def verify_langgraph_rag():
        res = await run_onboarding_assistant(
            db=get_db(),
            current_user=emp_login["user"],
            history=[],
            user_message="What is the PTO policy?",
            llm_override=MultiToolScriptedLLM("get_company_policies", {"query": "PTO policy"}),
        )
        assert res["tools_used"] == ["get_company_policies"]
        assert len(res["sources"]) >= 1
        assert "22 days of Paid Time Off" in res["reply"]

    anyio.run(verify_langgraph_rag)

    # HR deletes published policy -> deleted from MongoDB and ChromaDB
    del_res = client.delete(f"/api/v1/hr/policies/{pub_policy_id}", headers=hr_h)
    assert del_res.status_code == 200
    assert _get_chroma_collection().get(where={"policy_id": pub_policy_id})["ids"] == []
