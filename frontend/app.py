"""
Retail Expiry Campaigner — Streamlit UI
Three tabs: Inventory Dashboard | Run Campaign | Campaign Results

Bug fixes applied:
  Bug 1  — _update_outcome moved above all tab code (NameError fix)
  Bug 4  — Campaign card divs replaced with st.container(border=True)
  Bug 5  — _update_outcome now syncs ChromaDB + Neo4j as well as Postgres
  Bug 6  — Neo4j campaign + RECEIVED edge outcome updated on feedback
  Bug 7  — Full campaign streaming: expanders pre-created on main thread
"""
import asyncio
import sys
import os
import json
from datetime import date, datetime
from typing import Optional

import streamlit as st
import pandas as pd

# ── Path setup ────────────────────────────────────────────────────────────────
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.config import settings
from backend.db.postgres import get_async_session, get_sync_session
from backend.db.models import Inventory, CampaignLog, Customer
from backend.mcp.tools import scan_expiring_inventory, find_relevant_customers
from backend.campaign.runner import run_full_campaign, run_single_campaign, get_campaign_summary
from sqlalchemy import select, desc, update as sa_update


# ── Page config ───────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Retail Expiry Campaigner",
    page_icon="🛒",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# ── CSS ───────────────────────────────────────────────────────────────────────
st.markdown("""
<style>
    .main-header {
        background: linear-gradient(135deg, #1a1a2e 0%, #16213e 50%, #0f3460 100%);
        padding: 2rem; border-radius: 12px; margin-bottom: 1.5rem; text-align: center;
    }
    .main-header h1 { color: #e94560; margin: 0; font-size: 2.2rem; }
    .main-header p  { color: #a8b2d8; margin: 0.5rem 0 0; }

    .metric-card {
        background: #1e1e2e; border-radius: 10px; padding: 1.2rem;
        border: 1px solid #2d2d44; text-align: center;
    }
    .metric-card .value { font-size: 2.2rem; font-weight: 700; }
    .metric-card .label { color: #8892b0; font-size: 0.85rem; margin-top: 4px; }

    .badge {
        display: inline-block; padding: 3px 10px; border-radius: 20px;
        font-size: 0.78rem; font-weight: 600; margin: 2px;
    }
    .badge-hot     { background: #ff4757; color: white; }
    .badge-warm    { background: #ff6b35; color: white; }
    .badge-cool    { background: #ffd32a; color: #333; }
    .badge-gold    { background: #ffd700; color: #333; }
    .badge-silver  { background: #c0c0c0; color: #333; }
    .badge-bronze  { background: #cd7f32; color: white; }
    .badge-notify  { background: #17a2b8; color: white; }
    .badge-discount{ background: #28a745; color: white; }
    .badge-skip    { background: #6c757d; color: white; }

    .message-box {
        background: #0a3d62; border-left: 3px solid #17a2b8;
        padding: 1rem 1.2rem; border-radius: 0 8px 8px 0;
        margin-top: 0.5rem; font-style: italic; color: #d4e6f1;
    }
    .reasoning-box {
        background: #1a2a1a; border-left: 3px solid #28a745;
        padding: 0.8rem 1rem; border-radius: 0 6px 6px 0;
        font-size: 0.88rem; color: #90ee90; margin-top: 0.5rem;
    }
    .stTabs [data-baseweb="tab"] { font-size: 1rem; font-weight: 600; }
</style>
""", unsafe_allow_html=True)


# ── Async helper (Persistent background event loop) ───────────────────────────
import threading
from streamlit.runtime.scriptrunner import add_script_run_ctx


@st.cache_resource
def _get_background_loop() -> asyncio.AbstractEventLoop:
    loop = asyncio.new_event_loop()

    def _target(l):
        asyncio.set_event_loop(l)
        l.run_forever()

    t = threading.Thread(target=_target, args=(loop,), daemon=True)
    add_script_run_ctx(t)
    t.start()
    return loop


def run_async(coro, timeout: float = 300.0):
    """Run an async coroutine safely on the persistent background event loop.

    timeout: seconds to wait before raising TimeoutError (default 5 min).
    Without a timeout, a hung LLM call blocks the Streamlit main thread
    forever, causing the browser to silently close the connection.
    """
    loop = _get_background_loop()
    future = asyncio.run_coroutine_threadsafe(coro, loop)
    return future.result(timeout=timeout)


