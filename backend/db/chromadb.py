"""
ChromaDB client singleton + collection setup.
Uses the HTTP client to connect to the containerised ChromaDB instance.
"""
from __future__ import annotations
from typing import Any, Optional
import chromadb
from chromadb.config import Settings as ChromaSettings

from backend.config import settings

_client: Any = None


def get_chroma_client() -> Any:
    global _client
    if _client is None:
        _client = chromadb.HttpClient(
            host=settings.CHROMADB_HOST,
            port=settings.CHROMADB_PORT,
            settings=ChromaSettings(anonymized_telemetry=False),
        )
    return _client


def get_or_create_collection(name: str, metadata: dict = None):
    """Get or create a named collection."""
    client = get_chroma_client()
    return client.get_or_create_collection(
        name=name,
        metadata=metadata or {"hnsw:space": "cosine"},
    )


def setup_collections():
    """Ensure all three collections exist."""
    collections = {
        settings.COLLECTION_CUSTOMERS: {
            "hnsw:space": "cosine",
            "description": "Customer profile embeddings",
        },
        settings.COLLECTION_CAMPAIGNS: {
            "hnsw:space": "cosine",
            "description": "Past campaign decision embeddings",
        },
        settings.COLLECTION_PRODUCTS: {
            "hnsw:space": "cosine",
            "description": "Product profile embeddings",
        },
    }
    created = []
    for name, meta in collections.items():
        get_or_create_collection(name, meta)
        created.append(name)
    print(f"[ChromaDB] Collections ready: {created}")
    return created


def ping_chromadb() -> bool:
    """Health check."""
    try:
        client = get_chroma_client()
        client.heartbeat()
        return True
    except Exception as e:
        print(f"[ChromaDB] ping failed: {e}")
        return False
