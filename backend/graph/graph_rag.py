"""
GraphRAG: graph topology scopes and guides semantic retrieval.

Phase 1 — Neo4j traversal defines the candidate neighborhood (who can be retrieved).
Phase 2 — ChromaDB search is scoped to that neighborhood via ID filter.
Phase 3 — Graph relationship type modulates the final score (graph guides weighting).

Customers with no graph path to the product never enter the pipeline.
"""
import asyncio
from typing import Optional

from backend.db.neo4j import run_query
from backend.rag.retriever import find_similar_customers, async_find_similar_customers
from backend.rag.embedder import product_to_document


# ── Weights and constants ──────────────────────────────────────────────────────

# Relationship weights represent evidence strength for purchase intent.
# All values in [0, 1] so they blend cleanly with semantic + behavioral scores.
RELATIONSHIP_WEIGHTS: dict[str, float] = {
    "direct_purchase":   1.00,   # bought this exact product before
    "category_purchase": 0.80,   # bought a different product in same category
    "social_proof":      0.70,   # accepted a campaign targeting this category
    "category_affinity": 0.60,   # declared affinity only — no purchase evidence
}

TIER_MULTIPLIER: dict[str, float] = {"GOLD": 1.20, "SILVER": 1.10, "BRONZE": 1.00}

# Principled weighted blend — weights sum to 1.0, all inputs must be in [0, 1]
W_SEMANTIC    = 0.40   # how well the customer profile matches this product
W_GRAPH_REL   = 0.35   # how strong the graph relationship to this product is
W_BEHAVIORAL  = 0.25   # normalized purchase frequency × acceptance rate

SEMANTIC_FLOOR = 0.10  # floor for graph candidates the vector search ranked low
MAX_FREQUENCY  = 50.0  # normalization cap for purchase_frequency


# ── Core Neo4j queries ─────────────────────────────────────────────────────────

async def _get_direct_purchasers(product_id: str) -> list[dict]:
    """
    Customers who bought this exact product — the strongest graph signal.
    Kept as a separate query so this relationship type gets its own weight tier.
    """
    cypher = """
    MATCH (cust:Customer)-[:PURCHASED]->(p:Product {id: $product_id})
    RETURN DISTINCT
           cust.id AS customer_id,
           cust.name AS name,
           cust.loyalty_tier AS loyalty_tier,
           cust.purchase_frequency AS purchase_frequency,
           cust.price_sensitivity AS price_sensitivity,
           cust.acceptance_rate AS acceptance_rate,
           cust.campaign_fatigue_score AS campaign_fatigue_score
    ORDER BY cust.purchase_frequency DESC
    """
    return await run_query(cypher, {"product_id": product_id})


async def get_customers_by_category_affinity(product_id: str) -> list[dict]:
    """Graph traversal: customers with AFFINITY_FOR the product's category."""
    cypher = """
    MATCH (p:Product {id: $product_id})-[:BELONGS_TO]->(c:Category)
          <-[:AFFINITY_FOR]-(cust:Customer)
    RETURN cust.id AS customer_id,
           cust.name AS name,
           cust.loyalty_tier AS loyalty_tier,
           cust.purchase_frequency AS purchase_frequency,
           cust.price_sensitivity AS price_sensitivity,
           cust.acceptance_rate AS acceptance_rate,
           cust.campaign_fatigue_score AS campaign_fatigue_score,
           c.name AS matched_category
    ORDER BY cust.purchase_frequency DESC
    """
    return await run_query(cypher, {"product_id": product_id})


async def get_customers_who_purchased_category(product_id: str) -> list[dict]:
    """
    Customers who purchased a different product in the same category.
    WHERE other.id <> $product_id excludes direct purchasers — they get
    the higher-weight direct_purchase tier in _build_graph_neighborhood.
    """
    cypher = """
    MATCH (p:Product {id: $product_id})-[:BELONGS_TO]->(cat:Category)
    MATCH (other:Product)-[:BELONGS_TO]->(cat)
    WHERE other.id <> $product_id
    MATCH (cust:Customer)-[:PURCHASED]->(other)
    RETURN DISTINCT
           cust.id AS customer_id,
           cust.name AS name,
           cust.loyalty_tier AS loyalty_tier,
           cust.purchase_frequency AS purchase_frequency,
           cust.acceptance_rate AS acceptance_rate,
           cust.campaign_fatigue_score AS campaign_fatigue_score,
           cat.name AS matched_category,
           collect(DISTINCT other.name) AS purchased_products
    ORDER BY cust.purchase_frequency DESC
    """
    return await run_query(cypher, {"product_id": product_id})


