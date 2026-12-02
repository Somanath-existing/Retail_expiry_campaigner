"""
One-shot DB init script — run once on startup.
Creates tables, seeds all three databases.
Safe to re-run (idempotent).
"""
import asyncio
import sys
import os
import time

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.db.postgres import create_all_tables_sync, ping_postgres
from backend.db.neo4j import create_constraints, ping_neo4j
from backend.db.chromadb import setup_collections, ping_chromadb
from backend.seed.seed_postgres import seed_postgres
from backend.seed.seed_neo4j import seed_neo4j
from backend.seed.seed_chromadb import seed_chromadb


async def wait_for_service(name: str, check_fn, retries: int = 15, delay: float = 3.0):
    """Poll a service until it's ready."""
    for i in range(retries):
        try:
            if asyncio.iscoroutinefunction(check_fn):
                ok = await check_fn()
            else:
                ok = check_fn()
            if ok:
                print(f"[Init] {name} ready ✓")
                return True
        except Exception as e:
            print(f"[Init] {name} check: {e}")
        print(f"[Init] Waiting for {name}... ({i+1}/{retries})")
        await asyncio.sleep(delay)
    print(f"[Init] ❌ {name} not ready after {retries} retries")
    return False


async def async_init():
    print("\n" + "="*60)
    print("  Retail Expiry Campaigner — Database Init")
    print("="*60 + "\n")

    # ── Wait for services ──────────────────────────────────────────────────────
    services_ok = True
    services_ok = (await wait_for_service("Postgres", ping_postgres)) and services_ok
    services_ok = (await wait_for_service("Neo4j", ping_neo4j)) and services_ok
    services_ok = (await wait_for_service("ChromaDB", ping_chromadb)) and services_ok

    if not services_ok:
        print("[Init] ❌ Some services unavailable. Exiting.")
        sys.exit(1)

    # ── Postgres: create tables ────────────────────────────────────────────────
    print("\n[Init] Creating Postgres tables...")
    create_all_tables_sync()
    print("[Init] Tables created ✓")

    # ── Neo4j: create constraints ─────────────────────────────────────────────
    print("\n[Init] Creating Neo4j constraints...")
    await create_constraints()
    print("[Init] Constraints created ✓")

    # ── ChromaDB: setup collections ────────────────────────────────────────────
    print("\n[Init] Setting up ChromaDB collections...")
    setup_collections()

    # ── Seed all databases ─────────────────────────────────────────────────────
    print("\n[Init] Seeding Postgres...")
    seed_postgres()

    print("\n[Init] Seeding Neo4j graph...")
    await seed_neo4j()

    print("\n[Init] Seeding ChromaDB (embedding ~55 documents)...")
    seed_chromadb()

    print("\n" + "="*60)
    print("  Initialisation Complete ✓")
    print("="*60 + "\n")


if __name__ == "__main__":
    asyncio.run(async_init())
