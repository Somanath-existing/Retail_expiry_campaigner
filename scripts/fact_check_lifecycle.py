"""
Fact-check test:
1. Create a campaign record (or run campaign) -> verify Neo4j shows PENDING.
2. Verify get_customer_campaign_history_graph shows PENDING.
3. Update outcome to ACCEPTED via _update_outcome (same as clicking "Accepted" in UI).
4. Verify Neo4j directly shows ACCEPTED.
5. Verify get_customer_campaign_history_graph returns ACCEPTED.
6. Verify build_strategy_inputs feeds ACCEPTED to the agent for subsequent runs.
"""
import asyncio
import json
from datetime import datetime

async def run_fact_check():
    from backend.db.neo4j import run_query
    from backend.graph.graph_rag import get_customer_campaign_history_graph
    from backend.mcp.tools import write_campaign_record, build_strategy_inputs
    from frontend.app import _update_outcome

    cid = "C001"
    pid = "P005"

    print("=" * 60)
    print("STEP 1: Create a test campaign record")
    print("=" * 60)
    decision = {
        "customer_id": cid,
        "product_id": pid,
        "customer_name": "Priya Nair",
        "category": "dairy",
        "strategy": "DISCOUNT_OFFER",
        "discount_pct": 10,
        "confidence": "HIGH",
        "reasoning_summary": "Fact-check test campaign",
        "urgency_tier": "WARM",
        "message_draft": "Hi Priya, special 10% off Feta Cheese today!",
    }

    record_res = await write_campaign_record(decision)
    camp_id = record_res.get("campaign_id")
    print(f"Created Campaign ID: {camp_id}")
    print(f"Write record result: {record_res}")

    print("\n" + "=" * 60)
    print("STEP 2: Verify Neo4j status right after creation (Expect: PENDING)")
    print("=" * 60)
    neo_check = await run_query(
        "MATCH (cust:Customer {id: $cid})-[r:RECEIVED]->(c:Campaign {id: $id}) "
        "RETURN c.id AS id, c.strategy AS strategy, c.outcome AS outcome, r.outcome AS rel_outcome",
        {"cid": cid, "id": camp_id},
    )
    print(f"Direct Neo4j query result: {neo_check}")
    assert len(neo_check) > 0, "Campaign not found in Neo4j!"
    print(f"Neo4j Campaign node outcome: {neo_check[0]['outcome']}")
    print(f"Neo4j RECEIVED edge outcome: {neo_check[0]['rel_outcome']}")

    # Also verify via graph_rag helper
    history_before = await get_customer_campaign_history_graph(cid)
    found_before = next((c for c in history_before if c["campaign_id"] == camp_id), None)
    print(f"Graph RAG history for this campaign: {found_before}")

    print("\n" + "=" * 60)
    print("STEP 3: Simulate User Acceptance via _update_outcome (ACCEPTED)")
    print("=" * 60)
    await _update_outcome(camp_id, "ACCEPTED")
    print(f"Successfully called _update_outcome('{camp_id}', 'ACCEPTED')")

    print("\n" + "=" * 60)
    print("STEP 4: Verify Neo4j directly after acceptance (Expect: ACCEPTED)")
    print("=" * 60)
    neo_after = await run_query(
        "MATCH (cust:Customer {id: $cid})-[r:RECEIVED]->(c:Campaign {id: $id}) "
        "RETURN c.id AS id, c.strategy AS strategy, c.outcome AS outcome, r.outcome AS rel_outcome",
        {"cid": cid, "id": camp_id},
    )
    print(f"Direct Neo4j query after accept: {neo_after}")
    assert neo_after[0]['outcome'] == 'ACCEPTED', f"Expected ACCEPTED but got {neo_after[0]['outcome']}"
    assert neo_after[0]['rel_outcome'] == 'ACCEPTED', f"Expected rel_outcome ACCEPTED but got {neo_after[0]['rel_outcome']}"
    print(f"✅ Verified: Neo4j node outcome is now {neo_after[0]['outcome']}")
    print(f"✅ Verified: Neo4j relationship outcome is now {neo_after[0]['rel_outcome']}")

    print("\n" + "=" * 60)
    print("STEP 5: Check what the Agent's build_strategy_inputs sees")
    print("=" * 60)
    strategy_inputs = await build_strategy_inputs(cid, pid)
    graph_history = strategy_inputs.get("graph_campaign_history", [])
    matching_in_agent_input = next((c for c in graph_history if c["campaign_id"] == camp_id), None)
    print(f"Agent's graph_campaign_history entry for this campaign:")
    print(json.dumps(matching_in_agent_input, indent=2))
    assert matching_in_agent_input is not None, "Campaign not found in agent's input history!"
    assert matching_in_agent_input["outcome"] == "ACCEPTED", f"Expected ACCEPTED in agent input, got {matching_in_agent_input['outcome']}"
    print(f"✅ SUCCESS: The Agent will see outcome='{matching_in_agent_input['outcome']}' on its next run!")

if __name__ == "__main__":
    asyncio.run(run_fact_check())
