"""LangGraph + Groq + LangChain tools Intelligent Onboarding Assistant."""

from __future__ import annotations

import json
import logging
import operator
import re
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_groq import ChatGroq
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from app.config import get_settings
from app.services.agent_tools import (
    TOOL_ACTIVITY_MESSAGES,
    build_authorized_tools,
    query_company_policies,
    query_document_status,
    query_employee_details,
    query_employee_statistics,
    query_manager_assigned_tasks,
    query_onboarding_status,
    query_pending_tasks,
    query_policy_acknowledgements,
    query_team_onboarding_status,
)

logger = logging.getLogger(__name__)

MAX_AGENT_ITERATIONS = 6


class OnboardingAgentState(TypedDict):
    messages: Annotated[list[BaseMessage], operator.add]
    iterations: int


def build_langgraph_agent(llm_with_tools: Any, tools: list[Any], *, max_iterations: int = MAX_AGENT_ITERATIONS):
    """Compile a bounded LangGraph StateGraph loop: START -> agent -> (tools -> agent) -> END."""

    async def agent_node(state: OnboardingAgentState) -> dict[str, Any]:
        response = await llm_with_tools.ainvoke(state["messages"])
        return {
            "messages": [response],
            "iterations": state.get("iterations", 0) + 1,
        }

    def route_after_agent(state: OnboardingAgentState) -> str:
        if state.get("iterations", 0) >= max_iterations:
            return END
        decision = tools_condition(state)
        return "tools" if decision == "tools" else END

    graph_builder = StateGraph(OnboardingAgentState)
    graph_builder.add_node("agent", agent_node)
    graph_builder.add_node("tools", ToolNode(tools))
    graph_builder.add_edge(START, "agent")
    graph_builder.add_conditional_edges("agent", route_after_agent, {"tools": "tools", END: END})
    graph_builder.add_edge("tools", "agent")
    return graph_builder.compile()


def _role_system_prompt(current_user: dict[str, Any]) -> str:
    role = current_user.get("role", "EMPLOYEE")
    name = current_user.get("full_name", "User")
    role_scope_notes = {
        "ADMIN": (
            " As ADMIN, you have organization-wide visibility into employee directories, onboarding progress, "
            "system user statistics, and HR workload distribution via get_employee_details, get_onboarding_status, "
            "and get_employee_statistics, while private employee documents remain restricted."
        ),
        "HR": (
            " For HR representatives, all employee details, document statuses, pending tasks, and onboarding analytics "
            "are strictly limited to employees assigned to you (never attempt to infer or expose unassigned, organization-wide, "
            "or other HR reps' employees)."
        ),
        "MANAGER": (
            " As MANAGER, your visibility is strictly restricted to employees directly assigned to you via manager_id."
        ),
        "EMPLOYEE": (
            " As EMPLOYEE, you may only access your own onboarding profile, tasks, documents, policy acknowledgements, "
            "and published company policies."
        ),
    }
    hr_scope_note = role_scope_notes.get(role, "")
    return (
        f"You are the Intelligent Onboarding Assistant for an enterprise HRMS platform. "
        f"The authenticated user is {name} with role {role}.{hr_scope_note} "
        "Always use the provided authorized tools to retrieve real data before answering. "
        "Use get_company_policies for company policy content questions, get_policy_acknowledgements "
        "to check whether company policies have been read and acknowledged, get_document_status to check "
        "pending/approved/rejected documents and exact rejection reasons, get_pending_tasks to check remaining tasks, "
        "get_manager_assigned_tasks for managers tracking custom assigned tasks, completion by employee name, overdue tasks, "
        "and follow-ups, and get_onboarding_status / get_employee_details to check bank details submission status (masked only) "
        "and overall onboarding progress. "
        "Never reveal unmasked bank account numbers, passwords, tokens, or secrets, and never invent policies or data. "
        "When answering from get_company_policies, always cite the exact source policy title(s). "
        "If get_company_policies indicates no relevant information was found, clearly state that the requested "
        "information is not available in the published company policies. "
        "Strictly respect role boundaries: if a tool returns an authorization denial, "
        "clearly inform the user that access is denied and never guess restricted information. "
        "Be concise, helpful, and structured."
    )