async def get_similar_accepted_campaign_customers(
    category: str, strategy: str = "DISCOUNT_OFFER"
) -> list[dict]:
    """Social proof: customers who accepted campaigns targeting this category."""
    cypher = """
    MATCH (cust:Customer)-[:RECEIVED]->(camp:Campaign {strategy: $strategy})
          -[:TARGETED]->(p:Product)-[:BELONGS_TO]->(cat:Category {name: $category})
    WHERE camp.outcome = 'ACCEPTED'
    RETURN DISTINCT
           cust.id AS customer_id,
           cust.name AS name,
           cust.loyalty_tier AS loyalty_tier,
           cust.purchase_frequency AS purchase_frequency,
           cust.acceptance_rate AS acceptance_rate,
           cust.campaign_fatigue_score AS campaign_fatigue_score,
           camp.discount_pct AS accepted_discount_pct
    ORDER BY camp.discount_pct ASC
    LIMIT 5
    """
    return await run_query(cypher, {"category": category, "strategy": strategy})


async def get_customer_purchase_graph(customer_id: str) -> dict:
    """Customer's full purchase and category context — used in build_strategy_inputs."""
    cypher = """
    MATCH (c:Customer {id: $customer_id})
    OPTIONAL MATCH (c)-[:PURCHASED]->(p:Product)-[:BELONGS_TO]->(cat:Category)
    OPTIONAL MATCH (c)-[:AFFINITY_FOR]->(acat:Category)
    RETURN c.id AS customer_id,
           c.name AS name,
           c.loyalty_tier AS loyalty_tier,
           c.purchase_frequency AS purchase_frequency,
           c.acceptance_rate AS acceptance_rate,
           c.campaign_fatigue_score AS campaign_fatigue_score,
           collect(DISTINCT p.name) AS purchased_products,
           collect(DISTINCT cat.name) AS purchase_categories,
           collect(DISTINCT acat.name) AS affinity_categories
    """
    results = await run_query(cypher, {"customer_id": customer_id})
    return results[0] if results else {}


async def get_customer_campaign_history_graph(customer_id: str) -> list[dict]:
    """All campaigns a customer received — for fatigue and pattern analysis."""
    cypher = """
    MATCH (c:Customer {id: $customer_id})-[r:RECEIVED]->(camp:Campaign)
          -[:TARGETED]->(p:Product)
    RETURN camp.id AS campaign_id,
           camp.strategy AS strategy,
           camp.outcome AS outcome,
           camp.discount_pct AS discount_pct,
           camp.date AS date,
           p.name AS product_name,
           p.id AS product_id
    ORDER BY camp.date DESC
    LIMIT 10
    """
    return await run_query(cypher, {"customer_id": customer_id})


async def get_product_category(product_id: str) -> Optional[str]:
    """Helper: resolve a product's category from Neo4j."""
    cypher = """
    MATCH (p:Product {id: $pid})-[:BELONGS_TO]->(c:Category)
    RETURN c.name AS category
    """
    results = await run_query(cypher, {"pid": product_id})
    return results[0]["category"] if results else None


# ── GraphRAG ───────────────────────────────────────────────────────────────────

def _normalize_frequency(freq: float) -> float:
    """Clamp purchase_frequency to [0, 1] against a reasonable ceiling."""
    return min(freq / MAX_FREQUENCY, 1.0)


