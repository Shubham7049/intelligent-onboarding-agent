# Intelligent Onboarding Agent

An enterprise HRMS-style employee onboarding, document verification, and AI onboarding assistant platform with strict backend-enforced RBAC across four roles (**ADMIN**, **HR**, **MANAGER**, **EMPLOYEE**), powered by **FastAPI**, **MongoDB**, **LangGraph**, **Groq**, **ChromaDB**, and **React**.

## Architecture

```text
React (Vite + Tailwind CSS)
        │  JWT Bearer Auth (Axios)
        ▼
FastAPI REST API (/api/v1)
  ├── Auth & RBAC (PyJWT + bcrypt + require_roles)
  ├── Employee, Checklist & Protected Document Services
  ├── Persistent Notifications & Audit Logging
  └── Unified LangGraph StateGraph Agent (/api/v1/agent)
        ├── Groq LLM (ChatGroq) + Authorized LangChain Tools
        └── Policy RAG (PyMuPDF + sentence-transformers + ChromaDB)
        │
        ▼
MongoDB (PyMongo Async, with local mongomock fallback) + Protected Local Storage
```

## Technology Stack

- **Backend**: Python 3.13, FastAPI, Uvicorn, Pydantic v2, PyJWT, bcrypt, PyMongo Async (`mongomock` local fallback)
- **AI & RAG**: LangGraph (`StateGraph` + `ToolNode`), LangChain (`langchain-groq`), HuggingFace `sentence-transformers` (`all-MiniLM-L6-v2`), ChromaDB (`PersistentClient`), PyMuPDF (`pymupdf`)
- **Frontend**: React 18, Vite 5, Tailwind CSS 3, React Router v6, Axios, Lucide Icons
- **Testing**: Pytest + FastAPI `TestClient` + `httpx`, Node built-in test runner (`node --test`)

## Folder Structure

```text
intelligent-onboarding-agent/
├── backend/
│   ├── .env.example
│   ├── requirements.txt
│   ├── seed.py                         # Demo users, employees, checklists & policies seeder
│   ├── app/
│   │   ├── main.py                     # FastAPI entrypoint, CORS, lifespan, /health
│   │   ├── config.py                   # Pydantic settings & safe secret handling
│   │   ├── db.py                       # PyMongo Async + mongomock fallback + indexes
│   │   ├── deps.py                     # JWT verification & require_roles RBAC
│   │   ├── models.py                   # Request/response schemas & serializers
│   │   ├── security.py                 # bcrypt hashing & JWT creation/decoding
│   │   ├── routers/
│   │   │   ├── auth.py                 # /auth/login, /auth/setup-password, /auth/me, /auth/logout
│   │   │   ├── admin.py                # /admin/users, /admin/stats
│   │   │   ├── employees.py            # /employees CRUD, search, personal info
│   │   │   ├── onboarding.py           # /onboarding/my-tasks, /{id}/tasks, /tasks/{id}
│   │   │   ├── documents.py            # /documents/upload, /my-documents, /download, /verify
│   │   │   ├── hr.py                   # /hr/policies (upload PDF, publish, delete), /hr/analytics
│   │   │   ├── manager.py              # /manager/employees, /progress, /pending-activities
│   │   │   ├── employee.py             # /employee/dashboard, /policies
│   │   │   ├── agent.py                # /agent/chat, /agent/conversations, /agent/status
│   │   │   └── notifications.py        # /notifications, /{id}/read, /read-all
│   │   └── services/
│   │       ├── agent.py                # LangGraph StateGraph workflow + max-iteration guard
│   │       ├── agent_tools.py          # 6 RBAC-enforced tools + get_company_policies
│   │       ├── audit.py                # Audit logs, deduplicated notifications, progress calc
│   │       ├── onboarding.py           # Checklist auto-gen, magic-byte upload validation
│   │       └── rag.py                  # PyMuPDF chunking, embeddings, ChromaDB vector search
│   └── tests/
│       ├── test_api.py                 # Phase 2 employee, checklist, document & RBAC tests
│       ├── test_agent.py               # Phase 3 LangGraph tool-calling & persistence tests
│       ├── test_rag.py                 # Phase 4 PDF extraction, embedding, ChromaDB & security
│       └── test_e2e_mvp.py             # 18-step end-to-end MVP & security audit suite
└── frontend/
    ├── package.json
    ├── tests/smoke.test.mjs
    └── src/
        ├── api/client.js
        ├── context/AuthContext.jsx
        ├── components/                 # Layout, ConfirmDialog, AIAssistantPanel, EmployeeManagementPanel, etc.
        └── pages/                      # LoginPage, SetupPasswordPage, AdminDashboard, HRDashboard, ManagerDashboard, EmployeeDashboard
```