# ══════════════════════════════════════════════════════════════════════════════
# BUG 1 FIX — _update_outcome defined HERE, before any tab code uses it
# BUG 5 FIX — also updates ChromaDB outcome metadata
# BUG 6 FIX — also updates Neo4j Campaign node + RECEIVED edge
# ══════════════════════════════════════════════════════════════════════════════
async def _update_outcome(campaign_id: str, outcome: str) -> None:
    """
    Propagate a campaign outcome to all three stores:
      1. Postgres  — campaign_log row + customer stats
      2. ChromaDB  — campaign_history metadata (so future RAG pulls real outcomes)
      3. Neo4j     — Campaign node + RECEIVED edge (so social-proof queries work)
    """
    now = datetime.utcnow()

    # ── 1. Postgres ───────────────────────────────────────────────────────────
    async with get_async_session() as session:
        # Update campaign outcome
        await session.execute(
            sa_update(CampaignLog)
            .where(CampaignLog.campaign_id == campaign_id)
            .values(outcome=outcome, outcome_updated_at=now)
        )
        # Fetch the campaign to get customer_id
        camp_result = await session.execute(
            select(CampaignLog).where(CampaignLog.campaign_id == campaign_id)
        )
        camp = camp_result.scalar_one_or_none()

        if camp:
            customer_id = camp.customer_id
            cust_result = await session.execute(
                select(Customer).where(Customer.customer_id == customer_id)
            )
            customer = cust_result.scalar_one_or_none()
            if customer:
                customer.last_campaign_outcome = outcome
                customer.last_campaign_date = now.date()
                if outcome == "ACCEPTED":
                    customer.total_accepted = (customer.total_accepted or 0) + 1
                elif outcome == "IGNORED":
                    customer.total_ignored = (customer.total_ignored or 0) + 1
                elif outcome == "REJECTED":
                    customer.total_rejected = (customer.total_rejected or 0) + 1
                    customer.campaign_fatigue_score = min(
                        10, (customer.campaign_fatigue_score or 0) + 1
                    )
                total = max(customer.total_campaigns_received or 1, 1)
                customer.acceptance_rate = round(
                    (customer.total_accepted or 0) / total, 3
                )
        else:
            customer_id = None

    # ── 2. ChromaDB — update outcome in campaign_history metadata ─────────────
    try:
        from backend.rag.retriever import update_campaign_outcome
        update_campaign_outcome(campaign_id, outcome)
    except Exception as e:
        print(f"[App] ChromaDB outcome update warning: {e}")

    # ── 3. Neo4j — update Campaign node + RECEIVED edge ──────────────────────
    try:
        from backend.db.neo4j import run_query as neo4j_run
        await neo4j_run(
            """
            MATCH (camp:Campaign {id: $camp_id})
            SET camp.outcome = $outcome
            WITH camp
            OPTIONAL MATCH (cust:Customer)-[r:RECEIVED]->(camp)
            WHERE $cid IS NULL OR cust.id = $cid
            SET r.outcome = $outcome
            """,
            {"camp_id": campaign_id, "outcome": outcome, "cid": customer_id},
        )
    except Exception as e:
        print(f"[App] Neo4j outcome update warning: {e}")

    # ── 4. Daily Budget — sync spent vs reserved on outcome change ────────────
    try:
        from backend.budget.manager import sync_daily_budget_async
        await sync_daily_budget_async()
    except Exception as e:
        print(f"[App] Budget outcome sync warning: {e}")



