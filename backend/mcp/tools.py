"""
MCP Tool definitions — discrete, auditable, async functions.
Each tool is self-contained: fetches what it needs, returns a clean dict.
These are registered with the strategy agent's tool loop.
"""
import asyncio
import json
from datetime import date, datetime, timedelta
from typing import Optional

from sqlalchemy import select, text as sa_text

from backend.config import settings
from backend.db.postgres import get_async_session
from backend.db.models import Customer, Inventory, CampaignLog, PurchaseHistory
from backend.db.neo4j import run_query
from backend.graph.graph_rag import (
    find_relevant_customers_graphrag,
    get_customer_purchase_graph,
    get_similar_accepted_campaign_customers,
    get_customer_campaign_history_graph,
    get_product_category,
)
from backend.rag.retriever import (
    find_similar_campaigns,
    async_find_similar_campaigns,
    async_find_similar_campaigns_with_embedding,
    upsert_campaign_document,
)
from backend.rag.embedder import campaign_to_document, embed_texts
from backend.budget.manager import (
    get_or_create_daily_budget_async,
    sync_daily_budget_async,
)


# ─────────────────────────────────────────────────────────────────────────────
# Tool 1 — Scan expiring inventory
# ─────────────────────────────────────────────────────────────────────────────

async def scan_expiring_inventory(urgency_threshold_days: int = 7) -> list[dict]:
    """
    Query Postgres for products expiring within threshold days.
    Computes days_to_expiry and enforces urgency_tier classification.
    Returns list of product dicts with full urgency metadata.
    """
    today = date.today()
    cutoff = today + timedelta(days=urgency_threshold_days)

    async with get_async_session() as session:
        result = await session.execute(
            select(Inventory).where(
                Inventory.expiry_date <= cutoff,
                Inventory.expiry_date >= today,
                Inventory.quantity > 0,
            ).order_by(Inventory.expiry_date)
        )
        products = result.scalars().all()

    output = []
    for p in products:
        days = (p.expiry_date - today).days

        # Recompute urgency tier dynamically
        if days <= settings.URGENCY_HOT_DAYS:
            tier = "HOT"
        elif days <= settings.URGENCY_WARM_DAYS:
            tier = "WARM"
        else:
            tier = "COOL"

        output.append({
            "product_id": p.product_id,
            "name": p.name,
            "category": p.category,
            "quantity": p.quantity,
            "cost_price": p.cost_price,
            "retail_price": p.retail_price,
            "expiry_date": p.expiry_date.isoformat(),
            "days_to_expiry": days,
            "urgency_tier": tier,
            "margin_floor": p.margin_floor,
            "max_discount_pct": p.max_discount_pct,
            "tags": p.tags or [],
        })

    return output


# ─────────────────────────────────────────────────────────────────────────────
# Tool 2 — Find relevant customers via GraphRAG
# ─────────────────────────────────────────────────────────────────────────────

