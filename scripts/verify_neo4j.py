import asyncio
from backend.db.neo4j import run_query

async def check():
    total = await run_query("MATCH (c:Campaign) RETURN count(c) AS count")
    oct15 = await run_query("MATCH (c:Campaign) WHERE c.date = '2026-10-15' RETURN count(c) AS oct15_count")
    received = await run_query("MATCH (cust:Customer)-[r:RECEIVED]->(c:Campaign) RETURN count(r) AS received_edges")
    targeted = await run_query("MATCH (c:Campaign)-[r:TARGETED]->(p:Product) RETURN count(r) AS targeted_edges")
    sample = await run_query("MATCH (c:Customer)-[:RECEIVED]->(camp:Campaign)-[:TARGETED]->(p:Product) WHERE camp.date = '2026-10-15' RETURN c.name, camp.id, camp.strategy, camp.outcome, p.name LIMIT 5")
    
    print(f"Total campaigns in Neo4j: {total[0]['count']}")
    print(f"Oct 15 campaigns in Neo4j: {oct15[0]['oct15_count']}")
    print(f"RECEIVED edges: {received[0]['received_edges']}")
    print(f"TARGETED edges: {targeted[0]['targeted_edges']}")
    print("\nSample Oct 15 campaigns in Neo4j graph:")
    for s in sample:
        print(f"  {s['c.name']} -> {s['camp.strategy']} ({s['camp.outcome']}) -> {s['p.name']}")

if __name__ == "__main__":
    asyncio.run(check())