def render_budget_panel():
    """Render store daily budget, unspent rollover, available balance, and 80% rationing alert."""
    try:
        from backend.budget.manager import get_or_create_daily_budget_sync
        b = get_or_create_daily_budget_sync()
    except Exception as e:
        st.warning(f"Could not load budget data: {e}")
        return

    with st.container(border=True):
        st.markdown("#### 💰 Daily Store Discount Budget & Rollover")
        bc1, bc2, bc3, bc4, bc5, bc6 = st.columns(6)
        with bc1:
            st.markdown(f'<div class="metric-card"><div class="value" style="color:#4a69bd">₹{b["base_budget"]:,.2f}</div><div class="label">Base Budget</div></div>', unsafe_allow_html=True)
        with bc2:
            st.markdown(f'<div class="metric-card"><div class="value" style="color:#6a89cc">+₹{b["rollover_budget"]:,.2f}</div><div class="label">Rollover</div></div>', unsafe_allow_html=True)
        with bc3:
            st.markdown(f'<div class="metric-card"><div class="value" style="color:#00b894">₹{b["total_budget"]:,.2f}</div><div class="label">Total Warchest</div></div>', unsafe_allow_html=True)
        with bc4:
            st.markdown(f'<div class="metric-card"><div class="value" style="color:#e67e22">₹{b["reserved_budget"]:,.2f}</div><div class="label">Reserved (Pending)</div></div>', unsafe_allow_html=True)
        with bc5:
            st.markdown(f'<div class="metric-card"><div class="value" style="color:#8e44ad">₹{b["spent_budget"]:,.2f}</div><div class="label">Spent (Accepted)</div></div>', unsafe_allow_html=True)
        with bc6:
            st.markdown(f'<div class="metric-card"><div class="value" style="color:#0984e3">₹{b["available_budget"]:,.2f}</div><div class="label">Available Balance</div></div>', unsafe_allow_html=True)

        cons_color = "#ff4757" if b["is_80_pct_consumed"] else "#2ed573"
        st.markdown(f'<div style="display:flex; justify-content:space-between; margin-top:6px; font-size:13px; color:#636e72;"><span>Budget Consumed: <strong style="color:{cons_color}">{b["consumed_pct"]:.1f}%</strong></span><span>Status: {"🚨 Rationing Active (HOT items only)" if b["is_80_pct_consumed"] else ("🚫 Budget Exhausted" if b["available_budget"] <= 0 else "🟢 Budget Healthy")}</span></div>', unsafe_allow_html=True)
        st.progress(min(1.0, max(0.0, b["consumed_pct"] / 100.0)))

        if b["is_80_pct_consumed"]:
            st.warning(
                "🚨 **BUDGET RESTRICTION ACTIVE (≥ 80% Consumed)**: "
                "Store discount funds are severely constrained. The AI will strictly reserve discounts for **🔴 HOT items (≤ 2 days left)**. "
                "All WARM and COOL items are downgraded to **NOTIFY_ONLY (0% discount)** to prevent margin burn!"
            )
        elif b["available_budget"] <= 0:
            st.error("🚫 **Daily discount budget is completely exhausted.** The AI will only issue NOTIFY_ONLY campaigns at 0% discount.")


# ── Header ────────────────────────────────────────────────────────────────────
st.markdown("""
<div class="main-header">
    <h1>🛒 Retail Expiry Campaigner</h1>
    <p></p>
</div>
""", unsafe_allow_html=True)

render_budget_panel()

# ── Tabs ──────────────────────────────────────────────────────────────────────
tab1, tab2, tab3 = st.tabs([
    "📦 Inventory Dashboard",
    "🤖 Run Campaign Agent",
    "📊 Campaign Results",
])


# ════════════════════════════════════════════════════════════════════════
# TAB 1 — INVENTORY DASHBOARD
# ════════════════════════════════════════════════════════════════════════
with tab1:
    st.subheader("📦 Expiring Inventory")

    col_refresh, col_threshold = st.columns([1, 2])
    with col_threshold:
        inv_threshold = st.slider(
            "Show products expiring within (days)",
            min_value=1, max_value=14, value=7, key="inv_threshold",
        )
    with col_refresh:
        refresh_inv = st.button("🔄 Refresh Inventory", use_container_width=True)

    if refresh_inv or "inventory_data" not in st.session_state:
        with st.spinner("Scanning inventory..."):
            try:
                st.session_state.inventory_data = run_async(
                    scan_expiring_inventory(inv_threshold)
                )
            except Exception as e:
                st.error(f"Could not load inventory: {e}")
                st.session_state.inventory_data = []

    inv_data = st.session_state.get("inventory_data", [])

    if inv_data:
        hot  = [p for p in inv_data if p["urgency_tier"] == "HOT"]
        warm = [p for p in inv_data if p["urgency_tier"] == "WARM"]
        cool = [p for p in inv_data if p["urgency_tier"] == "COOL"]
        at_risk_value = sum(p["retail_price"] * p["quantity"] for p in hot)

        mc1, mc2, mc3, mc4 = st.columns(4)
        with mc1:
            st.markdown(f'<div class="metric-card"><div class="value" style="color:#ff4757">{len(hot)}</div><div class="label">🔴 HOT items (≤2 days)</div></div>', unsafe_allow_html=True)
        with mc2:
            st.markdown(f'<div class="metric-card"><div class="value" style="color:#ff6b35">{len(warm)}</div><div class="label">🟠 WARM items (3-5 days)</div></div>', unsafe_allow_html=True)
        with mc3:
            st.markdown(f'<div class="metric-card"><div class="value" style="color:#ffd32a">{len(cool)}</div><div class="label">🟡 COOL items (6-7 days)</div></div>', unsafe_allow_html=True)
        with mc4:
            st.markdown(f'<div class="metric-card"><div class="value" style="color:#e94560">₹{at_risk_value:,.0f}</div><div class="label">⚠️ At-risk margin (HOT)</div></div>', unsafe_allow_html=True)

        st.markdown("---")
        urgency_filter = st.multiselect(
            "Filter by urgency tier",
            options=["HOT", "WARM", "COOL"],
            default=["HOT", "WARM", "COOL"],
        )
        filtered = [p for p in inv_data if p["urgency_tier"] in urgency_filter]

        if filtered:
            df = pd.DataFrame(filtered)
            df["urgency_display"] = df["urgency_tier"].map({"HOT": "🔴 HOT", "WARM": "🟠 WARM", "COOL": "🟡 COOL"})
            df["max_disc"]  = df["max_discount_pct"].apply(lambda x: f"{x:.1f}%")
            df["retail"]    = df["retail_price"].apply(lambda x: f"₹{x:.0f}")
            df["tags_str"]  = df["tags"].apply(lambda t: ", ".join(t) if t else "")
            display_cols = {
                "product_id": "ID", "name": "Product", "category": "Category",
                "quantity": "Stock", "retail": "Price", "days_to_expiry": "Days Left",
                "urgency_display": "Urgency", "max_disc": "Max Discount", "tags_str": "Tags",
            }
            st.dataframe(df[list(display_cols)].rename(columns=display_cols),
                         use_container_width=True, hide_index=True)
        else:
            st.info("No products match selected urgency filters.")
    else:
        st.info("No products expiring within the selected threshold.")


