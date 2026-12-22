"""MongoDB connection manager using PyMongo Async with local mongomock fallback."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

import certifi
import mongomock
from pymongo import ASCENDING, DESCENDING, AsyncMongoClient
from pymongo.errors import AutoReconnect

from app.config import get_settings
from app.security import hash_password

logger = logging.getLogger(__name__)


class InMemoryAsyncCursor:
    """Async cursor adapter over a synchronous mongomock cursor."""

    def __init__(self, cursor: Any):
        self._cursor = cursor

    def sort(self, key_or_list: Any, direction: int | None = None) -> "InMemoryAsyncCursor":
        if direction is not None:
            self._cursor = self._cursor.sort(key_or_list, direction)
        else:
            self._cursor = self._cursor.sort(key_or_list)
        return self

    def skip(self, count: int) -> "InMemoryAsyncCursor":
        self._cursor = self._cursor.skip(count)
        return self

    def limit(self, count: int) -> "InMemoryAsyncCursor":
        self._cursor = self._cursor.limit(count)
        return self

    async def to_list(self, length: int | None = None) -> list[dict[str, Any]]:
        if length is None or length <= 0:
            return list(self._cursor)
        results: list[dict[str, Any]] = []
        for idx, doc in enumerate(self._cursor):
            if idx >= length:
                break
            results.append(doc)
        return results

    def __aiter__(self):
        self._iter = iter(self._cursor)
        return self

    async def __anext__(self) -> dict[str, Any]:
        try:
            return next(self._iter)
        except StopIteration as exc:
            raise StopAsyncIteration from exc


class InMemoryAsyncCollection:
    """Async collection adapter over mongomock.Collection."""

    def __init__(self, collection: mongomock.Collection):
        self._collection = collection

    async def find_one(self, *args: Any, **kwargs: Any) -> dict[str, Any] | None:
        return self._collection.find_one(*args, **kwargs)

    def find(self, *args: Any, **kwargs: Any) -> InMemoryAsyncCursor:
        return InMemoryAsyncCursor(self._collection.find(*args, **kwargs))

    async def insert_one(self, *args: Any, **kwargs: Any):
        return self._collection.insert_one(*args, **kwargs)

    async def update_one(self, *args: Any, **kwargs: Any):
        return self._collection.update_one(*args, **kwargs)

    async def update_many(self, *args: Any, **kwargs: Any):
        return self._collection.update_many(*args, **kwargs)

    async def delete_one(self, *args: Any, **kwargs: Any):
        return self._collection.delete_one(*args, **kwargs)

    async def count_documents(self, *args: Any, **kwargs: Any) -> int:
        return self._collection.count_documents(*args, **kwargs)

    async def create_index(self, *args: Any, **kwargs: Any):
        return self._collection.create_index(*args, **kwargs)

    def aggregate(self, pipeline: list[dict[str, Any]], **kwargs: Any) -> InMemoryAsyncCursor:
        return InMemoryAsyncCursor(self._collection.aggregate(pipeline, **kwargs))


class InMemoryAsyncDatabase:
    """Async database adapter over mongomock.Database."""

    def __init__(self, db: mongomock.Database):
        self._db = db

    def __getitem__(self, name: str) -> InMemoryAsyncCollection:
        return InMemoryAsyncCollection(self._db[name])


class DatabaseManager:
    client: AsyncMongoClient | mongomock.MongoClient | None = None
    db: Any = None
    mode: str = "uninitialized"


db_manager = DatabaseManager()

REQUIRED_COLLECTIONS = [
    "users",
    "employees",
    "onboarding_tasks",
    "documents",
    "policies",
    "policy_acknowledgements",
    "notifications",
    "conversations",
    "audit_logs",
]


async def connect_to_mongo() -> None:
    settings = get_settings()
    uri = settings.MONGODB_URI.strip()

    if uri:
        kwargs: dict[str, Any] = {
            "serverSelectionTimeoutMS": 10000,
            "connectTimeoutMS": 10000,
            "minPoolSize": 2,
            "retryReads": True,
            "retryWrites": True,
        }
        if uri.startswith("mongodb+srv://") or "tls=true" in uri.lower():
            kwargs["tlsCAFile"] = certifi.where()

        client: AsyncMongoClient | None = None
        last_exc: Exception | None = None
        for attempt in range(6):
            client = AsyncMongoClient(uri, **kwargs)
            try:
                await client.admin.command("ping")
                last_exc = None
                break
            except AutoReconnect as exc:
                last_exc = exc
                logger.warning("MongoDB Atlas ping attempt %s failed (%s); retrying...", attempt + 1, exc)
                await client.close()
                client = None
                await asyncio.sleep(0.5)
        if last_exc is not None or client is None:
            if client is not None:
                await client.close()
            raise last_exc or RuntimeError("Unable to connect to MongoDB Atlas.")
        db_manager.client = client
        db_manager.db = client[settings.DATABASE_NAME]
        db_manager.mode = "mongodb_atlas"
        logger.info("Connected to MongoDB database '%s' via PyMongo Async.", settings.DATABASE_NAME)
    elif settings.is_production:
        raise RuntimeError("MONGODB_URI must be configured in production; mock fallback is disabled.")
    else:
        mock_client = mongomock.MongoClient()
        db_manager.client = mock_client
        db_manager.db = InMemoryAsyncDatabase(mock_client[settings.DATABASE_NAME])
        db_manager.mode = "in_memory_mock"
        logger.warning(
            "MONGODB_URI is not set. Running with in-memory mongomock adapter for '%s'.",
            settings.DATABASE_NAME,
        )

    await ensure_indexes()
    await ensure_initial_admin()


async def close_mongo_connection() -> None:
    if db_manager.client is not None:
        close_fn = getattr(db_manager.client, "close", None)
        if callable(close_fn):
            result = close_fn()
            if hasattr(result, "__await__"):
                await result
    db_manager.client = None
    db_manager.db = None
    db_manager.mode = "uninitialized"


async def ensure_indexes() -> None:
    db = get_db()
    await db["users"].create_index([("email", ASCENDING)], unique=True)
    await db["users"].create_index([("role", ASCENDING), ("is_active", ASCENDING)])

    await db["employees"].create_index([("user_id", ASCENDING)], unique=True)
    await db["employees"].create_index([("email", ASCENDING)], unique=True)
    await db["employees"].create_index([("hr_id", ASCENDING)])
    await db["employees"].create_index([("hr_id", ASCENDING), ("onboarding_status", ASCENDING)])
    await db["employees"].create_index([("manager_id", ASCENDING)])
    await db["employees"].create_index([("department", ASCENDING)])

    await db["onboarding_tasks"].create_index([("employee_id", ASCENDING), ("status", ASCENDING)])
    await db["onboarding_tasks"].create_index([("due_date", ASCENDING)])

    await db["documents"].create_index([("employee_id", ASCENDING), ("status", ASCENDING)])
    await db["documents"].create_index([("doc_type", ASCENDING)])

    await db["policies"].create_index([("category", ASCENDING)])
    await db["policies"].create_index([("created_at", DESCENDING)])

    await db["policy_acknowledgements"].create_index(
        [("employee_id", ASCENDING), ("policy_id", ASCENDING), ("policy_version", ASCENDING)],
        unique=True,
    )
    await db["policy_acknowledgements"].create_index([("employee_id", ASCENDING), ("acknowledged_at", DESCENDING)])

    await db["notifications"].create_index([("user_id", ASCENDING), ("is_read", ASCENDING)])
    await db["notifications"].create_index([("user_id", ASCENDING), ("event_key", ASCENDING)])
    await db["notifications"].create_index([("created_at", DESCENDING)])

    await db["conversations"].create_index([("user_id", ASCENDING), ("updated_at", DESCENDING)])

    await db["audit_logs"].create_index([("actor_id", ASCENDING)])
    await db["audit_logs"].create_index([("action", ASCENDING), ("created_at", DESCENDING)])


async def ensure_initial_admin() -> None:
    """Create initial Admin user only from environment configuration."""
    settings = get_settings()
    email = settings.ADMIN_EMAIL.strip().lower()
    password = settings.ADMIN_PASSWORD.strip()
    if not email or not password:
        return

    db = get_db()
    existing = await db["users"].find_one({"email": email})
    if existing:
        return

    now = datetime.now(timezone.utc)
    await db["users"].insert_one(
        {
            "email": email,
            "full_name": settings.ADMIN_NAME.strip() or "System Administrator",
            "password_hash": hash_password(password),
            "role": "ADMIN",
            "is_active": True,
            "created_at": now,
            "updated_at": now,
        }
    )
    logger.info("Provisioned initial ADMIN account from environment for %s.", email)


def get_db() -> Any:
    if db_manager.db is None:
        raise RuntimeError("Database has not been initialized.")
    return db_manager.db
