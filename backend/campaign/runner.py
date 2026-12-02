"""
Campaign Runner — orchestrates the full campaign pipeline.
Scans expiring inventory → finds relevant customers → runs agent per pair.
Supports concurrent execution with configurable parallelism.
"""
import asyncio
from typing import Callable, Optional

from backend.mcp.tools import scan_expiring_inventory, find_relevant_customers
from backend.agent.strategy_agent import run_campaign_agent


async def run_full_campaign(
    urgency_days: int = 7,
    max_customers_per_product: int = 5,
    stream_callback: Optional[Callable[[str, str, str], None]] = None,
    concurrency: int = 2,
) -> list[dict]:
    """
    Orchestrate full campaign run across all expiring products and matched customers.

    Args:
        urgency_days: only process products expiring within this many days
        max_customers_per_product: cap customers per product to prevent spam
        stream_callback: fn(customer_id, product_id, text) — for live UI streaming
        concurrency: max simultaneous agent runs (rate-limit protection)

    Returns:
        List of campaign payload dicts
    """
    results = []
    errors = []

    # ── Step 1: Scan expiring inventory ───────────────────────────────────────
    expiring_products = await scan_expiring_inventory(urgency_days)
    if not expiring_products:
        return []

    # ── Step 2: Find relevant customers for all products in parallel ─────────
    async def safe_find_customers(product: dict) -> tuple[dict, list]:
        try:
            customers = await find_relevant_customers(product["product_id"])
            return product, customers
        except Exception as e:
            print(f"[Runner] Error finding customers for {product['product_id']}: {e}")
            return product, []

    customer_results = await asyncio.gather(
        *[safe_find_customers(p) for p in expiring_products]
    )

    # Build work items
    work_items = []
    for product, relevant_customers in customer_results:
        top_customers = relevant_customers[:max_customers_per_product]
        for customer in top_customers:
            work_items.append((customer["customer_id"], product["product_id"]))

    if not work_items:
        return []

    # ── Step 3: Run agents with semaphore (concurrency control) ───────────────
    semaphore = asyncio.Semaphore(concurrency)

    async def run_one(customer_id: str, product_id: str) -> dict | None:
        async with semaphore:
            def _cb(text: str):
                if stream_callback:
                    stream_callback(customer_id, product_id, text)

            try:
                payload = await run_campaign_agent(
                    customer_id=customer_id,
                    product_id=product_id,
                    stream_callback=_cb,
                )
                await asyncio.sleep(1.0)  # pacing: respect Groq/Gemini rolling rate limits
                return payload
            except Exception as e:
                import traceback
                err = {
                    "customer_id": customer_id,
                    "product_id": product_id,
                    "error": str(e),
                    "strategy": "ERROR",
                }
                errors.append(err)
                if stream_callback:
                    stream_callback(customer_id, product_id, f"❌ Error: {e}\n")
                return err

    # Execute all work items concurrently (within semaphore limit)
    tasks = [run_one(cid, pid) for cid, pid in work_items]
    raw_results = await asyncio.gather(*tasks, return_exceptions=False)

    results = [r for r in raw_results if r is not None]

    return results


async def run_single_campaign(
    customer_id: str,
    product_id: str,
    stream_callback: Optional[Callable[[str], None]] = None,
) -> dict:
    """Run campaign agent for a single customer-product pair."""
    return await run_campaign_agent(
        customer_id=customer_id,
        product_id=product_id,
        stream_callback=stream_callback,
    )


async def get_campaign_summary(results: list[dict]) -> dict:
    """
    Summarise a campaign run result set.
    Returns: counts by strategy, avg discount, confidence distribution.
    """
    if not results:
        return {}

    strategy_counts = {"NOTIFY_ONLY": 0, "DISCOUNT_OFFER": 0, "SKIP": 0, "ERROR": 0, "UNKNOWN": 0}
    confidence_counts = {"HIGH": 0, "MEDIUM": 0, "LOW": 0}
    discounts = []

    for r in results:
        s = r.get("strategy", "UNKNOWN")
        strategy_counts[s] = strategy_counts.get(s, 0) + 1

        c = r.get("confidence", "")
        if c in confidence_counts:
            confidence_counts[c] += 1

        if r.get("discount_pct", 0) > 0:
            discounts.append(r["discount_pct"])

    return {
        "total_campaigns": len(results),
        "strategy_breakdown": strategy_counts,
        "confidence_breakdown": confidence_counts,
        "avg_discount_pct": round(sum(discounts) / len(discounts), 1) if discounts else 0,
        "max_discount_pct": max(discounts) if discounts else 0,
        "total_errors": len([r for r in results if r.get("error")]),
    }
