"""FastAPI application entrypoint for Intelligent Onboarding Agent."""

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.db import REQUIRED_COLLECTIONS, close_mongo_connection, connect_to_mongo, db_manager
from app.routers import admin, agent, ai, auth, documents, employee, employees, hr, manager, notifications, onboarding


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await connect_to_mongo()
    yield
    await close_mongo_connection()


settings = get_settings()

app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description="Intelligent Onboarding Agent — HRMS & AI Onboarding Platform",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
    # Keeping this inside FastAPI ensures CORSMiddleware still attaches headers on unexpected 500s.
    return JSONResponse(
        status_code=500,
        content={"detail": f"Internal server error: {type(exc).__name__}"},
    )


@app.get(f"{settings.API_V1_PREFIX}/health", tags=["Health"])
async def health_check() -> dict[str, Any]:
    return {
        "status": "ok",
        "app": settings.APP_NAME,
        "database_mode": db_manager.mode,
        "collections": REQUIRED_COLLECTIONS,
        "groq_configured": bool(settings.GROQ_API_KEY.strip()),
    }


app.include_router(auth.router, prefix=settings.API_V1_PREFIX)
app.include_router(admin.router, prefix=settings.API_V1_PREFIX)
app.include_router(employees.router, prefix=settings.API_V1_PREFIX)
app.include_router(onboarding.router, prefix=settings.API_V1_PREFIX)
app.include_router(documents.router, prefix=settings.API_V1_PREFIX)
app.include_router(hr.router, prefix=settings.API_V1_PREFIX)
app.include_router(manager.router, prefix=settings.API_V1_PREFIX)
app.include_router(employee.router, prefix=settings.API_V1_PREFIX)
app.include_router(ai.router, prefix=settings.API_V1_PREFIX)
app.include_router(agent.router, prefix=settings.API_V1_PREFIX)
app.include_router(notifications.router, prefix=settings.API_V1_PREFIX)
