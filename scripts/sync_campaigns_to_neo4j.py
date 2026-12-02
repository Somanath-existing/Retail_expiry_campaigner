"""
Sync all campaigns from Postgres campaign_log to Neo4j.
Ensures Neo4j graph is always consistent with Postgres.
"""
import asyncio
from backend.db.postgres import get_sync_session
from backend.db.models import CampaignLog
from backend.db.neo4j import run_query


async def sync_all_campaigns():
    with get_sync_session() as session:
        camps = session.query(CampaignLog).all()
        print(f"[Sync] Found {len(camps)} campaigns in Postgres")
        for c in camps:
            await run_query(
                """
                MERGE (camp:Campaign {id: $id})
                SET camp.strategy = $strategy,
                    camp.outcome = $outcome,
                    camp.discount_pct = $discount_pct,
                    camp.date = $date
                """,
                {
                    "id": c.campaign_id,
                    "strategy": c.strategy,
                    "outcome": c.outcome or "PENDING",
                    "discount_pct": float(c.discount_pct or 0),
                    "date": str(c.run_date.date()) if c.run_date else "2026-10-15",
                },
            )
            await run_query(
                """
                MATCH (cust:Customer {id: $cid})
                MATCH (camp:Campaign {id: $camp_id})
                MERGE (cust)-[r:RECEIVED]->(camp)
                SET r.outcome = $outcome
                """,
                {"cid": c.customer_id, "camp_id": c.campaign_id, "outcome": c.outcome or "PENDING"},
            )
            await run_query(
                """
                MATCH (camp:Campaign {id: $camp_id})
                MATCH (prod:Product {id: $pid})
                MERGE (camp)-[:TARGETED]->(prod)
                """,
                {"camp_id": c.campaign_id, "pid": c.product_id},
            )

    count = await run_query("MATCH (c:Campaign) RETURN count(c) AS total")
    print(f"[Sync] Neo4j total campaigns now: {count[0]['total']}")


if __name__ == "__main__":
    asyncio.run(sync_all_campaigns())
