"""
ChromaDB semantic retrieval functions.
Used by MCP tools to find similar customers, products, and past campaigns.
"""
import asyncio
from functools import partial
from typing import Optional

from backend.config import settings
from backend.db.chromadb import get_or_create_collection
from backend.rag.embedder import embed_texts


def _query_collection(
    collection_name: str,
    query_text: Optional[str] = None,
    n_results: int = 5,
    where: Optional[dict] = None,
    query_embedding: Optional[list] = None,
) -> list[dict]:
    """Generic semantic query against a named collection.

    Accepts either query_text (embeds on the fly) or a pre-computed
    query_embedding vector (skips the SentenceTransformer call entirely).
    """
    collection = get_or_create_collection(collection_name)
    if query_embedding is None:
        if not query_text:
            raise ValueError("Either query_text or query_embedding must be provided.")
        query_embedding = embed_texts([query_text])[0]

    kwargs = {
        "query_embeddings": [query_embedding],
        "n_results": n_results,
        "include": ["documents", "metadatas", "distances"],
    }
    if where:
        kwargs["where"] = where

    results = collection.query(**kwargs)

    output = []
    if results.get("ids") and len(results["ids"]) > 0:
        for i in range(len(results["ids"][0])):
            output.append({
                "id": results["ids"][0][i],
                "document": results["documents"][0][i],
                "metadata": results["metadatas"][0][i],
                "distance": results["distances"][0][i],
                "similarity": round(1 - results["distances"][0][i], 4),
            })
    return output


def find_similar_customers(
    product_context: str,
    n_results: int = 8,
    customer_id_filter: Optional[list] = None,
) -> list[dict]:
    """
    Semantic search: find customers whose profiles match a product's context.
    Optionally filter to a specific set of customer_ids (graph-guided scoping).
    Used to augment graph-based customer discovery.
    """
    where = {}
    if customer_id_filter:
        where["customer_id"] = {"$in": customer_id_filter}

    return _query_collection(
        collection_name=settings.COLLECTION_CUSTOMERS,
        query_text=product_context,
        n_results=n_results,
        where=where if where else None,
    )


def find_similar_campaigns(
    context: str,
    n_results: int = 3,
    outcome_filter: Optional[str] = None,
    category_filter: Optional[str] = None,
) -> list[dict]:
    """
    Retrieve past campaigns semantically similar to the current customer+product context.
    Optionally filter by outcome (ACCEPTED/IGNORED/REJECTED) or product category.
    """
    where = {}
    if outcome_filter:
        where["outcome"] = {"$eq": outcome_filter}
    if category_filter:
        where["product_category"] = {"$eq": category_filter}

    return _query_collection(
        collection_name=settings.COLLECTION_CAMPAIGNS,
        query_text=context,
        n_results=n_results,
        where=where if where else None,
    )


def find_similar_products(product_context: str, n_results: int = 3) -> list[dict]:
    """
    Find semantically similar products — useful for cross-category matching hints.
    """
    return _query_collection(
        collection_name=settings.COLLECTION_PRODUCTS,
        query_text=product_context,
        n_results=n_results,
    )


# ── Async wrappers (offload blocking ChromaDB HTTP calls to thread pool) ──────

async def async_find_similar_customers(
    product_context: str,
    n_results: int = 8,
    customer_id_filter: Optional[list] = None,
) -> list[dict]:
    """Async wrapper: runs find_similar_customers in a thread pool executor."""
    loop = asyncio.get_event_loop()
    fn = partial(find_similar_customers, product_context, n_results, customer_id_filter)
    return await loop.run_in_executor(None, fn)


async def async_find_similar_campaigns(
    context: str,
    n_results: int = 3,
    outcome_filter: Optional[str] = None,
    category_filter: Optional[str] = None,
) -> list[dict]:
    """Async wrapper: runs find_similar_campaigns in a thread pool executor."""
    loop = asyncio.get_event_loop()
    fn = partial(find_similar_campaigns, context, n_results, outcome_filter, category_filter)
    return await loop.run_in_executor(None, fn)


async def async_find_similar_campaigns_with_embedding(
    embedding: list,
    n_results: int = 3,
    outcome_filter: Optional[str] = None,
) -> list[dict]:
    """Async wrapper: query campaign history reusing a pre-computed embedding vector.

    Eliminates redundant SentenceTransformer encode() calls when the same
    context_query is used across multiple ChromaDB filters (all/ACCEPTED/IGNORED).
    """
    where = {}
    if outcome_filter:
        where["outcome"] = {"$eq": outcome_filter}
    loop = asyncio.get_running_loop()
    fn = partial(
        _query_collection,
        collection_name=settings.COLLECTION_CAMPAIGNS,
        n_results=n_results,
        where=where if where else None,
        query_embedding=embedding,
    )
    return await loop.run_in_executor(None, fn)


def get_customer_profile_document(customer_id: str) -> Optional[str]:
    """Fetch the embedded document for a specific customer by ID."""
    collection = get_or_create_collection(settings.COLLECTION_CUSTOMERS)
    result = collection.get(ids=[customer_id], include=["documents"])
    if result["documents"]:
        return result["documents"][0]
    return None


def update_campaign_outcome(campaign_id: str, outcome: str) -> None:
    """
    Update the outcome field on an existing campaign document in ChromaDB.
    Called when a user marks a campaign as ACCEPTED / IGNORED / REJECTED.
    This keeps future RAG evidence accurate — agents won't see stale PENDING outcomes.
    """
    collection = get_or_create_collection(settings.COLLECTION_CAMPAIGNS)
    try:
        existing = collection.get(ids=[campaign_id], include=["metadatas"])
        if existing["ids"]:
            current_meta = existing["metadatas"][0]
            current_meta["outcome"] = outcome
            collection.update(ids=[campaign_id], metadatas=[current_meta])
    except Exception as e:
        print(f"[ChromaDB] update_campaign_outcome warning for {campaign_id}: {e}")


def upsert_campaign_document(
    campaign_id: str,
    document: str,
    metadata: dict,
) -> str:
    """
    Add a newly-created campaign to the campaign_history collection
    so future agent calls can retrieve it as evidence.
    Returns the campaign_id.
    """
    collection = get_or_create_collection(settings.COLLECTION_CAMPAIGNS)
    embedding = embed_texts([document])[0]
    collection.upsert(
        ids=[campaign_id],
        documents=[document],
        embeddings=[embedding],
        metadatas=[metadata],
    )
    return campaign_id