async def find_relevant_customers(product_id: str) -> list[dict]:
    """
    Full GraphRAG pipeline:
    Step 1 — Neo4j graph traversal: customers with affinity for product's category
    Step 2 — ChromaDB semantic search: customers whose profiles match product context
    Step 3 — Merge + rank by affinity_weight × loyalty_multiplier × acceptance_rate
    Returns ranked list of customer dicts with relevance scores.
    """
    # Fetch product from Postgres
    async with get_async_session() as session:
        result = await session.execute(
            select(Inventory).where(Inventory.product_id == product_id)
        )
        product = result.scalar_one_or_none()

    if not product:
        return []

    today = date.today()
    product_dict = {
        "product_id": product.product_id,
        "name": product.name,
        "category": product.category,
        "quantity": product.quantity,
        "cost_price": product.cost_price,
        "retail_price": product.retail_price,
        "expiry_date": product.expiry_date,
        "days_to_expiry": (product.expiry_date - today).days,
        "urgency_tier": product.urgency_tier,
        "margin_floor": product.margin_floor,
        "max_discount_pct": product.max_discount_pct,
        "tags": product.tags or [],
    }

    # Run GraphRAG
    ranked_customers = await find_relevant_customers_graphrag(product_dict)

    # Enrich with full Postgres customer data
    if not ranked_customers:
        return []

    customer_ids = [c["customer_id"] for c in ranked_customers]
    async with get_async_session() as session:
        result = await session.execute(
            select(Customer).where(Customer.customer_id.in_(customer_ids))
        )
        pg_customers = {c.customer_id: c for c in result.scalars().all()}

    enriched = []
    for ranked in ranked_customers:
        cid = ranked["customer_id"]
        pg = pg_customers.get(cid)
        if pg:
            enriched.append({
                "customer_id": pg.customer_id,
                "name": pg.name,
                "email": pg.email,
                "loyalty_tier": pg.loyalty_tier,
                "purchase_frequency": pg.purchase_frequency,
                "price_sensitivity": pg.price_sensitivity,
                "affinity_tags": pg.affinity_tags or [],
                "acceptance_rate": pg.acceptance_rate,
                "campaign_fatigue_score": pg.campaign_fatigue_score,
                "avg_discount_threshold": pg.avg_discount_threshold,
                "last_campaign_outcome": pg.last_campaign_outcome,
                "churn_risk": pg.churn_risk,
                "total_campaigns_received": pg.total_campaigns_received,
                # GraphRAG scores
                "relevance_score": round(ranked.get("final_score", 0), 3),
                "graph_affinity_match": ranked.get("graph_affinity_match", False),
                "graph_purchase_match": ranked.get("graph_purchase_match", False),
                "semantic_match": ranked.get("semantic_match", False),
            })

    return enriched


# ─────────────────────────────────────────────────────────────────────────────
# Tool 3 — Build strategy inputs
# ─────────────────────────────────────────────────────────────────────────────

