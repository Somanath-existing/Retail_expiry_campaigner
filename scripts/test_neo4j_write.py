"""Diagnostic: test Neo4j write from a background thread loop (same as Streamlit does)."""
import asyncio
import threading
import traceback
from concurrent.futures import Future


async def _do_write():
    from backend.db.neo4j import run_query

    # Step 1: plain write
    try:
        await run_query(
            "MERGE (camp:Campaign {id: $id}) SET camp.strategy = $strategy, "
            "camp.outcome = $outcome, camp.discount_pct = $disc, camp.date = $date",
            {"id": "TEST_CAMP_DIAG", "strategy": "NOTIFY_ONLY",
             "outcome": "PENDING", "disc": 0, "date": "2026-10-15"},
        )
        print("[OK] Campaign MERGE succeeded")
    except Exception:
        print("[FAIL] Campaign MERGE:")
        traceback.print_exc()
        return

    # Step 2: verify read-back
    try:
        r = await run_query(
            "MATCH (c:Campaign {id: $id}) RETURN c.id AS cid",
            {"id": "TEST_CAMP_DIAG"},
        )
        print("[OK] Read-back:", r)
    except Exception:
        print("[FAIL] Read-back:")
        traceback.print_exc()


def _run_in_background():
    """Simulate exactly how Streamlit's background loop calls Neo4j."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    result_future: Future = Future()

    async def runner():
        try:
            await _do_write()
            result_future.set_result("done")
        except Exception as e:
            result_future.set_exception(e)

    loop.run_until_complete(runner())
    return result_future.result()


if __name__ == "__main__":
    print("=== Test 1: direct asyncio.run ===")
    asyncio.run(_do_write())

    print("\n=== Test 2: background thread loop (simulates Streamlit) ===")
    t = threading.Thread(target=_run_in_background)
    t.start()
    t.join()
