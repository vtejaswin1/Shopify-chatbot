"""
RAG Agent — per-merchant ChromaDB semantic search.

Each merchant gets their own collection named  m_{merchant_id_no_dashes}.
Falls back to the default 'shopify_knowledge' collection (seeded by seed.py)
when no merchant-specific docs exist.
"""

import logging
import os
from functools import lru_cache

import chromadb
from chromadb.utils import embedding_functions

logger = logging.getLogger(__name__)

CHROMA_PATH      = os.path.join(os.path.dirname(__file__), "..", "chroma_db")
DEFAULT_COLLECTION = "shopify_knowledge"
EMBEDDING_MODEL  = "all-MiniLM-L6-v2"
TOP_K = 3


@lru_cache(maxsize=1)
def _ef():
    return embedding_functions.SentenceTransformerEmbeddingFunction(model_name=EMBEDDING_MODEL)


def _client() -> chromadb.PersistentClient:
    return chromadb.PersistentClient(path=os.path.abspath(CHROMA_PATH))


def _collection_name(merchant_id: str | None) -> str:
    if merchant_id:
        return f"m_{merchant_id.replace('-', '')[:40]}"
    return DEFAULT_COLLECTION


def _get_collection(name: str):
    return _client().get_or_create_collection(
        name=name,
        embedding_function=_ef(),
        metadata={"hnsw:space": "cosine"},
    )


def query(message: str, merchant_id: str | None = None, top_k: int = TOP_K) -> dict:
    """
    Query the merchant's knowledge collection.
    Falls back to the default collection if merchant has no docs.

    Returns: { chunks: [...], context_text: str }
    """
    logger.info("[RAG] Query merchant=%s | %r", merchant_id, message)

    # Try merchant-specific collection first
    col_name = _collection_name(merchant_id)
    try:
        col = _get_collection(col_name)
        if col.count() == 0 and merchant_id:
            # Fall back to default
            logger.debug("[RAG] Merchant collection empty, falling back to default.")
            col = _get_collection(DEFAULT_COLLECTION)
    except Exception:
        col = _get_collection(DEFAULT_COLLECTION)

    try:
        count = col.count()
        if count == 0:
            logger.warning("[RAG] No documents in collection '%s'.", col.name)
            return _empty()

        results = col.query(
            query_texts=[message],
            n_results=min(top_k, count),
            include=["documents", "metadatas", "distances"],
        )

        chunks = []
        for i, doc in enumerate(results["documents"][0]):
            dist = results["distances"][0][i]
            chunks.append({
                "id":       results["ids"][0][i],
                "document": doc,
                "metadata": results["metadatas"][0][i],
                "distance": round(dist, 4),
            })
            logger.debug("[RAG] chunk %d dist=%.4f", i + 1, dist)

        context_text = "\n\n---\n\n".join(c["document"] for c in chunks)
        logger.info("[RAG] Retrieved %d chunk(s) from '%s'.", len(chunks), col.name)
        return {"chunks": chunks, "context_text": context_text}

    except Exception as exc:
        logger.error("[RAG] Query error: %s", exc, exc_info=True)
        return _empty()


def _empty() -> dict:
    return {"chunks": [], "context_text": "No relevant knowledge base content found."}