async def _build_graph_neighborhood(product_id: str) -> dict[str, dict]:
    """
    Phase 1: define the candidate set via concurrent Neo4j traversals.

    Returns {customer_id: {...fields, relationship_type, graph_weight}}

    Priority order (highest wins when a customer appears in multiple traversals):
      direct_purchase > category_purchase > social_proof > category_affinity

    We insert in ascending priority so higher-priority writes overwrite lower ones.
    """
    # Resolve category first — needed for social_proof traversal
    category = await get_product_category(product_id)

    # BUG 3 FIX: asyncio.coroutine was removed in Python 3.11.
    # Use a plain async lambda via asyncio.gather with a coroutine that returns [].
    async def _empty() -> list:
        return []

    # Run all four traversals concurrently
    direct, cat_purchase, affinity, social = await asyncio.gather(
        _get_direct_purchasers(product_id),
        get_customers_who_purchased_category(product_id),
        get_customers_by_category_affinity(product_id),
        get_similar_accepted_campaign_customers(category) if category else _empty(),
    )

    neighborhood: dict[str, dict] = {}

    def _add(customers: list[dict], rel_type: str) -> None:
        """
        Upsert into neighborhood. Higher-weight relationship types
        overwrite lower-weight ones — a customer retains their strongest signal.
        """
        weight = RELATIONSHIP_WEIGHTS[rel_type]
        for c in customers:
            cid = c["customer_id"]
            existing = neighborhood.get(cid)
            if existing is None or existing["graph_weight"] < weight:
                neighborhood[cid] = {
                    **c,
                    "relationship_type": rel_type,
                    "graph_weight": weight,
                }

    # Insert weakest first so stronger signals overwrite
    _add(affinity,     "category_affinity")
    _add(social,       "social_proof")
    _add(cat_purchase, "category_purchase")
    _add(direct,       "direct_purchase")

    return neighborhood


async def find_relevant_customers_graphrag(product: dict) -> list[dict]:
    """
    True GraphRAG customer discovery.

    Phase 1 — Graph traversal defines the candidate neighborhood.
               Customers must have a graph path to this product to enter at all.

    Phase 2 — ChromaDB search is scoped to neighborhood IDs via where filter.
               The graph controls who gets retrieved — not just re-ranked after.

    Phase 3 — Graph relationship type modulates the semantic score.
               final_score = blend(semantic, graph_weight, behavioral)
                           × fatigue_penalty × tier_multiplier
               All inputs normalized to [0, 1] before blending.
    """
    product_id  = product["product_id"]
    product_doc = product_to_document({
        **product,
        "days_to_expiry": product.get("days_to_expiry", 3),
    })

    # ── Phase 1: graph defines the candidate set ───────────────────────────────
    neighborhood = await _build_graph_neighborhood(product_id)

    if not neighborhood:
        return []  # no graph paths to this product — nothing to retrieve

    candidate_ids = list(neighborhood.keys())

    # ── Phase 2: semantic search scoped to the graph neighborhood ─────────────
    # customer_id_filter compiles to ChromaDB where: {"customer_id": {"$in": [...]}}.
    # Semantic search only operates inside the graph-defined candidate pool —
    # this is the structural difference from parallel retrieval + score fusion.
    semantic_results = await async_find_similar_customers(
        product_doc,
        n_results=len(candidate_ids),
        customer_id_filter=candidate_ids,
    )
    semantic_scores: dict[str, float] = {
        sr["metadata"]["customer_id"]: sr["similarity"]
        for sr in semantic_results
    }

    # ── Phase 3: graph-modulated scoring ──────────────────────────────────────
    ranked = []
    for cid, ctx in neighborhood.items():
        sem_score    = semantic_scores.get(cid, SEMANTIC_FLOOR)
        graph_weight = ctx["graph_weight"]                                # already [0, 1]
        behavioral   = (
            _normalize_frequency(ctx.get("purchase_frequency", 5.0))     # → [0, 1]
            * ctx.get("acceptance_rate", 0.5)                             # already [0, 1]
        )

        fatigue_penalty = 1.0 - (ctx.get("campaign_fatigue_score", 0) / 10.0)
        tier_mult       = TIER_MULTIPLIER.get(ctx.get("loyalty_tier", "BRONZE"), 1.00)

        base_score  = (
            W_SEMANTIC   * sem_score    +
            W_GRAPH_REL  * graph_weight +
            W_BEHAVIORAL * behavioral
        )
        final_score = base_score * fatigue_penalty * tier_mult

        ranked.append({
            **ctx,
            "semantic_similarity":  round(sem_score, 3),
            "final_score":          round(final_score, 4),
            # preserve downstream field contracts
            "graph_affinity_match": ctx["relationship_type"] in ("category_affinity", "direct_purchase"),
            "graph_purchase_match": ctx["relationship_type"] in ("direct_purchase", "category_purchase"),
            "semantic_match":       cid in semantic_scores,
        })

    ranked.sort(key=lambda x: x["final_score"], reverse=True)
    return ranked[:10]