async def _fallback_without_groq(
    db: Any,
    current_user: dict[str, Any],
    user_message: str,
) -> dict[str, Any]:
    """Transparent fallback when GROQ_API_KEY is unset; calls authorized backend queries directly."""
    role = current_user.get("role", "EMPLOYEE")
    q = user_message.lower()
    tools_used: list[str] = []
    sources: list[dict[str, Any]] = []
    sections: list[str] = [
        "GROQ_API_KEY is not configured in the backend environment, so live Groq LLM synthesis is unavailable. "
        "Here are the verified results from authorized backend services:"
    ]

    is_ack_intent = any(w in q for w in ("acknowledg", "signed polic", "all policies", "all company policies"))
    is_bank_intent = any(w in q for w in ("bank", "payroll", "ifsc", "cheque", "passbook", "account detail"))
    is_policy_intent = (not is_ack_intent) and any(
        w in q
        for w in (
            "policy",
            "policies",
            "pto",
            "leave",
            "reimbursement",
            "handbook",
            "mfa",
            "remote",
            "equipment",
            "required",
            "before joining",
            "benefit",
            "holiday",
            "vacation",
            "sick",
        )
    )
    is_doc_intent = any(
        w in q
        for w in (
            "document",
            "id",
            "proof",
            "upload",
            "certificate",
            "passport",
            "approved",
            "rejected",
            "why was",
            "pending doc",
        )
    )
    is_task_intent = any(
        w in q
        for w in (
            "task",
            "remain",
            "remaining",
            "pending",
            "checklist",
            "complete",
            "overdue",
            "incomplete",
            "before joining",
        )
    )
    is_status_intent = is_bank_intent or any(
        w in q for w in ("status", "progress", "onboarding", "profile", "manager", "team", "stat", "how many")
    )

    if is_policy_intent or not (is_doc_intent or is_task_intent or is_status_intent or is_ack_intent):
        pol_res = await query_company_policies(db, current_user, query=user_message)
        tools_used.append("get_company_policies")
        if pol_res.get("found"):
            sources = pol_res.get("sources", [])
            excerpts = [f"[{p['title']}] {p['excerpt']}" for p in pol_res.get("policies", [])]
            src_names = ", ".join(f"{s['title']} ({s['category']})" for s in sources)
            sections.append("Policy Answer:\n" + "\n".join(excerpts) + f"\n\nSources: {src_names}")
        elif not (is_doc_intent or is_task_intent or is_status_intent or is_ack_intent):
            sections.append(
                "No relevant information was found in the published company policies. "
                "I cannot answer questions outside the available policy documents and onboarding records."
            )

    if role == "EMPLOYEE":
        if is_ack_intent:
            ack_res = await query_policy_acknowledgements(db, current_user)
            tools_used.append("get_policy_acknowledgements")
            pending_titles = [p["title"] for p in ack_res.get("pending_policies", [])]
            sections.append(
                f"Policy Acknowledgements: {ack_res.get('acknowledged_count', 0)}/{ack_res.get('total_published', 0)} acknowledged "
                f"(all acknowledged: {'Yes' if ack_res.get('all_acknowledged') else 'No'}). "
                f"Pending: {', '.join(pending_titles) or 'None'}."
            )
        if is_doc_intent:
            doc_res = await query_document_status(db, current_user)
            tools_used.append("get_document_status")
            s = doc_res.get("summary", {})
            missing = doc_res.get("missing_required_documents", [])
            pending_docs = [f"{d['title']} ({d['doc_type']})" for d in doc_res.get("pending_documents", [])]
            rejected_docs = [
                f"{d['title']}: {d['rejection_reason'] or 'No reason specified'}"
                for d in doc_res.get("rejected_documents", [])
            ]
            msg = (
                f"Your Documents: {s.get('approved', 0)} approved, {s.get('pending', 0)} pending, "
                f"{s.get('rejected', 0)} rejected. Missing required: {', '.join(missing) or 'None'}."
            )
            if pending_docs:
                msg += f" Pending documents: {', '.join(pending_docs)}."
            if rejected_docs:
                msg += f" Rejected documents & reasons: {'; '.join(rejected_docs)}."
            sections.append(msg)
        if is_task_intent:
            task_res = await query_pending_tasks(db, current_user)
            tools_used.append("get_pending_tasks")
            titles = [f"{t['title']} ({t['status']})" for t in task_res.get("tasks", [])]
            sections.append(
                f"Remaining onboarding tasks ({task_res.get('pending_count', 0)}): {', '.join(titles) or 'None'}."
            )
        if is_status_intent:
            status_res = await query_onboarding_status(db, current_user)
            tools_used.append("get_onboarding_status")
            if "error" in status_res:
                sections.append(status_res["error"])
            else:
                bank_sum = status_res.get("bank_details_summary", {})
                bank_line = (
                    f" Bank details submitted: Yes ({bank_sum.get('bank_name')} · {bank_sum.get('account_number_masked')}, task status: {bank_sum.get('task_status')})."
                    if status_res.get("bank_details_submitted")
                    else " Bank details submitted: No."
                )
                sections.append(
                    f"Onboarding progress: {status_res.get('onboarding_progress', 0)}% "
                    f"({status_res.get('onboarding_status', 'not_started')}), "
                    f"tasks {status_res.get('tasks', {}).get('completed', 0)}/{status_res.get('tasks', {}).get('total', 0)} completed."
                    + bank_line
                )
    elif role == "MANAGER":
        is_mgr_task_q = any(
            w in q
            for w in (
                "assigned",
                "overdue",
                "follow-up",
                "follow up",
                "environment",
                "completed",
                "pending",
                "task",
            )
        )
        if is_mgr_task_q or not is_status_intent:
            mgr_tasks = await query_manager_assigned_tasks(
                db,
                current_user,
                overdue_only=("overdue" in q and "assigned" not in q),
                include_completed=True,
                manager_assigned_only=("assigned to" in q or "i assigned" in q),
            )
            tools_used.append("get_manager_assigned_tasks")
            follow_ups = [
                f"{f['employee_name']} ({f['pending_tasks']} pending, {f['overdue_tasks']} overdue)"
                for f in mgr_tasks.get("employees_needing_follow_up", [])
            ]
            task_lines = [
                f"{t['employee_name']}: {t['title']} [{t['status']}, due {t['due_date']}{' OVERDUE' if t['is_overdue'] else ''}]"
                for t in mgr_tasks.get("tasks", [])[:15]
            ]
            sections.append(
                f"Manager Team Tasks — {mgr_tasks.get('total_tasks', 0)} total "
                f"({mgr_tasks.get('manager_assigned_count', 0)} manager-assigned, "
                f"{mgr_tasks.get('pending_count', 0)} pending, {mgr_tasks.get('overdue_count', 0)} overdue). "
                f"Follow-up needed: {', '.join(follow_ups) or 'None'}.\n"
                + ("\n".join(task_lines) if task_lines else "No tasks found.")
            )
        if is_status_intent or is_doc_intent:
            team_res = await query_team_onboarding_status(db, current_user)
            tools_used.append("get_team_onboarding_status")
            sections.append(
                f"Team size: {team_res.get('team_size', 0)}, average progress: {team_res.get('average_progress', 0)}%."
            )
    elif role == "HR":
        is_org_wide_req = any(
            w in q
            for w in (
                "organization-wide",
                "organization wide",
                "entire organization",
                "company-wide",
                "other hr",
                "another hr",
                "all hr",
                "unassigned employee",
            )
        )
        if is_org_wide_req:
            sections.append(
                "Access restricted: HR analytics, employee searches, and document checks cover only employees assigned to your HR account."
            )
        is_list_or_search_emp = any(
            w in q for w in ("list", "show", "all employee", "my employee", "assigned employee", "detail", "find", "search")
        )
        if is_list_or_search_emp:
            emp_res = await query_employee_details(db, current_user)
            tools_used.append("get_employee_details")
            emp_names = [f"{e['full_name']} ({e['department']}, {e['onboarding_progress']}%)" for e in emp_res.get("employees", [])]
            sections.append(
                f"Assigned Employees ({emp_res.get('count', 0)}): {', '.join(emp_names) or 'None'}."
            )
        if is_doc_intent:
            doc_res = await query_document_status(db, current_user, status_filter="pending")
            tools_used.append("get_document_status")
            s = doc_res.get("summary", {})
            pending_names = doc_res.get("employees_with_pending_documents", [])
            sections.append(
                f"Assigned Documents: {s.get('pending', 0)} pending, {s.get('approved', 0)} approved, {s.get('rejected', 0)} rejected. "
                f"Assigned employees with pending documents: {', '.join(pending_names) or 'None'}."
            )
        if is_task_intent:
            task_res = await query_pending_tasks(db, current_user, overdue_only=("overdue" in q))
            tools_used.append("get_pending_tasks")
            sections.append(
                f"Incomplete tasks: {task_res.get('pending_count', 0)} (overdue: {task_res.get('overdue_count', 0)})."
            )
        if is_status_intent or (not is_doc_intent and not is_task_intent and not is_list_or_search_emp and not is_policy_intent):
            stat_res = await query_employee_statistics(db, current_user)
            tools_used.append("get_employee_statistics")
            sections.append(
                f"Total employees: {stat_res.get('total_employees', 0)} (assigned to you), average progress: {stat_res.get('average_progress', 0)}%."
            )
    elif role == "ADMIN":
        if is_doc_intent:
            doc_res = await query_document_status(db, current_user)
            tools_used.append("get_document_status")
            sections.append(doc_res.get("error", "Access denied."))
        else:
            is_emp_query = any(w in q for w in ("employee", "search", "find", "list", "onboarding progress"))
            if is_emp_query:
                emp_res = await query_employee_details(db, current_user)
                tools_used.append("get_employee_details")
                names = [f"{e['full_name']} (HR: {e.get('hr_name', 'Unassigned')}, {e['onboarding_progress']}%)" for e in emp_res.get("employees", [])]
                sections.append(
                    f"Organization Employees ({emp_res.get('count', 0)}): {', '.join(names) or 'None'}."
                )
            if is_status_intent or "workload" in q or "hr" in q or not is_policy_intent:
                stat_res = await query_employee_statistics(db, current_user)
                tools_used.append("get_employee_statistics")
                u = stat_res.get("users", {})
                by_role = u.get("by_role", {})
                wl = stat_res.get("hr_workload", {})
                onb = stat_res.get("onboarding_summary", {})
                hr_summary = [
                    f"{r['full_name']}: {r['assigned_employees']} assigned, {r['pending_documents']} pending docs"
                    for r in wl.get("hr_representatives", [])
                ]
                sections.append(
                    f"System users: {u.get('total', 0)} total ({u.get('active', 0)} active, {u.get('inactive', 0)} inactive) — "
                    f"HR: {by_role.get('HR', 0)}, Managers: {by_role.get('MANAGER', 0)}, Employees: {by_role.get('EMPLOYEE', 0)}. "
                    f"Organization onboarding progress: {onb.get('average_progress', 0)}% across {onb.get('total_employees', 0)} employees. "
                    f"HR Workload (unassigned: {wl.get('unassigned_employees', 0)}): {'; '.join(hr_summary) or 'None'}."
                )

    dedup_tools = list(dict.fromkeys(tools_used))
    activities = [TOOL_ACTIVITY_MESSAGES.get(t, f"Running {t}...") for t in dedup_tools]
    return {
        "reply": "\n\n".join(sections),
        "tools_used": dedup_tools,
        "activities": activities,
        "sources": sources,
        "groq_configured": False,
    }


