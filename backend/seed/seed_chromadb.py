"""
Embed and index all three ChromaDB collections from Postgres seed data.
Safe to re-run — deletes and re-adds documents by ID.
"""
import asyncio
from datetime import date

from backend.config import settings
from backend.db.chromadb import get_or_create_collection, setup_collections
from backend.rag.embedder import customer_to_document, product_to_document, campaign_to_document, embed_texts
from backend.seed.seed_postgres import CUSTOMERS, PRODUCTS, PAST_CAMPAIGNS


def seed_customer_profiles():
    collection = get_or_create_collection(settings.COLLECTION_CUSTOMERS)

    ids, docs, metas = [], [], []
    for c in CUSTOMERS:
        doc = customer_to_document(c)
        ids.append(c["customer_id"])
        docs.append(doc)
        metas.append({
            "customer_id": c["customer_id"],
            "loyalty_tier": c["loyalty_tier"],
            "price_sensitivity": c["price_sensitivity"],
            "acceptance_rate": c["acceptance_rate"],
            "campaign_fatigue_score": c["campaign_fatigue_score"],
            "affinity_tags": ",".join(c.get("affinity_tags") or []),
        })

    # Delete existing then upsert
    try:
        existing = collection.get(ids=ids)
        if existing["ids"]:
            collection.delete(ids=existing["ids"])
    except Exception:
        pass

    embeddings = embed_texts(docs)
    collection.add(ids=ids, documents=docs, embeddings=embeddings, metadatas=metas)
    print(f"[ChromaDB] Indexed {len(ids)} customer profiles ✓")


def seed_product_profiles():
    collection = get_or_create_collection(settings.COLLECTION_PRODUCTS)

    ids, docs, metas = [], [], []
    for p in PRODUCTS:
        # Compute days_to_expiry
        days = (p["expiry_date"] - date.today()).days
        p_with_days = {**p, "days_to_expiry": days}
        doc = product_to_document(p_with_days)
        ids.append(p["product_id"])
        docs.append(doc)
        metas.append({
            "product_id": p["product_id"],
            "category": p["category"],
            "urgency_tier": p["urgency_tier"],
            "days_to_expiry": days,
            "max_discount_pct": p["max_discount_pct"],
            "tags": ",".join(p.get("tags") or []),
        })

    try:
        existing = collection.get(ids=ids)
        if existing["ids"]:
            collection.delete(ids=existing["ids"])
    except Exception:
        pass

    embeddings = embed_texts(docs)
    collection.add(ids=ids, documents=docs, embeddings=embeddings, metadatas=metas)
    print(f"[ChromaDB] Indexed {len(ids)} product profiles ✓")


def seed_campaign_history():
    collection = get_or_create_collection(settings.COLLECTION_CAMPAIGNS)

    # Build enriched campaign docs with denormalised customer/product data
    customer_map = {c["customer_id"]: c for c in CUSTOMERS}
    product_map = {p["product_id"]: p for p in PRODUCTS}

    ids, docs, metas = [], [], []
    for camp in PAST_CAMPAIGNS:
        cust = customer_map.get(camp["customer_id"], {})
        prod = product_map.get(camp["product_id"], {})
        days = (prod.get("expiry_date", date.today()) - date.today()).days

        enriched = {
            **camp,
            "customer_name": cust.get("name", camp["customer_id"]),
            "loyalty_tier": cust.get("loyalty_tier", "UNKNOWN"),
            "price_sensitivity": cust.get("price_sensitivity", "UNKNOWN"),
            "product_name": prod.get("name", camp["product_id"]),
            "category": prod.get("category", "unknown"),
            "days_to_expiry": days,
            "urgency_tier": prod.get("urgency_tier", "UNKNOWN"),
            "response_hours": cust.get("response_latency_avg_hours", 0),
        }
        doc = campaign_to_document(enriched)
        ids.append(camp["campaign_id"])
        docs.append(doc)
        metas.append({
            "campaign_id": camp["campaign_id"],
            "customer_id": camp["customer_id"],
            "product_id": camp["product_id"],
            "product_category": prod.get("category", "unknown"),
            "strategy": camp["strategy"],
            "discount_pct": camp.get("discount_pct", 0),
            "outcome": camp["outcome"],
            "loyalty_tier": cust.get("loyalty_tier", "UNKNOWN"),
        })

    try:
        existing = collection.get(ids=ids)
        if existing["ids"]:
            collection.delete(ids=existing["ids"])
    except Exception:
        pass

    embeddings = embed_texts(docs)
    collection.add(ids=ids, documents=docs, embeddings=embeddings, metadatas=metas)
    print(f"[ChromaDB] Indexed {len(ids)} campaign history records ✓")


def seed_chromadb():
    print("[ChromaDB] Starting embedding seed...")
    setup_collections()
    seed_customer_profiles()
    seed_product_profiles()
    seed_campaign_history()
    print("[ChromaDB] ChromaDB seeding complete ✓")


if __name__ == "__main__":
    seed_chromadb()