## Main Features

- **Role-Based Dashboards**: Dedicated portals for `ADMIN`, `HR`, `MANAGER`, and `EMPLOYEE`.
- **Employee & Account Lifecycle**: HR/Admin employee creation with duplicate-email prevention, secure setup-token activation (`/setup-password`), manager assignment, search, and editing.
- **Auto-Generated Onboarding Checklist**: 6 starter tasks automatically created per hire; task progress dynamically calculated from MongoDB task records; employees cannot self-approve HR-verified document tasks.
- **Protected Document Management**: Extension + magic-byte validation, 5 MB limit, UUID server filenames, path-traversal protection, authenticated downloads, HR approve/reject with reason, and employee re-upload.
- **Unified LangGraph Onboarding Agent**: Single `StateGraph` assistant with 7 tools (`get_employee_details`, `get_onboarding_status`, `get_pending_tasks`, `get_document_status`, `get_team_onboarding_status`, `get_employee_statistics`, `get_company_policies`), strict RBAC isolation, and MongoDB conversation persistence.
- **Company Policy RAG**: HR uploads policy PDFs (extracted via PyMuPDF, embedded with `all-MiniLM-L6-v2`, stored in persistent ChromaDB) with publish/unpublish/delete controls and source citations.

## Database Collections

`users`, `employees`, `onboarding_tasks`, `documents`, `policies`, `notifications`, `conversations`, `audit_logs`.

## API Overview (`/api/v1`)

- **Auth**: `POST /auth/login`, `POST /auth/setup-password`, `GET /auth/me`, `POST /auth/logout`
- **Admin**: `GET/POST /admin/users`, `PATCH /admin/users/{id}/status`, `GET /admin/stats`
- **Employees**: `POST/GET /employees`, `GET/PUT/PATCH /employees/{id}`, `PUT /employees/me/personal-info`, `GET /employees/managers`
- **Onboarding**: `GET /onboarding/my-tasks`, `GET/POST /onboarding/{employee_id}/tasks`, `PUT/PATCH /onboarding/tasks/{task_id}`
- **Documents**: `POST /documents/upload`, `GET /documents/my-documents`, `GET /documents`, `GET /documents/{id}/download`, `PUT /documents/{id}/verify`
- **HR & Policies**: `GET/POST /hr/policies`, `POST /hr/policies/upload-pdf`, `PATCH /hr/policies/{id}/publish`, `DELETE /hr/policies/{id}`, `GET /hr/analytics`
- **Manager**: `GET /manager/employees`, `GET /manager/employees/{id}`, `GET /manager/progress`, `GET /manager/pending-activities`
- **AI Agent**: `GET /agent/status`, `POST /agent/chat`, `GET /agent/conversations`, `GET/DELETE /agent/conversations/{id}`
- **Notifications**: `GET /notifications`, `PUT/PATCH /notifications/{id}/read`, `PUT/PATCH /notifications/read-all`

## Environment Configuration

Copy `backend/.env.example` to `backend/.env` and `frontend/.env.example` to `frontend/.env`:

- `MONGODB_URI`: MongoDB connection string (leave blank for automatic local `mongomock` adapter)
- `JWT_SECRET`: Strong secret key for HS256 JWT signing
- `GROQ_API_KEY`: Groq API key for live LLM synthesis (never exposed to frontend)
- `ADMIN_EMAIL` / `ADMIN_PASSWORD`: Initial Admin account seeded at startup

## Installation & Startup Commands

```powershell
# Backend
cd backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python seed.py
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# Frontend (new terminal)
cd frontend
npm install
npm run dev
```

## Automated Tests

```powershell
# Backend (from project root)
backend\.venv\Scripts\python.exe -m pytest -v

# Frontend smoke & production build
cd frontend
npm test
npm run build
```

## Demo Workflow

1. Log in as **Admin** (`admin@onboardai.com`), review system stats, and create/manage **HR** and **Manager** accounts.
2. Log in as **HR** (`hr@onboardai.com`), create a new employee assigned to a manager (auto-generates account + 6 checklist tasks).
3. Activate/log in as **Employee**, update personal details, and upload an Identity Proof PDF.
4. Log in as **HR**, download and approve/reject the uploaded document, and upload a published Company Policy PDF.
5. Log in as **Manager** (`manager@onboardai.com`) to inspect assigned employee progress and pending tasks.
6. Open the **AI Assistant** tab in any role to ask onboarding, team, statistics, or company policy questions with source citations.