async def sanitize_messages_for_user(
    db: Any,
    current_user: dict[str, Any],
    messages: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Redact historical conversation turns referencing employees no longer assigned to the caller (non-destructive)."""
    role = current_user.get("role")
    if role not in {"HR", "MANAGER"} or not messages:
        return [dict(m) for m in messages]

    owner_field = "hr_id" if role == "HR" else "manager_id"
    all_emps = await db["employees"].find({}).to_list(length=2000)
    unauthorized_patterns: list[re.Pattern[str]] = []
    for emp in all_emps:
        if emp.get(owner_field) == current_user.get("id"):
            continue
        tokens: list[str] = [str(emp["_id"])]
        email = (emp.get("email") or "").strip()
        if email:
            tokens.append(email)
        full_name = (emp.get("full_name") or "").strip()
        if len(full_name) >= 2:
            tokens.append(full_name)
        for tok in tokens:
            unauthorized_patterns.append(re.compile(rf"(?<!\w){re.escape(tok)}(?!\w)", re.IGNORECASE))

    if not unauthorized_patterns:
        return [dict(m) for m in messages]

    sanitized: list[dict[str, Any]] = []
    for msg in messages:
        copy = dict(msg)
        content = copy.get("content", "")
        if content and any(p.search(content) for p in unauthorized_patterns):
            copy["content"] = "[Redacted: references an employee outside your current assignment scope.]"
            copy["redacted"] = True
        sanitized.append(copy)
    return sanitized


async def run_onboarding_assistant(
    *,
    db: Any,
    current_user: dict[str, Any],
    history: list[dict[str, Any]],
    user_message: str,
    employee_doc: dict[str, Any] | None = None,
    llm_override: Any = None,
    max_iterations: int = MAX_AGENT_ITERATIONS,
) -> dict[str, Any]:
    """Run the unified LangGraph onboarding assistant with strict RBAC tools."""
    settings = get_settings()
    tools = build_authorized_tools(db, current_user)

    if llm_override is None and not settings.GROQ_API_KEY.strip():
        return await _fallback_without_groq(db, current_user, user_message)

    try:
        if llm_override is not None:
            llm_with_tools = llm_override
        else:
            llm_with_tools = ChatGroq(
                api_key=settings.GROQ_API_KEY.strip(),
                model=settings.GROQ_MODEL,
                temperature=0.1,
            ).bind_tools(tools)

        graph = build_langgraph_agent(llm_with_tools, tools, max_iterations=max_iterations)

        safe_history = await sanitize_messages_for_user(db, current_user, history[-12:])
        lc_messages: list[BaseMessage] = [SystemMessage(content=_role_system_prompt(current_user))]
        for msg in safe_history:
            msg_role = msg.get("role")
            content = msg.get("content", "")
            if msg_role == "user" and content:
                lc_messages.append(HumanMessage(content=content))
            elif msg_role == "assistant" and content:
                lc_messages.append(AIMessage(content=content))
        lc_messages.append(HumanMessage(content=user_message))

        result = await graph.ainvoke(
            {"messages": lc_messages, "iterations": 0},
            config={"recursion_limit": max_iterations * 2 + 4},
        )
        final_messages = result.get("messages", [])

        tools_used: list[str] = []
        sources: list[dict[str, Any]] = []
        for msg in final_messages:
            if isinstance(msg, ToolMessage) and msg.name:
                if msg.name not in tools_used:
                    tools_used.append(msg.name)
                if msg.name == "get_company_policies" and isinstance(msg.content, str):
                    try:
                        parsed = json.loads(msg.content)
                        for src in parsed.get("sources", []):
                            if src not in sources:
                                sources.append(src)
                    except Exception:
                        pass

        reply_text = ""
        for msg in reversed(final_messages):
            if isinstance(msg, AIMessage) and msg.content:
                reply_text = msg.content if isinstance(msg.content, str) else str(msg.content)
                break

        if not reply_text:
            reply_text = "I retrieved the information, but could not format a final summary. Please try rephrasing your question."

        activities = [TOOL_ACTIVITY_MESSAGES.get(t, f"Running {t}...") for t in tools_used]
        return {
            "reply": reply_text,
            "tools_used": tools_used,
            "activities": activities,
            "sources": sources,
            "groq_configured": True,
        }
    except Exception as exc:
        logger.exception("Onboarding assistant execution failed: %s", exc)
        return {
            "reply": "The AI assistant encountered an error communicating with the language model service. Please try again.",
            "tools_used": [],
            "activities": [],
            "sources": [],
            "groq_configured": bool(settings.GROQ_API_KEY.strip()),
            "error": True,
        }
