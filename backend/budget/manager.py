"""
Daily Budget Manager.
Tracks daily base budget, unspent rollover from previous days,
reserved budget for pending campaigns, realized spent budget for accepted campaigns,
and enforces the 80% consumed rationing constraint.
"""
from datetime import date, datetime, timedelta
from typing import Optional, Dict, Any
from sqlalchemy import select, func, and_, cast, Date
from sqlalchemy.orm import Session
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.postgres import get_sync_session, get_async_session
from backend.db.models import DailyBudget, CampaignLog, Inventory


DEFAULT_DAILY_BASE_BUDGET = 5000.0

# ── Per-run in-memory budget cache ───────────────────────────────────────────────
# Keyed by ISO date string (e.g. "2026-10-16").
# Invalidated by invalidate_budget_cache() each time a campaign is written,
# so the budget read on the NEXT call always reflects the latest spent/reserved.
_budget_cache: dict[str, dict] = {}


def invalidate_budget_cache() -> None:
    """Clear the in-memory budget cache. Call after any write_campaign_record commit."""
    _budget_cache.clear()


def _compute_budget_metrics(
    base: float,
    rollover: float,
    spent: float,
    reserved: float,
) -> Dict[str, Any]:
    total = max(0.0, round(base + rollover, 2))
    spent_round = max(0.0, round(spent, 2))
    reserved_round = max(0.0, round(reserved, 2))
    consumed = spent_round + reserved_round
    available = max(0.0, round(total - consumed, 2))
    consumed_pct = min(100.0, round((consumed / total) * 100, 1)) if total > 0 else 100.0
    is_80_consumed = consumed_pct >= 80.0

    return {
        "base_budget": base,
        "rollover_budget": rollover,
        "total_budget": total,
        "spent_budget": spent_round,
        "reserved_budget": reserved_round,
        "available_budget": available,
        "consumed_pct": consumed_pct,
        "is_80_pct_consumed": is_80_consumed,
        "restrict_to_highest_perishable": is_80_consumed,
        "can_offer_discount": available > 0,
    }


# ── Sync Budget Functions (UI, seed scripts) ──────────────────────────────────

def get_or_create_daily_budget_sync(
    target_date: Optional[date] = None,
    base_amount: float = DEFAULT_DAILY_BASE_BUDGET,
) -> Dict[str, Any]:
    """
    Get or create budget record for target_date.
    Automatically rolls over unspent balance from the previous day.
    Synchronizes spent & reserved discounts directly with campaign_log.
    """
    if target_date is None:
        target_date = date.today()

    with get_sync_session() as session:
        budget_row = session.execute(
            select(DailyBudget).where(DailyBudget.budget_date == target_date)
        ).scalar_one_or_none()

        if not budget_row:
            # Check for previous day's unspent budget to roll over
            prev_budget = session.execute(
                select(DailyBudget)
                .where(DailyBudget.budget_date < target_date)
                .order_by(DailyBudget.budget_date.desc())
            ).scalars().first()

            rollover = 0.0
            if prev_budget:
                prev_total = (prev_budget.base_budget or 0.0) + (prev_budget.rollover_budget or 0.0)
                prev_spent = prev_budget.spent_budget or 0.0
                rollover = max(0.0, round(prev_total - prev_spent, 2))

            budget_row = DailyBudget(
                budget_date=target_date,
                base_budget=base_amount,
                rollover_budget=rollover,
                spent_budget=0.0,
                reserved_budget=0.0,
            )
            session.add(budget_row)
            session.flush()

        # Re-sync spent and reserved with today's campaign logs
        # Discounts are calculated as: retail_price * (discount_pct / 100)
        stmt = (
            select(
                CampaignLog.outcome,
                CampaignLog.discount_pct,
                Inventory.retail_price,
            )
            .join(Inventory, CampaignLog.product_id == Inventory.product_id)
            .where(
                and_(
                    cast(CampaignLog.run_date, Date) == target_date,
                    CampaignLog.strategy == "DISCOUNT_OFFER",
                    CampaignLog.discount_pct > 0,
                )
            )
        )
        campaigns = session.execute(stmt).all()

        spent = 0.0
        reserved = 0.0
        for outcome, discount_pct, retail_price in campaigns:
            if not retail_price or not discount_pct:
                continue
            amt = (retail_price * discount_pct) / 100.0
            if outcome == "ACCEPTED":
                spent += amt
            elif outcome == "PENDING":
                reserved += amt
            # Note: REJECTED or IGNORED offers release budget (neither spent nor reserved)

        budget_row.spent_budget = round(spent, 2)
        budget_row.reserved_budget = round(reserved, 2)
        session.commit()

        metrics = _compute_budget_metrics(
            budget_row.base_budget or 0.0,
            budget_row.rollover_budget or 0.0,
            budget_row.spent_budget or 0.0,
            budget_row.reserved_budget or 0.0,
        )
        metrics["budget_date"] = target_date.isoformat()
        return metrics