# ════════════════════════════════════════════════════════════════════════
# TAB 2 — RUN CAMPAIGN AGENT
# ════════════════════════════════════════════════════════════════════════
with tab2:
    st.subheader("🤖 Campaign Strategy Agent")

    run_mode = st.radio(
        "Run mode",
        ["Full Campaign (all expiring products)", "Single Pair (custom)"],
        horizontal=True,
    )

    col_a, col_b = st.columns(2)
    with col_a:
        urgency_days = st.slider("Urgency threshold (days)", 1, 7, 5)
    with col_b:
        max_customers = st.slider("Max customers per product", 1, 10, 3)

    single_customer = single_product = None
    if run_mode == "Single Pair (custom)":
        sc1, sc2 = st.columns(2)
        with sc1:
            single_customer = st.selectbox(
                "Customer ID",
                [f"C{str(i).zfill(3)}" for i in range(1, 16)],
            )
        with sc2:
            single_product = st.selectbox(
                "Product ID",
                [f"P{str(i).zfill(3)}" for i in range(1, 11)],
            )

    st.markdown("---")
    run_button = st.button("🚀 Launch Campaign Agent", type="primary", use_container_width=True)

    # Track running state across reruns
    if run_button:
        st.session_state["campaign_running"] = True
        st.session_state["campaign_results"] = []
        st.session_state["campaign_run_mode"] = run_mode
        st.session_state["campaign_urgency_days"] = urgency_days
        st.session_state["campaign_max_customers"] = max_customers
        st.session_state["campaign_single_customer"] = single_customer
        st.session_state["campaign_single_product"] = single_product

    if st.session_state.get("campaign_running"):
        _run_mode     = st.session_state.get("campaign_run_mode", run_mode)
        _urgency_days = st.session_state.get("campaign_urgency_days", urgency_days)
        _max_cust     = st.session_state.get("campaign_max_customers", max_customers)
        _single_cust  = st.session_state.get("campaign_single_customer")
        _single_prod  = st.session_state.get("campaign_single_product")

        st.markdown("### 🔄 Live Agent Execution")
        progress_bar = st.progress(0)
        status_text  = st.empty()
        status_text.info("Initialising campaign agent...")

        # Stream texts stored in session_state so they survive the post-run rerun
        if "stream_texts" not in st.session_state:
            st.session_state["stream_texts"] = {}

        # Pre-create expander slots on main thread
        reasoning_slots: dict[str, st.empty] = {}

        def _get_slot(cid: str, pid: str) -> st.empty:
            key = f"{cid}_{pid}"
            if key not in reasoning_slots:
                with st.expander(f"🤖 Agent: {cid} × {pid}", expanded=True):
                    slot = st.empty()
                    reasoning_slots[key] = slot
                st.session_state["stream_texts"].setdefault(key, "")
            return reasoning_slots[key]

        def make_stream_cb(cid: str, pid: str):
            key = f"{cid}_{pid}"
            _get_slot(cid, pid)
            def cb(text: str):
                # Accumulate into session_state (survives rerun)
                st.session_state["stream_texts"][key] = (
                    st.session_state["stream_texts"].get(key, "") + text
                )
                # Update the slot if it still exists on this render
                if key in reasoning_slots:
                    reasoning_slots[key].markdown(
                        st.session_state["stream_texts"][key]
                    )
            return cb

        results = []

        if _run_mode == "Single Pair (custom)":
            status_text.info(f"Running agent for {_single_cust} × {_single_prod}...")
            cb = make_stream_cb(_single_cust, _single_prod)
            try:
                result = run_async(
                    run_single_campaign(
                        customer_id=_single_cust,
                        product_id=_single_prod,
                        stream_callback=cb,
                    )
                )
                results = [result]
                progress_bar.progress(100)
                status_text.success("✅ Campaign complete!")
            except Exception as e:
                import traceback as _tb
                st.error(f"Agent error:\n```\n{_tb.format_exc()}\n```")

        else:
            status_text.info("Discovering expiring products and matched customers...")
            work_items = []
            try:
                products = run_async(scan_expiring_inventory(_urgency_days))
                for prod in products:
                    custs = run_async(find_relevant_customers(prod["product_id"]))
                    for cust in custs[:_max_cust]:
                        work_items.append((cust["customer_id"], prod["product_id"]))
                        _get_slot(cust["customer_id"], prod["product_id"])
            except Exception as e:
                import traceback as _tb
                st.error(f"❌ Could not pre-discover customer/product pairs:\n```\n{_tb.format_exc()}\n```")
                st.stop()

            results = []
            total_items = len(work_items)
            for idx, (cid, pid) in enumerate(work_items):
                status_text.info(f"Running agent {idx + 1}/{total_items}: `{cid}` × `{pid}`...")
                progress_bar.progress(int((idx / total_items) * 100))
                cb = make_stream_cb(cid, pid)
                try:
                    res = run_async(
                        run_single_campaign(
                            customer_id=cid,
                            product_id=pid,
                            stream_callback=cb,
                        )
                    )
                    results.append(res)
                except Exception as e:
                    import traceback as _tb
                    st.error(f"Error on {cid} × {pid}:\n```\n{_tb.format_exc()}\n```")

            progress_bar.progress(100)
            status_text.success(f"✅ {len(results)} campaigns processed!")

        st.session_state["campaign_results"] = results
        st.session_state["campaign_running"] = False

        # Display accumulated stream text inside each expander after run
        for key, text in st.session_state.get("stream_texts", {}).items():
            if key in reasoning_slots and text:
                reasoning_slots[key].markdown(text)

        if results:
            summary = run_async(get_campaign_summary(results))
            ok  = [r for r in results if r.get("strategy") not in ("ERROR", "UNKNOWN")]
            err = [r for r in results if r.get("strategy") in ("ERROR", "UNKNOWN")]
            s1, s2, s3, s4, s5 = st.columns(5)
            s1.metric("Total",          summary.get("total_campaigns", 0))
            s2.metric("Notify Only",    summary.get("strategy_breakdown", {}).get("NOTIFY_ONLY", 0))
            s3.metric("Discount Offers",summary.get("strategy_breakdown", {}).get("DISCOUNT_OFFER", 0))
            s4.metric("Skipped",        summary.get("strategy_breakdown", {}).get("SKIP", 0))
            s5.metric("❌ Errors",      len(err))
            if err:
                st.warning(
                    f"⚠️ {len(err)} campaigns failed (Groq rate/daily limit). "
                    "Daily token quota resets at midnight UTC (5:30 AM IST). "
                    "Try **Single Pair** mode in the meantime."
                )
            if ok:
                st.info("👆 Switch to **Campaign Results** tab to view successful campaigns.")

        # Refresh top-level budget cards with newly reserved/spent campaign amounts
        st.rerun()

    # Show results from the most recent run (persists even after rerun)
    elif not st.session_state.get("campaign_running") and st.session_state.get("campaign_results"):
        st.markdown("### 📋 Latest Execution Results")
        last_results = st.session_state["campaign_results"]
        summary = run_async(get_campaign_summary(last_results))
        ok  = [r for r in last_results if r.get("strategy") not in ("ERROR", "UNKNOWN")]
        err = [r for r in last_results if r.get("strategy") in ("ERROR", "UNKNOWN")]
        s1, s2, s3, s4, s5 = st.columns(5)
        s1.metric("Total",          summary.get("total_campaigns", 0))
        s2.metric("Notify Only",    summary.get("strategy_breakdown", {}).get("NOTIFY_ONLY", 0))
        s3.metric("Discount Offers",summary.get("strategy_breakdown", {}).get("DISCOUNT_OFFER", 0))
        s4.metric("Skipped",        summary.get("strategy_breakdown", {}).get("SKIP", 0))
        s5.metric("❌ Errors",      len(err))

        for key, text in st.session_state.get("stream_texts", {}).items():
            if text:
                cid, pid = key.split("_", 1) if "_" in key else (key, "")
                with st.expander(f"🤖 Agent Log: {cid} × {pid}", expanded=True):
                    st.markdown(text)


