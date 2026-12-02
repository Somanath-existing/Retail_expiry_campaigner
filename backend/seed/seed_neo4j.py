"""
Seed Neo4j graph from the Postgres seed data.
Creates nodes and relationships for customer-product affinity traversal.
"""
import asyncio
from backend.db.neo4j import get_driver, create_constraints
from backend.seed.seed_postgres import CUSTOMERS, PRODUCTS, PURCHASE_HISTORY, PAST_CAMPAIGNS


async def clear_graph():
    driver = get_driver()
    async with driver.session(database="neo4j") as session:
        await session.run("MATCH (n) DETACH DELETE n")
    print("[Neo4j] Graph cleared")


async def seed_customers(session):
    for c in CUSTOMERS:
        await session.run(
            """
            MERGE (cust:Customer {id: $id})
            SET cust.name = $name,
                cust.loyalty_tier = $loyalty_tier,
                cust.purchase_frequency = $purchase_frequency,
                cust.price_sensitivity = $price_sensitivity,
                cust.acceptance_rate = $acceptance_rate,
                cust.campaign_fatigue_score = $campaign_fatigue_score,
                cust.churn_risk = $churn_risk
            """,
            {
                "id": c["customer_id"],
                "name": c["name"],
                "loyalty_tier": c["loyalty_tier"],
                "purchase_frequency": c["purchase_frequency"],
                "price_sensitivity": c["price_sensitivity"],
                "acceptance_rate": c["acceptance_rate"],
                "campaign_fatigue_score": c["campaign_fatigue_score"],
                "churn_risk": c["churn_risk"],
            },
        )
    print(f"[Neo4j] Created {len(CUSTOMERS)} Customer nodes")


async def seed_products(session):
    for p in PRODUCTS:
        await session.run(
            """
            MERGE (prod:Product {id: $id})
            SET prod.name = $name,
                prod.category = $category,
                prod.urgency_tier = $urgency_tier,
                prod.days_to_expiry = $days_to_expiry,
                prod.retail_price = $retail_price,
                prod.max_discount_pct = $max_discount_pct
            """,
            {
                "id": p["product_id"],
                "name": p["name"],
                "category": p["category"],
                "urgency_tier": p["urgency_tier"],
                "days_to_expiry": (p["expiry_date"] - __import__("datetime").date.today()).days,
                "retail_price": p["retail_price"],
                "max_discount_pct": p["max_discount_pct"],
            },
        )
    print(f"[Neo4j] Created {len(PRODUCTS)} Product nodes")


async def seed_categories(session):
    categories = list({p["category"] for p in PRODUCTS})
    for cat in categories:
        await session.run(
            "MERGE (c:Category {name: $name})",
            {"name": cat},
        )
    # Product → Category relationships
    for p in PRODUCTS:
        await session.run(
            """
            MATCH (prod:Product {id: $pid})
            MATCH (cat:Category {name: $cat})
            MERGE (prod)-[:BELONGS_TO]->(cat)
            """,
            {"pid": p["product_id"], "cat": p["category"]},
        )
    print(f"[Neo4j] Created {len(categories)} Category nodes + BELONGS_TO edges")


async def seed_affinity_edges(session):
    """Customer → Category AFFINITY_FOR edges from affinity_tags."""
    count = 0
    for c in CUSTOMERS:
        for tag in c["affinity_tags"]:
            # Only link to categories that exist (matching product categories)
            await session.run(
                """
                MATCH (cust:Customer {id: $cid})
                MATCH (cat:Category {name: $cat})
                MERGE (cust)-[r:AFFINITY_FOR]->(cat)
                SET r.weight = $weight
                """,
                {
                    "cid": c["customer_id"],
                    "cat": tag,
                    "weight": round(c["purchase_frequency"] / 10.0, 2),
                },
            )
            count += 1
    print(f"[Neo4j] Created {count} AFFINITY_FOR edges")


async def seed_purchase_edges(session):
    """Customer → Product PURCHASED edges."""
    for ph in PURCHASE_HISTORY:
        await session.run(
            """
            MATCH (cust:Customer {id: $cid})
            MATCH (prod:Product {id: $pid})
            MERGE (cust)-[r:PURCHASED {date: $date}]->(prod)
            SET r.price_paid = $price_paid,
                r.quantity = $quantity
            """,
            {
                "cid": ph["customer_id"],
                "pid": ph["product_id"],
                "date": str(ph["purchase_date"]),
                "price_paid": ph["price_paid"],
                "quantity": ph["quantity"],
            },
        )
    print(f"[Neo4j] Created {len(PURCHASE_HISTORY)} PURCHASED edges")


async def seed_campaign_nodes(session):
    """Campaign nodes + RECEIVED / TARGETED edges."""
    campaigns_to_seed = []
    try:
        from backend.db.postgres import get_sync_session
        from backend.db.models import CampaignLog
        with get_sync_session() as pg_sess:
            rows = pg_sess.query(CampaignLog).all()
            for r in rows:
                campaigns_to_seed.append({
                    "campaign_id": r.campaign_id,
                    "customer_id": r.customer_id,
                    "product_id": r.product_id,
                    "strategy": r.strategy,
                    "outcome": r.outcome or "PENDING",
                    "discount_pct": float(r.discount_pct or 0),
                    "date": str(r.run_date.date()) if r.run_date else "2026-10-15",
                })
    except Exception as e:
        print(f"[Neo4j] Note: could not fetch from Postgres campaign_log: {e}")

    if not campaigns_to_seed:
        for camp in PAST_CAMPAIGNS:
            campaigns_to_seed.append({
                "campaign_id": camp["campaign_id"],
                "customer_id": camp["customer_id"],
                "product_id": camp["product_id"],
                "strategy": camp["strategy"],
                "outcome": camp["outcome"],
                "discount_pct": camp.get("discount_pct", 0),
                "date": str(camp["run_date"].date()),
            })

    for camp in campaigns_to_seed:
        await session.run(
            """
            MERGE (camp:Campaign {id: $id})
            SET camp.strategy = $strategy,
                camp.outcome = $outcome,
                camp.discount_pct = $discount_pct,
                camp.date = $date
            WITH camp
            MERGE (cust:Customer {id: $cid})
            MERGE (cust)-[r:RECEIVED]->(camp)
            SET r.outcome = $outcome
            WITH camp
            MERGE (prod:Product {id: $pid})
            MERGE (camp)-[:TARGETED]->(prod)
            """,
            {
                "id": camp["campaign_id"],
                "strategy": camp["strategy"],
                "outcome": camp["outcome"],
                "discount_pct": camp["discount_pct"],
                "date": camp["date"],
                "cid": camp["customer_id"],
                "pid": camp["product_id"],
            },
        )
    print(f"[Neo4j] Upserted {len(campaigns_to_seed)} Campaign nodes + edges")


async def seed_neo4j():
    """Full Neo4j seed. Safe to re-run (idempotent upsert via MERGE)."""
    print("[Neo4j] Starting graph seed...")
    await create_constraints()

    driver = get_driver()
    async with driver.session(database="neo4j") as session:
        await seed_customers(session)
        await seed_products(session)
        await seed_categories(session)
        await seed_affinity_edges(session)
        await seed_purchase_edges(session)
        await seed_campaign_nodes(session)

    print("[Neo4j] Graph seeding complete ✓")


if __name__ == "__main__":
    asyncio.run(seed_neo4j())
