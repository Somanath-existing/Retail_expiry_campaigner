"""
Neo4j async driver wrapper.
Provides a singleton driver + helper for running Cypher queries.
"""
import asyncio
from neo4j import AsyncGraphDatabase, AsyncDriver
from neo4j.exceptions import ServiceUnavailable

from backend.config import settings

_driver: AsyncDriver | None = None
_driver_loop: asyncio.AbstractEventLoop | None = None


def get_driver() -> AsyncDriver:
    global _driver, _driver_loop
    try:
        current_loop = asyncio.get_running_loop()
    except RuntimeError:
        current_loop = None

    if _driver is None or (_driver_loop is not None and current_loop is not None and _driver_loop != current_loop):
        _driver = AsyncGraphDatabase.driver(
            settings.NEO4J_URL,
            auth=(settings.NEO4J_USER, settings.NEO4J_PASSWORD),
            max_connection_pool_size=50,
        )
        _driver_loop = current_loop
    return _driver


async def close_driver():
    global _driver
    if _driver is not None:
        await _driver.close()
        _driver = None


async def run_query(cypher: str, parameters: dict = None) -> list[dict]:
    """Execute a Cypher query and return results as list of dicts."""
    driver = get_driver()
    async with driver.session(database="neo4j") as session:
        result = await session.run(cypher, parameters or {})
        records = await result.data()
        return records


async def run_write_query(cypher: str, parameters: dict = None) -> list[dict]:
    """Execute a write Cypher query inside an explicit write transaction."""
    async def _execute(tx):
        result = await tx.run(cypher, parameters or {})
        return await result.data()

    driver = get_driver()
    async with driver.session(database="neo4j") as session:
        return await session.execute_write(_execute)


async def ping_neo4j() -> bool:
    """Health check."""
    try:
        results = await run_query("RETURN 1 AS ok")
        return results[0]["ok"] == 1
    except Exception as e:
        print(f"[Neo4j] ping failed: {e}")
        return False


async def create_constraints():
    """Create uniqueness constraints for nodes."""
    constraints = [
        "CREATE CONSTRAINT customer_id IF NOT EXISTS FOR (c:Customer) REQUIRE c.id IS UNIQUE",
        "CREATE CONSTRAINT product_id IF NOT EXISTS FOR (p:Product) REQUIRE p.id IS UNIQUE",
        "CREATE CONSTRAINT category_name IF NOT EXISTS FOR (cat:Category) REQUIRE cat.name IS UNIQUE",
        "CREATE CONSTRAINT campaign_id IF NOT EXISTS FOR (camp:Campaign) REQUIRE camp.id IS UNIQUE",
    ]
    driver = get_driver()
    async with driver.session(database="neo4j") as session:
        for cypher in constraints:
            try:
                await session.run(cypher)
            except Exception as e:
                print(f"[Neo4j] constraint warning (may already exist): {e}")
