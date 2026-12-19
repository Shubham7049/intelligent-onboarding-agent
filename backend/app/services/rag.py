"""ChromaDB + HuggingFace sentence-transformers RAG service for company policies."""

from __future__ import annotations

import logging
from typing import Any

import chromadb
from chromadb.config import Settings as ChromaSettings

from app.config import get_settings

logger = logging.getLogger(__name__)

_chroma_client: chromadb.PersistentClient | None = None
_chroma_path_str: str | None = None
_embedding_model: Any = None
_embedding_failed: bool = False


def _get_chroma_collection():
    global _chroma_client, _chroma_path_str
    settings = get_settings()
    settings.chroma_path.mkdir(parents=True, exist_ok=True)
    current_path = str(settings.chroma_path.resolve())
    if _chroma_client is None or _chroma_path_str != current_path:
        _chroma_client = chromadb.PersistentClient(
            path=current_path,
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        _chroma_path_str = current_path
    return _chroma_client.get_or_create_collection(name="company_policies")


def _get_embedder():
    global _embedding_model, _embedding_failed
    if _embedding_failed:
        return None
    if _embedding_model is None:
        try:
            from sentence_transformers import SentenceTransformer

            settings = get_settings()
            try:
                _embedding_model = SentenceTransformer(settings.EMBEDDING_MODEL, local_files_only=True)
            except Exception:
                _embedding_model = SentenceTransformer(settings.EMBEDDING_MODEL)
        except Exception as exc:
            _embedding_failed = True
            logger.warning("Could not load HuggingFace SentenceTransformer model: %s", exc)
            return None
    return _embedding_model


def chunk_text(text: str, chunk_size: int = 600, overlap: int = 100) -> list[str]:
    clean = " ".join(text.split())
    if not clean:
        return []
    chunks: list[str] = []
    start = 0
    step = max(1, chunk_size - overlap)
    while start < len(clean):
        end = start + chunk_size
        chunks.append(clean[start:end])
        if end >= len(clean):
            break
        start += step
    return chunks


def index_policy_document(
    policy_id: str,
    title: str,
    category: str,
    content: str,
    source_name: str | None = None,
) -> int:
    chunks = chunk_text(content)
    if not chunks:
        return 0

    collection = _get_chroma_collection()
    embedder = _get_embedder()

    # Replace any prior chunks for this policy_id cleanly
    delete_policy_from_index(policy_id)

    ids = [f"{policy_id}_chunk_{idx}" for idx in range(len(chunks))]
    metadatas = [
        {
            "policy_id": policy_id,
            "title": title,
            "category": category,
            "source_name": source_name or title,
            "chunk_index": idx,
        }
        for idx in range(len(chunks))
    ]

    if embedder is not None:
        embeddings = embedder.encode(chunks, normalize_embeddings=True).tolist()
        collection.upsert(ids=ids, documents=chunks, embeddings=embeddings, metadatas=metadatas)
    else:
        collection.upsert(ids=ids, documents=chunks, metadatas=metadatas)

    return len(chunks)


def delete_policy_from_index(policy_id: str) -> None:
    try:
        collection = _get_chroma_collection()
        collection.delete(where={"policy_id": policy_id})
    except Exception as exc:
        logger.warning("Could not delete policy %s from ChromaDB: %s", policy_id, exc)


def search_policies(query: str, top_k: int = 3, min_score: float | None = 0.18) -> list[dict[str, Any]]:
    collection = _get_chroma_collection()
    total = collection.count()
    if total == 0:
        return []

    n_results = min(top_k, total)
    embedder = _get_embedder()

    try:
        if embedder is not None:
            query_embedding = embedder.encode([query], normalize_embeddings=True).tolist()
            results = collection.query(query_embeddings=query_embedding, n_results=n_results)
        else:
            results = collection.query(query_texts=[query], n_results=n_results)
    except Exception as exc:
        logger.warning("ChromaDB query failed: %s", exc)
        return []

    docs = results.get("documents", [[]])[0]
    metas = results.get("metadatas", [[]])[0]
    dists = results.get("distances", [[]])[0]

    hits: list[dict[str, Any]] = []
    for doc_text, meta, dist in zip(docs, metas, dists):
        # Normalized embeddings yield squared L2 distance in [0, 4]; cosine similarity = 1 - dist/2
        score = round(1.0 - (float(dist) / 2.0), 4) if dist is not None else None
        if min_score is not None and score is not None and score < min_score:
            continue
        meta_dict = meta or {}
        hits.append(
            {
                "policy_id": meta_dict.get("policy_id", ""),
                "title": meta_dict.get("title", "Company Policy"),
                "category": meta_dict.get("category", "General"),
                "source": meta_dict.get("source_name") or meta_dict.get("title", "Company Policy"),
                "excerpt": doc_text,
                "score": score,
            }
        )
    return hits


def get_indexed_chunk_count() -> int:
    try:
        return _get_chroma_collection().count()
    except Exception:
        return 0