# ════════════════════════════════════════════════════════════════════════
# TAB 3 — CAMPAIGN RESULTS
# ════════════════════════════════════════════════════════════════════════
with tab3:
    st.subheader("📊 Campaign Results")

    load_source = st.radio(
        "Load results from",
        ["Current session", "Database (all campaigns)"],
        horizontal=True,
    )

    def _fetch_all_campaigns_sync():
        with get_sync_session() as session:
            rows = session.execute(
                select(CampaignLog, Customer, Inventory)
                .join(Customer, CampaignLog.customer_id == Customer.customer_id)
                .join(Inventory, CampaignLog.product_id == Inventory.product_id)
                .order_by(desc(CampaignLog.run_date))
                .limit(100)
            ).all()

            today = date.today()
            payloads = []
            for camp, cust, prod in rows:
                days = (prod.expiry_date - today).days
                ub   = "🔴 HOT" if days <= 2 else "🟠 WARM" if days <= 5 else "🟡 COOL"
                sb   = {"SKIP": "⏭️ SKIP", "NOTIFY_ONLY": "🔔 NOTIFY ONLY"}.get(
                    camp.strategy, f"💰 DISCOUNT {camp.discount_pct:.0f}%"
                )
                lb   = {"GOLD": "🥇 GOLD", "SILVER": "🥈 SILVER", "BRONZE": "🥉 BRONZE"}.get(
                    cust.loyalty_tier, cust.loyalty_tier
                )
                cb   = {"HIGH": "✅ HIGH", "MEDIUM": "⚠️ MEDIUM", "LOW": "❓ LOW"}.get(
                    camp.confidence, camp.confidence or "N/A"
                )
                payloads.append({
                    "campaign_id":    camp.campaign_id,
                    "customer_id":    cust.customer_id,
                    "customer_name":  cust.name,
                    "customer_email": cust.email,
                    "loyalty_badge":  lb,
                    "loyalty_tier":   cust.loyalty_tier,
                    "price_sensitivity": cust.price_sensitivity,
                    "product_id":     prod.product_id,
                    "product_name":   prod.name,
                    "category":       prod.category,
                    "days_to_expiry": days,
                    "quantity":       prod.quantity,
                    "retail_price":   prod.retail_price,
                    "urgency_badge":  ub,
                    "strategy":       camp.strategy,
                    "strategy_badge": sb,
                    "discount_pct":   camp.discount_pct,
                    "discounted_price": round(
                        prod.retail_price * (1 - (camp.discount_pct or 0) / 100), 2
                    ),
                    "confidence_badge": cb,
                    "confidence":     camp.confidence,
                    "message_draft":  camp.message_draft,
                    "reasoning_summary": camp.agent_reasoning,
                    "outcome":        camp.outcome,
                    "run_date":       camp.run_date.isoformat() if camp.run_date else None,
                })
            return payloads

    if load_source == "Database (all campaigns)":
        btn_col, _ = st.columns([1, 4])
        with btn_col:
            reload_btn = st.button("🔄 Refresh Database", use_container_width=True)
        if reload_btn or "db_campaign_results" not in st.session_state:
            with st.spinner("Loading campaigns from database..."):
                try:
                    st.session_state.db_campaign_results = _fetch_all_campaigns_sync()
                except Exception as e:
                    st.error(f"Failed to load from DB: {e}")
                    st.session_state.db_campaign_results = []
        results = st.session_state.get("db_campaign_results", [])
    else:
        results = st.session_state.get("campaign_results", [])

    if not results:
        st.info("No campaign results yet. Run the Campaign Agent or load from the database.")
    else:
        # ── Filters ───────────────────────────────────────────────────────
        fc1, fc2, fc3 = st.columns(3)
        with fc1:
            strategy_filter = st.multiselect(
                "Strategy", ["NOTIFY_ONLY", "DISCOUNT_OFFER", "SKIP", "ERROR"],
                default=["NOTIFY_ONLY", "DISCOUNT_OFFER", "SKIP", "ERROR"],
            )
        with fc2:
            urgency_filter_r = st.multiselect(
                "Urgency", ["🔴 HOT", "🟠 WARM", "🟡 COOL"],
                default=["🔴 HOT", "🟠 WARM", "🟡 COOL"],
            )
        with fc3:
            tier_filter = st.multiselect(
                "Loyalty Tier", ["GOLD", "SILVER", "BRONZE"],
                default=["GOLD", "SILVER", "BRONZE"],
            )

        filtered_results = [
            r for r in results
            if r.get("strategy")     in strategy_filter
            and r.get("urgency_badge","") in urgency_filter_r
            and r.get("loyalty_tier") in tier_filter
        ]

        st.markdown(f"**Showing {len(filtered_results)} of {len(results)} campaigns**")

        # ── CSV export ────────────────────────────────────────────────────
        if filtered_results:
            export_cols = [
                "campaign_id", "customer_id", "customer_name", "loyalty_tier",
                "product_id", "product_name", "category", "days_to_expiry",
                "strategy", "discount_pct", "confidence", "outcome", "run_date",
            ]
            csv = pd.DataFrame(
                [{k: r.get(k, "") for k in export_cols} for r in filtered_results]
            ).to_csv(index=False)
            st.download_button(
                "⬇️ Export to CSV", data=csv,
                file_name=f"campaigns_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
                mime="text/csv",
            )

        st.markdown("---")

        # ── Campaign cards ────────────────────────────────────────────────
        # BUG 4 FIX: use st.container(border=True) instead of open/close
        # <div> tags around Streamlit widgets (which Streamlit ignores).
        for r in filtered_results:
            if r.get("error"):
                st.error(f"❌ {r.get('customer_id')} × {r.get('product_id')}: {r['error']}")
                continue

            strategy   = r.get("strategy", "UNKNOWN")
            card_color = {"SKIP": "#6c757d", "NOTIFY_ONLY": "#17a2b8", "DISCOUNT_OFFER": "#28a745"}.get(strategy, "#e94560")

            with st.container(border=True):
                # Coloured left-border via a thin HTML stripe above the content
                st.markdown(
                    f'<div style="height:4px;background:{card_color};border-radius:4px;margin-bottom:8px;"></div>',
                    unsafe_allow_html=True,
                )

                # ── Header row ────────────────────────────────────────────
                hc1, hc2, hc3 = st.columns([3, 3, 2])
                with hc1:
                    st.markdown(f"**👤 {r.get('customer_name', r.get('customer_id'))}**")
                    tier_lower = r.get("loyalty_tier", "bronze").lower()
                    st.markdown(
                        f"<span class='badge badge-{tier_lower}'>{r.get('loyalty_badge','')}</span>"
                        f"<span style='color:#8892b0;font-size:0.85rem;'> Sensitivity: {r.get('price_sensitivity','?')}</span>",
                        unsafe_allow_html=True,
                    )
                with hc2:
                    st.markdown(f"**🧀 {r.get('product_name', r.get('product_id'))}**")
                    ub = r.get("urgency_badge", "")
                    ub_cls = "hot" if "HOT" in ub else "warm" if "WARM" in ub else "cool"
                    st.markdown(
                        f"<span class='badge badge-{ub_cls}'>{ub}</span>"
                        f"<span style='color:#8892b0;font-size:0.85rem;'> {r.get('days_to_expiry','?')}d · {r.get('category','?')}</span>",
                        unsafe_allow_html=True,
                    )
                with hc3:
                    st.markdown(f"**{r.get('strategy_badge', strategy)}**")
                    if r.get("discount_pct", 0) > 0:
                        orig = r.get("retail_price", 0)
                        disc = r.get("discounted_price", 0)
                        st.markdown(
                            f"<span style='color:#28a745;font-weight:700;'>₹{disc:.0f}</span> "
                            f"<span style='color:#8892b0;text-decoration:line-through;font-size:0.85rem;'>₹{orig:.0f}</span>",
                            unsafe_allow_html=True,
                        )
                    st.markdown(f"<small>{r.get('confidence_badge','')}</small>", unsafe_allow_html=True)

                # ── Message draft ─────────────────────────────────────────
                if r.get("message_draft") and strategy != "SKIP":
                    with st.expander("📱 Message Draft"):
                        st.markdown(
                            f'<div class="message-box">{r["message_draft"]}</div>',
                            unsafe_allow_html=True,
                        )
                        if r.get("customer_email"):
                            st.caption(f"📧 {r['customer_email']}")

                # ── Agent reasoning ───────────────────────────────────────
                if r.get("reasoning_summary"):
                    with st.expander("🧠 Agent Reasoning"):
                        st.markdown(
                            f'<div class="reasoning-box">{r["reasoning_summary"]}</div>',
                            unsafe_allow_html=True,
                        )

                # ── Outcome buttons ───────────────────────────────────────
                outcome = r.get("outcome", "PENDING")
                if outcome == "PENDING":
                    oc1, oc2, oc3, oc4 = st.columns([2, 1, 1, 1])
                    with oc1:
                        st.caption(f"ID: {r.get('campaign_id','N/A')}")
                    with oc2:
                        if st.button("✅ Accepted", key=f"acc_{r['campaign_id']}", use_container_width=True):
                            run_async(_update_outcome(r["campaign_id"], "ACCEPTED"))
                            # Sync session state immediately
                            r["outcome"] = "ACCEPTED"
                            st.rerun()
                    with oc3:
                        if st.button("😑 Ignored", key=f"ign_{r['campaign_id']}", use_container_width=True):
                            run_async(_update_outcome(r["campaign_id"], "IGNORED"))
                            r["outcome"] = "IGNORED"
                            st.rerun()
                    with oc4:
                        if st.button("❌ Rejected", key=f"rej_{r['campaign_id']}", use_container_width=True):
                            run_async(_update_outcome(r["campaign_id"], "REJECTED"))
                            r["outcome"] = "REJECTED"
                            st.rerun()
                else:
                    icons = {"ACCEPTED": "🟢", "IGNORED": "🟡", "REJECTED": "🔴"}
                    st.markdown(
                        f"<small>Outcome: {icons.get(outcome,'⚪')} **{outcome}**</small>",
                        unsafe_allow_html=True,
                    )


