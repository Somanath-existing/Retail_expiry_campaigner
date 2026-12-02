"""
Serialization functions: Postgres records → text documents → embeddings.
Uses sentence-transformers locally (no extra API cost).
"""
from sentence_transformers import SentenceTransformer
from typing import List

import threading

_model: SentenceTransformer | None = None
_model_lock = threading.Lock()


def get_embedding_model() -> SentenceTransformer:
    global _model
    if _model is not None:
        return _model
    with _model_lock:
        # double-checked locking — another thread may have loaded it while we waited
        if _model is None:
            print("[Embedder] Loading sentence-transformer model...")
            _model = SentenceTransformer("all-MiniLM-L6-v2")
            print("[Embedder] Model loaded ✓")
    return _model


# Pre-warm the model at import time so it's ready before concurrent calls arrive
get_embedding_model()


def embed_texts(texts: List[str]) -> List[List[float]]:
    """Embed a list of strings, return list of float vectors."""
    model = get_embedding_model()
    embeddings = model.encode(texts, show_progress_bar=False, convert_to_numpy=True)
    return embeddings.tolist()


# ── Document serializers ───────────────────────────────────────────────────────

def customer_to_document(c: dict) -> str:
    accepted = ", ".join(c.get("accepted_offer_types") or []) or "none recorded"
    rejected = ", ".join(c.get("rejected_offer_types") or []) or "none recorded"
    affinity = ", ".join(c.get("affinity_tags") or []) or "unspecified"
    last_outcome = c.get("last_campaign_outcome") or "no prior campaigns"

    return (
        f"Customer {c['name']} (ID: {c['customer_id']}) is a {c['loyalty_tier']} "
        f"tier member. Purchase frequency score: {c['purchase_frequency']}/10. "
        f"Average basket value: ₹{c.get('avg_basket_value', 0):.0f}. "
        f"Strong affinity for: {affinity}. "
        f"Price sensitivity: {c['price_sensitivity']}. "
        f"Days since last purchase: {c.get('last_purchase_days', 'unknown')}. "
        f"Churn risk: {'yes' if c.get('churn_risk') else 'no'}. "
        f"\n\nCampaign behavior: Received {c['total_campaigns_received']} campaigns, "
        f"accepted {c['total_accepted']} (acceptance rate: {c['acceptance_rate']*100:.0f}%). "
        f"Only responds to discounts above {c['avg_discount_threshold']}%. "
        f"Has accepted: {accepted}. "
        f"Has rejected: {rejected}. "
        f"Current fatigue score: {c['campaign_fatigue_score']}/10. "
        f"Last campaign outcome: {last_outcome}. "
        f"Preferred contact time: {c.get('preferred_contact_time', 'any')}. "
        f"Average response latency: {c.get('response_latency_avg_hours', 0):.1f} hours."
    )


def product_to_document(p: dict) -> str:
    tags = ", ".join(p.get("tags") or []) or "general"
    days = p.get("days_to_expiry")
    if days is None:
        from datetime import date
        expiry = p.get("expiry_date")
        days = (expiry - date.today()).days if isinstance(expiry, date) else "unknown"

    return (
        f"Product {p['name']} (ID: {p['product_id']}) in category {p['category']}. "
        f"Current stock: {p['quantity']} units at ₹{p['retail_price']:.2f} retail price. "
        f"Cost price: ₹{p['cost_price']:.2f}. "
        f"Expires in {days} days — {p['urgency_tier']} urgency tier. "
        f"Margin floor: ₹{p['margin_floor']:.2f} (maximum allowable discount: {p['max_discount_pct']:.1f}%). "
        f"Product tags: {tags}."
    )


def campaign_to_document(camp: dict) -> str:
    run_date = camp.get("run_date", "unknown date")
    if hasattr(run_date, "strftime"):
        run_date = run_date.strftime("%Y-%m-%d")

    return (
        f"Campaign on {run_date}: Customer {camp.get('customer_name', camp.get('customer_id'))} "
        f"({camp.get('loyalty_tier', 'unknown')} tier, "
        f"price sensitivity: {camp.get('price_sensitivity', 'unknown')}) "
        f"was offered strategy {camp['strategy']} with "
        f"{camp.get('discount_pct', 0):.0f}% discount on "
        f"{camp.get('product_name', camp.get('product_id'))} "
        f"(category: {camp.get('category', 'unknown')}, "
        f"{camp.get('days_to_expiry', '?')} days to expiry, "
        f"{camp.get('urgency_tier', 'unknown')} urgency). "
        f"Agent reasoning: {camp.get('agent_reasoning', 'not recorded')}. "
        f"Outcome: {camp['outcome']}. "
        f"Response time: {camp.get('response_latency_avg_hours', camp.get('response_hours', 'unknown'))} hours."
    )