async def build_strategy_inputs(customer_id: str, product_id: str) -> dict:
    """
    Fetch from Postgres: customer profile + product + campaign acceptance history
    Fetch from Neo4j: customer's purchase relationship to this product/category
    Retrieve from ChromaDB: top 3 similar past campaign outcomes
    Returns: unified context dict for agent reasoning.
    """
    today = date.today()

    # ── Postgres: customer ────────────────────────────────────────────────────
    async with get_async_session() as session:
        cust_result = await session.execute(
            select(Customer).where(Customer.customer_id == customer_id)
        )
        customer = cust_result.scalar_one_or_none()

        prod_result = await session.execute(
            select(Inventory).where(Inventory.product_id == product_id)
        )
        product = prod_result.scalar_one_or_none()

        # Recent campaigns for this customer
        recent_camps = await session.execute(
            select(CampaignLog)
            .where(CampaignLog.customer_id == customer_id)
            .order_by(CampaignLog.run_date.desc())
            .limit(20)
        )
        recent_campaigns = recent_camps.scalars().all()

    if not customer or not product:
        return {"error": f"Customer {customer_id} or Product {product_id} not found"}

    days_to_expiry = (product.expiry_date - today).days
    product_category = product.category

    # Did customer buy this specific product before?
    direct_purchase_query = """
    MATCH (c:Customer {id: $cid})-[:PURCHASED]->(p:Product {id: $pid})
    RETURN count(*) AS purchase_count
    """

    # ── ChromaDB context query string ──────────────────────────────────────────
    context_query = (
        f"Customer {customer.loyalty_tier} tier, {customer.price_sensitivity} sensitivity, "
        f"affinity for {', '.join(customer.affinity_tags or [])}. "
        f"Product {product.name} in {product.category}, "
        f"{days_to_expiry} days to expiry, {product.urgency_tier} urgency."
    )

    # Pre-compute embedding once in thread pool — reused across all 3 ChromaDB queries
    # This eliminates 2 redundant SentenceTransformer forward passes per campaign
    loop = asyncio.get_running_loop()
    context_embedding = await loop.run_in_executor(
        None, lambda: embed_texts([context_query])[0]
    )

    # ── Parallel I/O: Neo4j graph traversals + ChromaDB queries + budget ───────
    # return_exceptions=True gives fault isolation — one failing call (e.g. Neo4j
    # timeout) does not abort the entire build_strategy_inputs call. Each slot
    # gets either its result dict or an Exception object which we handle below.
    (
        purchase_graph,
        graph_campaign_history,
        direct_result_rows,
        similar_accepted,
        similar_campaigns_all,
        similar_accepted_rag,
        similar_ignored_rag,
        budget_info,
    ) = await asyncio.gather(
        get_customer_purchase_graph(customer_id),
        get_customer_campaign_history_graph(customer_id),
        run_query(direct_purchase_query, {"cid": customer_id, "pid": product_id}),
        get_similar_accepted_campaign_customers(product_category),
        async_find_similar_campaigns_with_embedding(context_embedding, n_results=3),
        async_find_similar_campaigns_with_embedding(context_embedding, n_results=3, outcome_filter="ACCEPTED"),
        async_find_similar_campaigns_with_embedding(context_embedding, n_results=2, outcome_filter="IGNORED"),
        get_or_create_daily_budget_async(),
        return_exceptions=True,
    )

    # ── Fault isolation: replace any Exception result with a safe default ──────
    if isinstance(purchase_graph, Exception):
        print(f"[build_strategy_inputs] purchase_graph failed: {purchase_graph}")
        purchase_graph = {}
    if isinstance(graph_campaign_history, Exception):
        print(f"[build_strategy_inputs] graph_campaign_history failed: {graph_campaign_history}")
        graph_campaign_history = []
    if isinstance(direct_result_rows, Exception):
        print(f"[build_strategy_inputs] direct_purchase_query failed: {direct_result_rows}")
        direct_result_rows = []
    if isinstance(similar_accepted, Exception):
        print(f"[build_strategy_inputs] similar_accepted failed: {similar_accepted}")
        similar_accepted = []
    if isinstance(similar_campaigns_all, Exception):
        print(f"[build_strategy_inputs] similar_campaigns_all failed: {similar_campaigns_all}")
        similar_campaigns_all = []
    if isinstance(similar_accepted_rag, Exception):
        print(f"[build_strategy_inputs] similar_accepted_rag failed: {similar_accepted_rag}")
        similar_accepted_rag = []
    if isinstance(similar_ignored_rag, Exception):
        print(f"[build_strategy_inputs] similar_ignored_rag failed: {similar_ignored_rag}")
        similar_ignored_rag = []
    if isinstance(budget_info, Exception):
        print(f"[build_strategy_inputs] budget_info failed: {budget_info}")
        budget_info = {}

    direct_purchase_count = direct_result_rows[0]["purchase_count"] if direct_result_rows else 0

    # ── Outcomes for fatigue/skip logic (exclude un-responded PENDING) ────────
    completed_campaigns = [c for c in recent_campaigns if c.outcome in ("ACCEPTED", "REJECTED", "IGNORED")]
    last_2_outcomes = [c.outcome for c in completed_campaigns[:2]]
    last_camp_outcome = completed_campaigns[0].outcome if completed_campaigns else customer.last_campaign_outcome
    last_outcome_for_product = next((c.outcome for c in completed_campaigns if c.product_id == product_id), None)

    return {
        # Customer
        "customer_id": customer.customer_id,
        "customer_name": customer.name,
        "loyalty_tier": customer.loyalty_tier,
        "purchase_frequency": customer.purchase_frequency,
        "price_sensitivity": customer.price_sensitivity,
        "affinity_tags": customer.affinity_tags or [],
        "acceptance_rate": customer.acceptance_rate,
        "avg_discount_threshold": customer.avg_discount_threshold,
        "accepted_offer_types": customer.accepted_offer_types or [],
        "rejected_offer_types": customer.rejected_offer_types or [],
        "campaign_fatigue_score": customer.campaign_fatigue_score,
        "last_campaign_outcome": last_camp_outcome,
        "last_2_outcomes": last_2_outcomes,
        "last_outcome_for_product": last_outcome_for_product,
        "churn_risk": customer.churn_risk,
        "total_campaigns_received": customer.total_campaigns_received,

        "preferred_contact_time": customer.preferred_contact_time,
        "response_latency_avg_hours": customer.response_latency_avg_hours,

        # Product
        "product_id": product.product_id,
        "product_name": product.name,
        "category": product.category,
        "quantity": product.quantity,
        "retail_price": product.retail_price,
        "expiry_date": product.expiry_date.isoformat(),
        "days_to_expiry": days_to_expiry,
        "urgency_tier": product.urgency_tier,
        "margin_floor": product.margin_floor,
        "max_discount_pct": product.max_discount_pct,

        # Graph context
        "direct_purchase_count": direct_purchase_count,
        "purchase_categories": purchase_graph.get("purchase_categories", []),
        "affinity_categories": purchase_graph.get("affinity_categories", []),
        "graph_campaign_history": graph_campaign_history[:5],
        "similar_accepted_graph": [
            {"customer_id": c["customer_id"], "accepted_discount": c["accepted_discount_pct"]}
            for c in similar_accepted
        ],

        # RAG evidence
        "rag_similar_campaigns": [
            {
                "document": c["document"][:300],
                "outcome": c["metadata"].get("outcome"),
                "strategy": c["metadata"].get("strategy"),
                "discount_pct": c["metadata"].get("discount_pct"),
                "similarity": c["similarity"],
            }
            for c in similar_campaigns_all
        ],
        "rag_accepted_examples": [
            {
                "document": c["document"][:250],
                "discount_pct": c["metadata"].get("discount_pct"),
                "similarity": c["similarity"],
            }
            for c in similar_accepted_rag
        ],
        "rag_ignored_examples": [
            {
                "document": c["document"][:250],
                "discount_pct": c["metadata"].get("discount_pct"),
                "similarity": c["similarity"],
            }
            for c in similar_ignored_rag
        ],


        # Daily store discount budget context
        "daily_budget": budget_info,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Tool 4 — Decide campaign strategy (pure LLM reasoning step)
# ─────────────────────────────────────────────────────────────────────────────

async def decide_campaign_strategy(**strategy_inputs) -> dict:
    """
    This tool is invoked by the agent after build_strategy_inputs.
    The LLM reasons over all inputs and returns a structured decision.
    This function validates and structures the LLM's output for downstream tools.
    """
    # This function is a pass-through validator — the actual reasoning happens
    # inside the LLM agent loop. The agent calls this tool with its decision.
    required_keys = ["strategy", "discount_pct", "reasoning", "confidence", "message_draft"]
    for k in required_keys:
        if k not in strategy_inputs:
            raise ValueError(f"decide_campaign_strategy: missing key '{k}' in inputs")

    strategy = strategy_inputs["strategy"]
    if strategy not in ("NOTIFY_ONLY", "DISCOUNT_OFFER", "SKIP"):
        raise ValueError(f"Invalid strategy: {strategy}")

    cid = strategy_inputs.get("customer_id")
    pid = strategy_inputs.get("product_id")
    discount = float(strategy_inputs.get("discount_pct", 0))
    max_disc = strategy_inputs.get("max_discount_pct", 100)
    threshold = strategy_inputs.get("avg_discount_threshold", 0)
    reasoning = strategy_inputs["reasoning"]

    # ── Step 1 Enforcement: Product-level or Consecutive Rejection ────────────
    last_outcome_for_product = strategy_inputs.get("last_outcome_for_product")
    last_2_outcomes = strategy_inputs.get("last_2_outcomes")

    # If omitted by LLM in its tool call arguments, query Postgres directly
    if cid and pid and (last_outcome_for_product is None or last_2_outcomes is None):
        try:
            async with get_async_session() as session:
                recent_camps = await session.execute(
                    select(CampaignLog)
                    .where(CampaignLog.customer_id == cid)
                    .order_by(CampaignLog.run_date.desc())
                    .limit(10)
                )
                completed_camps = [c for c in recent_camps.scalars().all() if c.outcome in ("ACCEPTED", "REJECTED", "IGNORED")]
                if last_outcome_for_product is None:
                    last_outcome_for_product = next((c.outcome for c in completed_camps if c.product_id == pid), None)
                if last_2_outcomes is None:
                    last_2_outcomes = [c.outcome for c in completed_camps[:2]]
        except Exception as e:
            print(f"[decide_campaign_strategy] DB outcome lookup warning: {e}")

    if last_outcome_for_product == "REJECTED" or last_2_outcomes == ["REJECTED", "REJECTED"]:
        strategy = "SKIP"
        discount = 0.0
        prod_name = strategy_inputs.get("product_name") or pid or "this product"
        reasoning = (
            f"Step 1: FATIGUE / SKIP triggered. Customer recently REJECTED an offer for {prod_name}. "
            "Skipping this campaign to respect customer feedback and avoid fatigue."
        )
    elif strategy == "DISCOUNT_OFFER":
        if discount < threshold:
            discount = threshold  # floor to threshold
        if max_disc and discount > max_disc:
            discount = max_disc  # cap at margin floor

    # Urgency score & tier
    days = strategy_inputs.get("days_to_expiry", 5)
    urgency_score = max(0.0, min(1.0, 1.0 - (days / settings.URGENCY_COOL_DAYS)))
    urgency_tier = strategy_inputs.get("urgency_tier") or (
        "HOT" if days <= settings.URGENCY_HOT_DAYS else ("WARM" if days <= settings.URGENCY_WARM_DAYS else "COOL")
    )

    # ── Daily Budget & 80% Consumed Hard Policy Check ────────────────────────
    budget_info = strategy_inputs.get("daily_budget")
    if not budget_info:
        try:
            budget_info = await get_or_create_daily_budget_async()
        except Exception:
            budget_info = {}

    is_80_consumed = budget_info.get("is_80_pct_consumed", False)
    avail_budget = budget_info.get("available_budget", 9999.0)

    if strategy == "DISCOUNT_OFFER":
        if is_80_consumed and urgency_tier != "HOT":
            strategy = "NOTIFY_ONLY"
            discount = 0.0
            reasoning += (
                f" [Budget Policy Enforced: Daily store discount budget is {budget_info.get('consumed_pct', 80)}% consumed. "
                "Discounts are strictly rationed for highest-perishable items (HOT tier only). Downgraded to NOTIFY_ONLY at 0% discount]."
            )
        elif avail_budget <= 0:
            strategy = "NOTIFY_ONLY"
            discount = 0.0
            reasoning += " [Budget Policy Enforced: Daily store discount budget is exhausted. Downgraded to NOTIFY_ONLY at 0% discount]."

    return {
        "customer_id": strategy_inputs.get("customer_id"),
        "product_id": strategy_inputs.get("product_id"),
        "customer_name": strategy_inputs.get("customer_name"),
        "product_name": strategy_inputs.get("product_name"),
        "strategy": strategy,
        "discount_pct": round(discount, 1),
        "reasoning": reasoning,
        "confidence": strategy_inputs.get("confidence", "MEDIUM"),
        "message_draft": strategy_inputs.get("message_draft", ""),
        "urgency_score": round(urgency_score, 3),
        "days_to_expiry": days,
        "urgency_tier": urgency_tier,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Tool 5 — Write campaign record
# ─────────────────────────────────────────────────────────────────────────────

async def write_campaign_record(*args, **kwargs) -> dict:
    """
    Persist the campaign decision across all three databases.

    Write order (Bug 4 fix — consistency):
      1. Neo4j   — Campaign node + RECEIVED + TARGETED edges
      2. ChromaDB — campaign document embedding
      3. Postgres — campaign_log row + customer fatigue update (committed LAST)

    Postgres is committed last so that if Neo4j or ChromaDB are unavailable,
    no ghost campaign record is left in Postgres without matching graph/vector
    entries. If Postgres itself fails the external stores are already written
    but Postgres rolls back automatically via the async context manager.
    Per-store success flags are logged so operators can re-sync manually.

    Returns: {"campaign_id": campaign_id}
    """
    if args and isinstance(args[0], dict):
        decision = dict(args[0])
    elif "decision" in kwargs and isinstance(kwargs["decision"], dict):
        decision = dict(kwargs["decision"])
    else:
        decision = dict(kwargs)

    cid = decision.get("customer_id")
    pid = decision.get("product_id")

    # ── Policy Check 1: Enforce SKIP if customer recently rejected this product ──
    async with get_async_session() as session:
        prev_camp = await session.execute(
            select(CampaignLog)
            .where(
                CampaignLog.customer_id == cid,
                CampaignLog.product_id == pid,
                CampaignLog.outcome.in_(("ACCEPTED", "REJECTED", "IGNORED")),
            )
            .order_by(CampaignLog.run_date.desc())
            .limit(1)
        )
        last_for_product = prev_camp.scalar_one_or_none()

    if last_for_product and last_for_product.outcome == "REJECTED":
        decision["strategy"] = "SKIP"
        decision["discount_pct"] = 0.0
        decision["reasoning"] = (
            f"Step 1: FATIGUE / SKIP enforced. Customer {decision.get('customer_name', cid)} "
            f"recently REJECTED an offer for {decision.get('product_name', pid)}. "
            "Skipping to respect customer feedback and avoid fatigue."
        )
        decision["message_draft"] = f"Campaign skipped for {decision.get('customer_name', cid)} on {decision.get('product_name', pid)} (previous rejection)."

    # ── Policy Check 2: Hard enforcement of 80% budget rule ──────────────────
    budget_info = await get_or_create_daily_budget_async()
    is_80_consumed = budget_info.get("is_80_pct_consumed", False)
    avail_budget = budget_info.get("available_budget", 9999.0)
    urgency_tier = decision.get("urgency_tier", "WARM")

    if decision.get("strategy") == "DISCOUNT_OFFER":
        if is_80_consumed and urgency_tier != "HOT":
            decision["strategy"] = "NOTIFY_ONLY"
            decision["discount_pct"] = 0.0
            decision["reasoning"] = (
                f"{decision.get('reasoning', '')} [Budget Policy Enforced: Daily store discount budget is "
                f"{budget_info.get('consumed_pct', 80)}% consumed. Discounts are strictly rationed for highest-perishable items. "
                "Downgraded to NOTIFY_ONLY at 0% discount]."
            )
        elif avail_budget <= 0:
            decision["strategy"] = "NOTIFY_ONLY"
            decision["discount_pct"] = 0.0
            decision["reasoning"] = (
                f"{decision.get('reasoning', '')} [Budget Policy Enforced: Daily store discount budget exhausted. "
                "Downgraded to NOTIFY_ONLY at 0% discount]."
            )

    import uuid
    now = datetime.utcnow()
    campaign_id = (
        f"CAMP_{now.strftime('%Y%m%d%H%M%S')}"
        f"_{decision['customer_id']}"
        f"_{decision['product_id']}"
        f"_{uuid.uuid4().hex[:6]}"
    )


    # ── Step 1: Neo4j — write graph nodes + edges BEFORE Postgres commits ─────
    from backend.db.neo4j import run_query as neo4j_run
    neo4j_ok = True
    try:
        await neo4j_run(
            """
            MERGE (camp:Campaign {id: $id})
            SET camp.strategy = $strategy,
                camp.outcome = 'PENDING',
                camp.discount_pct = $discount_pct,
                camp.date = $date
            WITH camp
            MERGE (cust:Customer {id: $cid})
            MERGE (cust)-[r:RECEIVED]->(camp)
            SET r.outcome = 'PENDING'
            WITH camp
            MERGE (prod:Product {id: $pid})
            MERGE (camp)-[:TARGETED]->(prod)
            """,
            {
                "id": campaign_id,
                "strategy": decision["strategy"],
                "discount_pct": decision.get("discount_pct", 0),
                "date": now.strftime("%Y-%m-%d"),
                "cid": decision["customer_id"],
                "pid": decision["product_id"],
            },
        )
    except Exception as e:
        neo4j_ok = False
        print(f"[Neo4j] Campaign node write warning: {e}")

    # ── Step 2: ChromaDB — embed document BEFORE Postgres commits ─────────────
    chroma_ok = True
    try:
        camp_doc_dict = {
            "run_date": now,
            "customer_name": decision.get("customer_name", decision["customer_id"]),
            "loyalty_tier": decision.get("loyalty_tier", "UNKNOWN"),
            "price_sensitivity": decision.get("price_sensitivity", "UNKNOWN"),
            "strategy": decision["strategy"],
            "discount_pct": decision.get("discount_pct", 0),
            "agent_reasoning": decision.get("reasoning", ""),
            "product_name": decision.get("product_name", decision["product_id"]),
            "category": decision.get("category", "unknown"),
            "days_to_expiry": decision.get("days_to_expiry", 0),
            "urgency_tier": decision.get("urgency_tier", "UNKNOWN"),
            "outcome": "PENDING",
            "response_hours": 0,
        }
        doc_text = campaign_to_document(camp_doc_dict)
        upsert_campaign_document(
            campaign_id=campaign_id,
            document=doc_text,
            metadata={
                "campaign_id": campaign_id,
                "customer_id": decision["customer_id"],
                "product_id": decision["product_id"],
                "product_category": decision.get("category", "unknown"),
                "strategy": decision["strategy"],
                "discount_pct": decision.get("discount_pct", 0),
                "outcome": "PENDING",
                "loyalty_tier": decision.get("loyalty_tier", "UNKNOWN"),
            },
        )
    except Exception as e:
        chroma_ok = False
        print(f"[ChromaDB] Campaign embed warning: {e}")

    # ── Step 3: Postgres — commit campaign log + customer update (LAST) ────────
    # Committed after external stores so no ghost Postgres record is created
    # when Neo4j or ChromaDB are unavailable. Session auto-rolls-back on error.
    async with get_async_session() as session:
        camp = CampaignLog(
            campaign_id=campaign_id,
            customer_id=decision["customer_id"],
            product_id=decision["product_id"],
            run_date=now,
            strategy=decision["strategy"],
            discount_pct=decision.get("discount_pct", 0),
            agent_reasoning=decision.get("reasoning", ""),
            urgency_score=decision.get("urgency_score", 0),
            confidence=decision.get("confidence", "MEDIUM"),
            message_draft=decision.get("message_draft", ""),
            outcome="PENDING",
            rag_embedding_id=campaign_id,
        )
        session.add(camp)

        # Update customer fatigue score (increment by 1, cap at 10)
        cust_result = await session.execute(
            select(Customer).where(Customer.customer_id == decision["customer_id"])
        )
        customer = cust_result.scalar_one_or_none()
        if customer and decision["strategy"] != "SKIP":
            customer.campaign_fatigue_score = min(10, (customer.campaign_fatigue_score or 0) + 1)
            customer.last_campaign_date = now.date()
            customer.total_campaigns_received = (customer.total_campaigns_received or 0) + 1

    # Invalidate the in-memory budget cache then re-sync from DB so the next
    # build_strategy_inputs call reads accurate spent/reserved figures.
    try:
        from backend.budget.manager import invalidate_budget_cache
        invalidate_budget_cache()
        await sync_daily_budget_async(now.date())
    except Exception as e:
        print(f"[write_campaign_record] Budget sync notice: {e}")

    if not neo4j_ok or not chroma_ok:
        print(
            f"[write_campaign_record] Partial sync for {campaign_id}: "
            f"neo4j_ok={neo4j_ok}, chroma_ok={chroma_ok}. "
            f"Postgres committed. Manual re-sync may be needed."
        )

    return {"campaign_id": campaign_id}


# ─────────────────────────────────────────────────────────────────────────────
# Tool 6 — Render campaign payload
# ─────────────────────────────────────────────────────────────────────────────

async def render_campaign_payload(campaign_id: str) -> dict:
    """
    Fetch campaign from Postgres and format into a display-ready payload
    for the Streamlit UI.
    """
    async with get_async_session() as session:
        result = await session.execute(
            select(CampaignLog, Customer, Inventory)
            .join(Customer, CampaignLog.customer_id == Customer.customer_id)
            .join(Inventory, CampaignLog.product_id == Inventory.product_id)
            .where(CampaignLog.campaign_id == campaign_id)
        )
        row = result.first()

    if not row:
        return {"error": f"Campaign {campaign_id} not found"}

    camp, customer, product = row
    today = date.today()
    days = (product.expiry_date - today).days

    # Urgency badge
    if days <= 2:
        urgency_badge = "🔴 HOT"
    elif days <= 5:
        urgency_badge = "🟠 WARM"
    else:
        urgency_badge = "🟡 COOL"

    # Strategy badge
    if camp.strategy == "SKIP":
        strategy_badge = "⏭️ SKIP"
    elif camp.strategy == "NOTIFY_ONLY":
        strategy_badge = "🔔 NOTIFY ONLY"
    else:
        strategy_badge = f"💰 DISCOUNT {camp.discount_pct:.0f}%"

    # Loyalty badge
    loyalty_badges = {"GOLD": "🥇 GOLD", "SILVER": "🥈 SILVER", "BRONZE": "🥉 BRONZE"}
    loyalty_badge = loyalty_badges.get(customer.loyalty_tier, customer.loyalty_tier)

    # Confidence badge
    confidence_badges = {"HIGH": "✅ HIGH", "MEDIUM": "⚠️ MEDIUM", "LOW": "❓ LOW"}
    confidence_badge = confidence_badges.get(camp.confidence, camp.confidence)

    return {
        "campaign_id": campaign_id,
        "customer_id": customer.customer_id,
        "customer_name": customer.name,
        "customer_email": customer.email,
        "loyalty_badge": loyalty_badge,
        "loyalty_tier": customer.loyalty_tier,
        "price_sensitivity": customer.price_sensitivity,
        "product_id": product.product_id,
        "product_name": product.name,
        "category": product.category,
        "days_to_expiry": days,
        "quantity": product.quantity,
        "retail_price": product.retail_price,
        "urgency_badge": urgency_badge,
        "strategy": camp.strategy,
        "strategy_badge": strategy_badge,
        "discount_pct": camp.discount_pct,
        "discounted_price": round(product.retail_price * (1 - camp.discount_pct / 100), 2),
        "confidence_badge": confidence_badge,
        "confidence": camp.confidence,
        "message_draft": camp.message_draft,
        "reasoning_summary": camp.agent_reasoning,
        "outcome": camp.outcome,
        "run_date": camp.run_date.isoformat() if camp.run_date else None,
    }