# ── Sidebar ───────────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown("### ⚙️ System Status")
    if st.button("🔍 Check Connections"):
        from backend.db.postgres import ping_postgres
        from backend.db.neo4j import ping_neo4j
        from backend.db.chromadb import ping_chromadb

        pg_ok     = run_async(ping_postgres())
        neo_ok    = run_async(ping_neo4j())
        chroma_ok = ping_chromadb()

        st.markdown(f"Postgres:  {'✅' if pg_ok else '❌'}")
        st.markdown(f"Neo4j:     {'✅' if neo_ok else '❌'}")
        st.markdown(f"ChromaDB:  {'✅' if chroma_ok else '❌'}")
        key_set = "✅ Set" if settings.GROQ_API_KEY else "❌ Missing"
        st.markdown(f"Groq key:  {key_set}")
        st.markdown(f"Model: `{settings.LLM_MODEL}`")

    st.markdown("---")
    st.markdown("### 💰 Budget Controls")
    try:
        from backend.budget.manager import get_or_create_daily_budget_sync, set_daily_base_budget_sync
        curr_b = get_or_create_daily_budget_sync()
        new_base = st.slider(
            "Daily Base Budget (₹)",
            min_value=500,
            max_value=15000,
            value=int(curr_b["base_budget"]),
            step=500,
            help="Simulate tight vs flush budget to see the 80% rationing rule in action!",
        )
        if new_base != int(curr_b["base_budget"]):
            set_daily_base_budget_sync(float(new_base))
            st.rerun()
    except Exception as e:
        st.caption(f"Budget controller: {e}")

    st.markdown("---")
    st.markdown("### 📖 Strategy Rules")
    st.markdown("""
**SKIP** when:
- Fatigue ≥ 8/10
- Last 2 outcomes both REJECTED

**NOTIFY ONLY** when:
- GOLD + acceptance >70% + LOW sensitivity
- Daily budget exhausted (0 remaining)
- **Budget ≥ 80% consumed AND item is WARM/COOL**

**DISCOUNT OFFER** otherwise:
- Base = avg threshold
- HOT: +5–8% urgency bump
- Cap = margin floor
- **If Budget ≥ 80% consumed: strictly reserved for 🔴 HOT items**
    """)

    st.markdown("---")
    st.markdown("### 🎯 Demo Scenarios")
    for pair, desc in {
        "C001 × P001": "GOLD → NOTIFY",
        "C003 × P001": "BRONZE + HOT → MAX DISC",
        "C004 × P002": "GOLD + FATIGUE → SKIP",
        "C009 × P001": "CHURN RISK → RETENTION",
        "C010 × P003": "COLD OUTREACH",
    }.items():
        st.markdown(f"`{pair}` — {desc}")