def sync_daily_budget_sync(target_date: Optional[date] = None) -> Dict[str, Any]:
    return get_or_create_daily_budget_sync(target_date)


def set_daily_base_budget_sync(
    amount: float,
    target_date: Optional[date] = None,
) -> Dict[str, Any]:
    if target_date is None:
        target_date = date.today()

    with get_sync_session() as session:
        budget_row = session.execute(
            select(DailyBudget).where(DailyBudget.budget_date == target_date)
        ).scalar_one_or_none()
        if budget_row:
            budget_row.base_budget = max(0.0, round(amount, 2))
            session.commit()
    return get_or_create_daily_budget_sync(target_date)


# ── Async Budget Functions (used by agent and async tools) ─────────────────────

async def get_or_create_daily_budget_async(
    target_date: Optional[date] = None,
    base_amount: float = DEFAULT_DAILY_BASE_BUDGET,
) -> Dict[str, Any]:
    """
    Async equivalent for agent tools.
    Results are cached in _budget_cache for the duration of a campaign run
    to avoid redundant SQL aggregation joins. The cache is invalidated by
    invalidate_budget_cache() after each write_campaign_record commit.
    """
    if target_date is None:
        target_date = date.today()

    cache_key = target_date.isoformat()
    if cache_key in _budget_cache:
        return dict(_budget_cache[cache_key])  # return copy to prevent mutation

    async with get_async_session() as session:
        result = await session.execute(
            select(DailyBudget).where(DailyBudget.budget_date == target_date)
        )
        budget_row = result.scalar_one_or_none()

        if not budget_row:
            prev_result = await session.execute(
                select(DailyBudget)
                .where(DailyBudget.budget_date < target_date)
                .order_by(DailyBudget.budget_date.desc())
            )
            prev_budget = prev_result.scalars().first()

            rollover = 0.0
            if prev_budget:
                prev_total = (prev_budget.base_budget or 0.0) + (prev_budget.rollover_budget or 0.0)
                prev_spent = prev_budget.spent_budget or 0.0
                rollover = max(0.0, round(prev_total - prev_spent, 2))

            budget_row = DailyBudget(
                budget_date=target_date,
                base_budget=base_amount,
                rollover_budget=rollover,
                spent_budget=0.0,
                reserved_budget=0.0,
            )
            session.add(budget_row)
            await session.flush()

        stmt = (
            select(
                CampaignLog.outcome,
                CampaignLog.discount_pct,
                Inventory.retail_price,
            )
            .join(Inventory, CampaignLog.product_id == Inventory.product_id)
            .where(
                and_(
                    cast(CampaignLog.run_date, Date) == target_date,
                    CampaignLog.strategy == "DISCOUNT_OFFER",
                    CampaignLog.discount_pct > 0,
                )
            )
        )
        camp_result = await session.execute(stmt)
        campaigns = camp_result.all()

        spent = 0.0
        reserved = 0.0
        for outcome, discount_pct, retail_price in campaigns:
            if not retail_price or not discount_pct:
                continue
            amt = (retail_price * discount_pct) / 100.0
            if outcome == "ACCEPTED":
                spent += amt
            elif outcome == "PENDING":
                reserved += amt

        budget_row.spent_budget = round(spent, 2)
        budget_row.reserved_budget = round(reserved, 2)
        await session.commit()

        metrics = _compute_budget_metrics(
            budget_row.base_budget or 0.0,
            budget_row.rollover_budget or 0.0,
            budget_row.spent_budget or 0.0,
            budget_row.reserved_budget or 0.0,
        )
        metrics["budget_date"] = target_date.isoformat()
        _budget_cache[cache_key] = metrics
        return dict(metrics)


async def sync_daily_budget_async(target_date: Optional[date] = None) -> Dict[str, Any]:
    return await get_or_create_daily_budget_async(target_date)
