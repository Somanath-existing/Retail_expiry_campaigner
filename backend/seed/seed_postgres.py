"""
Seed Postgres with 15 customers, 10 products, 30 past campaigns.
Designed to exercise every decision branch in the strategy agent.
"""
from datetime import date, timedelta, datetime
import random

from backend.db.postgres import get_sync_session, create_all_tables_sync
from backend.db.models import Customer, Inventory, PurchaseHistory, CampaignLog


TODAY = date.today()

# ── Customers ─────────────────────────────────────────────────────────────────
CUSTOMERS = [
    {
        "customer_id": "C001",
        "name": "Priya Nair",
        "email": "priya.nair@email.com",
        "phone": "+91-9876543210",
        "loyalty_tier": "GOLD",
        "purchase_frequency": 9.2,
        "avg_basket_value": 850.0,
        "price_sensitivity": "LOW",
        "affinity_tags": ["dairy", "organic", "bakery"],
        "last_purchase_days": 2,
        "churn_risk": False,
        "total_campaigns_received": 12,
        "total_accepted": 10,
        "total_ignored": 1,
        "total_rejected": 1,
        "acceptance_rate": 0.83,
        "avg_discount_threshold": 5.0,
        "accepted_offer_types": ["NOTIFY_ONLY", "DISCOUNT_5%"],
        "rejected_offer_types": ["DISCOUNT_20%"],
        "campaign_fatigue_score": 2,
        "last_campaign_date": TODAY - timedelta(days=10),
        "last_campaign_outcome": "ACCEPTED",
        "preferred_contact_time": "morning",
        "response_latency_avg_hours": 1.5,
    },
    {
        "customer_id": "C002",
        "name": "Rahul Menon",
        "email": "rahul.menon@email.com",
        "phone": "+91-9876543211",
        "loyalty_tier": "SILVER",
        "purchase_frequency": 6.5,
        "avg_basket_value": 520.0,
        "price_sensitivity": "MEDIUM",
        "affinity_tags": ["dairy", "produce", "beverages"],
        "last_purchase_days": 5,
        "churn_risk": False,
        "total_campaigns_received": 8,
        "total_accepted": 5,
        "total_ignored": 2,
        "total_rejected": 1,
        "acceptance_rate": 0.63,
        "avg_discount_threshold": 10.0,
        "accepted_offer_types": ["DISCOUNT_10%", "DISCOUNT_15%"],
        "rejected_offer_types": ["NOTIFY_ONLY"],
        "campaign_fatigue_score": 3,
        "last_campaign_date": TODAY - timedelta(days=7),
        "last_campaign_outcome": "ACCEPTED",
        "preferred_contact_time": "afternoon",
        "response_latency_avg_hours": 4.2,
    },
    {
        "customer_id": "C003",
        "name": "Anjali Sharma",
        "email": "anjali.s@email.com",
        "phone": "+91-9876543212",
        "loyalty_tier": "BRONZE",
        "purchase_frequency": 3.2,
        "avg_basket_value": 280.0,
        "price_sensitivity": "HIGH",
        "affinity_tags": ["dairy", "bakery"],
        "last_purchase_days": 12,
        "churn_risk": False,
        "total_campaigns_received": 5,
        "total_accepted": 3,
        "total_ignored": 1,
        "total_rejected": 1,
        "acceptance_rate": 0.60,
        "avg_discount_threshold": 15.0,
        "accepted_offer_types": ["DISCOUNT_15%", "DISCOUNT_20%"],
        "rejected_offer_types": ["NOTIFY_ONLY", "DISCOUNT_5%"],
        "campaign_fatigue_score": 1,
        "last_campaign_date": TODAY - timedelta(days=20),
        "last_campaign_outcome": "ACCEPTED",
        "preferred_contact_time": "evening",
        "response_latency_avg_hours": 8.0,
    },
    {
        "customer_id": "C004",
        "name": "Vikram Iyer",
        "email": "vikram.i@email.com",
        "phone": "+91-9876543213",
        "loyalty_tier": "GOLD",
        "purchase_frequency": 8.8,
        "avg_basket_value": 920.0,
        "price_sensitivity": "LOW",
        "affinity_tags": ["dairy", "deli", "organic"],
        "last_purchase_days": 1,
        "churn_risk": False,
        "total_campaigns_received": 15,
        "total_accepted": 7,
        "total_ignored": 5,
        "total_rejected": 3,
        "acceptance_rate": 0.47,
        "avg_discount_threshold": 10.0,
        "accepted_offer_types": ["DISCOUNT_10%"],
        "rejected_offer_types": ["NOTIFY_ONLY", "DISCOUNT_5%"],
        "campaign_fatigue_score": 8,          # ← HIGH FATIGUE → SKIP
        "last_campaign_date": TODAY - timedelta(days=3),
        "last_campaign_outcome": "REJECTED",
        "preferred_contact_time": "morning",
        "response_latency_avg_hours": 2.0,
    },
    {
        "customer_id": "C005",
        "name": "Sneha Pillai",
        "email": "sneha.p@email.com",
        "phone": "+91-9876543214",
        "loyalty_tier": "SILVER",
        "purchase_frequency": 5.0,
        "avg_basket_value": 450.0,
        "price_sensitivity": "MEDIUM",
        "affinity_tags": ["bakery", "produce"],
        "last_purchase_days": 8,
        "churn_risk": False,
        "total_campaigns_received": 6,
        "total_accepted": 1,
        "total_ignored": 2,
        "total_rejected": 3,
        "acceptance_rate": 0.17,
        "avg_discount_threshold": 20.0,
        "accepted_offer_types": ["DISCOUNT_20%"],
        "rejected_offer_types": ["NOTIFY_ONLY", "DISCOUNT_10%", "DISCOUNT_15%"],
        "campaign_fatigue_score": 6,
        "last_campaign_date": TODAY - timedelta(days=5),
        "last_campaign_outcome": "REJECTED",    # ← REJECTED LAST → careful
        "preferred_contact_time": "evening",
        "response_latency_avg_hours": 12.0,
    },
    {
        "customer_id": "C006",
        "name": "Arjun Kumar",
        "email": "arjun.k@email.com",
        "phone": "+91-9876543215",
        "loyalty_tier": "GOLD",
        "purchase_frequency": 3.5,
        "avg_basket_value": 1100.0,
        "price_sensitivity": "HIGH",           # ← GOLD + HIGH sensitivity = edge
        "affinity_tags": ["organic", "produce", "beverages"],
        "last_purchase_days": 15,
        "churn_risk": True,                    # ← churn risk
        "total_campaigns_received": 4,
        "total_accepted": 2,
        "total_ignored": 1,
        "total_rejected": 1,
        "acceptance_rate": 0.50,
        "avg_discount_threshold": 15.0,
        "accepted_offer_types": ["DISCOUNT_15%", "DISCOUNT_20%"],
        "rejected_offer_types": ["NOTIFY_ONLY"],
        "campaign_fatigue_score": 2,
        "last_campaign_date": TODAY - timedelta(days=30),
        "last_campaign_outcome": "IGNORED",
        "preferred_contact_time": "afternoon",
        "response_latency_avg_hours": 6.0,
    },
    {
        "customer_id": "C007",
        "name": "Deepa Krishnan",
        "email": "deepa.k@email.com",
        "phone": "+91-9876543216",
        "loyalty_tier": "BRONZE",
        "purchase_frequency": 7.8,
        "avg_basket_value": 310.0,
        "price_sensitivity": "HIGH",
        "affinity_tags": ["bakery", "dairy", "deli"],   # ← cross-category
        "last_purchase_days": 3,
        "churn_risk": False,
        "total_campaigns_received": 9,
        "total_accepted": 6,
        "total_ignored": 2,
        "total_rejected": 1,
        "acceptance_rate": 0.67,
        "avg_discount_threshold": 10.0,
        "accepted_offer_types": ["DISCOUNT_10%", "DISCOUNT_15%"],
        "rejected_offer_types": ["NOTIFY_ONLY"],
        "campaign_fatigue_score": 3,
        "last_campaign_date": TODAY - timedelta(days=8),
        "last_campaign_outcome": "ACCEPTED",
        "preferred_contact_time": "morning",
        "response_latency_avg_hours": 3.0,
    },
    {
        "customer_id": "C008",
        "name": "Suresh Babu",
        "email": "suresh.b@email.com",
        "phone": "+91-9876543217",
        "loyalty_tier": "SILVER",
        "purchase_frequency": 6.0,
        "avg_basket_value": 480.0,
        "price_sensitivity": "MEDIUM",
        "affinity_tags": ["dairy", "beverages"],
        "last_purchase_days": 6,
        "churn_risk": False,
        "total_campaigns_received": 10,
        "total_accepted": 8,
        "total_ignored": 1,
        "total_rejected": 1,
        "acceptance_rate": 0.80,              # ← clean high acceptance
        "avg_discount_threshold": 10.0,
        "accepted_offer_types": ["DISCOUNT_10%", "DISCOUNT_15%"],
        "rejected_offer_types": ["DISCOUNT_20%"],
        "campaign_fatigue_score": 2,
        "last_campaign_date": TODAY - timedelta(days=12),
        "last_campaign_outcome": "ACCEPTED",
        "preferred_contact_time": "afternoon",
        "response_latency_avg_hours": 2.5,
    },
    {
        "customer_id": "C009",
        "name": "Meera Varma",
        "email": "meera.v@email.com",
        "phone": "+91-9876543218",
        "loyalty_tier": "GOLD",
        "purchase_frequency": 4.2,
        "avg_basket_value": 760.0,
        "price_sensitivity": "MEDIUM",
        "affinity_tags": ["dairy", "organic", "produce"],
        "last_purchase_days": 20,
        "churn_risk": True,                   # ← churn risk retention scenario
        "total_campaigns_received": 7,
        "total_accepted": 4,
        "total_ignored": 2,
        "total_rejected": 1,
        "acceptance_rate": 0.57,
        "avg_discount_threshold": 10.0,
        "accepted_offer_types": ["DISCOUNT_10%", "DISCOUNT_15%"],
        "rejected_offer_types": ["NOTIFY_ONLY"],
        "campaign_fatigue_score": 1,
        "last_campaign_date": TODAY - timedelta(days=25),
        "last_campaign_outcome": "IGNORED",
        "preferred_contact_time": "morning",
        "response_latency_avg_hours": 5.0,
    },
    {
        "customer_id": "C010",
        "name": "Anil Rajan",
        "email": "anil.r@email.com",
        "phone": "+91-9876543219",
        "loyalty_tier": "BRONZE",
        "purchase_frequency": 4.5,
        "avg_basket_value": 340.0,
        "price_sensitivity": "HIGH",
        "affinity_tags": ["bakery", "beverages"],
        "last_purchase_days": 9,
        "churn_risk": False,
        "total_campaigns_received": 0,        # ← cold outreach
        "total_accepted": 0,
        "total_ignored": 0,
        "total_rejected": 0,
        "acceptance_rate": 0.0,
        "avg_discount_threshold": 0.0,        # unknown
        "accepted_offer_types": [],
        "rejected_offer_types": [],
        "campaign_fatigue_score": 0,
        "last_campaign_date": None,
        "last_campaign_outcome": None,
        "preferred_contact_time": "evening",
        "response_latency_avg_hours": 0.0,
    },
    {
        "customer_id": "C011",
        "name": "Kavitha Nambiar",
        "email": "kavitha.n@email.com",
        "phone": "+91-9876543220",
        "loyalty_tier": "SILVER",
        "purchase_frequency": 7.1,
        "avg_basket_value": 560.0,
        "price_sensitivity": "LOW",
        "affinity_tags": ["produce", "organic", "deli"],
        "last_purchase_days": 4,
        "churn_risk": False,
        "total_campaigns_received": 11,
        "total_accepted": 9,
        "total_ignored": 1,
        "total_rejected": 1,
        "acceptance_rate": 0.82,
        "avg_discount_threshold": 8.0,
        "accepted_offer_types": ["DISCOUNT_8%", "DISCOUNT_10%", "NOTIFY_ONLY"],
        "rejected_offer_types": ["DISCOUNT_5%"],
        "campaign_fatigue_score": 4,
        "last_campaign_date": TODAY - timedelta(days=9),
        "last_campaign_outcome": "ACCEPTED",
        "preferred_contact_time": "morning",
        "response_latency_avg_hours": 2.0,
    },
    {
        "customer_id": "C012",
        "name": "Ravi Chandran",
        "email": "ravi.c@email.com",
        "phone": "+91-9876543221",
        "loyalty_tier": "GOLD",
        "purchase_frequency": 9.5,
        "avg_basket_value": 1250.0,
        "price_sensitivity": "LOW",
        "affinity_tags": ["dairy", "deli", "organic", "produce"],
        "last_purchase_days": 1,
        "churn_risk": False,
        "total_campaigns_received": 20,
        "total_accepted": 17,
        "total_ignored": 2,
        "total_rejected": 1,
        "acceptance_rate": 0.85,
        "avg_discount_threshold": 5.0,
        "accepted_offer_types": ["NOTIFY_ONLY", "DISCOUNT_5%", "DISCOUNT_10%"],
        "rejected_offer_types": ["DISCOUNT_20%"],
        "campaign_fatigue_score": 2,
        "last_campaign_date": TODAY - timedelta(days=14),
        "last_campaign_outcome": "ACCEPTED",
        "preferred_contact_time": "morning",
        "response_latency_avg_hours": 1.0,
    },
    {
        "customer_id": "C013",
        "name": "Lakshmi Gopalan",
        "email": "lakshmi.g@email.com",
        "phone": "+91-9876543222",
        "loyalty_tier": "BRONZE",
        "purchase_frequency": 2.5,
        "avg_basket_value": 220.0,
        "price_sensitivity": "HIGH",
        "affinity_tags": ["bakery"],
        "last_purchase_days": 18,
        "churn_risk": True,
        "total_campaigns_received": 3,
        "total_accepted": 1,
        "total_ignored": 1,
        "total_rejected": 1,
        "acceptance_rate": 0.33,
        "avg_discount_threshold": 20.0,
        "accepted_offer_types": ["DISCOUNT_20%"],
        "rejected_offer_types": ["NOTIFY_ONLY", "DISCOUNT_10%"],
        "campaign_fatigue_score": 2,
        "last_campaign_date": TODAY - timedelta(days=28),
        "last_campaign_outcome": "ACCEPTED",
        "preferred_contact_time": "afternoon",
        "response_latency_avg_hours": 10.0,
    },
    {
        "customer_id": "C014",
        "name": "Mohan Pillai",
        "email": "mohan.p@email.com",
        "phone": "+91-9876543223",
        "loyalty_tier": "SILVER",
        "purchase_frequency": 5.5,
        "avg_basket_value": 410.0,
        "price_sensitivity": "MEDIUM",
        "affinity_tags": ["beverages", "produce", "dairy"],
        "last_purchase_days": 7,
        "churn_risk": False,
        "total_campaigns_received": 6,
        "total_accepted": 3,
        "total_ignored": 2,
        "total_rejected": 1,
        "acceptance_rate": 0.50,
        "avg_discount_threshold": 12.0,
        "accepted_offer_types": ["DISCOUNT_12%", "DISCOUNT_15%"],
        "rejected_offer_types": ["NOTIFY_ONLY"],
        "campaign_fatigue_score": 3,
        "last_campaign_date": TODAY - timedelta(days=11),
        "last_campaign_outcome": "ACCEPTED",
        "preferred_contact_time": "evening",
        "response_latency_avg_hours": 6.5,
    },
    {
        "customer_id": "C015",
        "name": "Divya Menon",
        "email": "divya.m@email.com",
        "phone": "+91-9876543224",
        "loyalty_tier": "GOLD",
        "purchase_frequency": 8.0,
        "avg_basket_value": 780.0,
        "price_sensitivity": "MEDIUM",
        "affinity_tags": ["dairy", "organic", "beverages", "produce"],
        "last_purchase_days": 3,
        "churn_risk": False,
        "total_campaigns_received": 14,
        "total_accepted": 11,
        "total_ignored": 2,
        "total_rejected": 1,
        "acceptance_rate": 0.79,
        "avg_discount_threshold": 8.0,
        "accepted_offer_types": ["DISCOUNT_8%", "DISCOUNT_10%", "NOTIFY_ONLY"],
        "rejected_offer_types": ["DISCOUNT_20%"],
        "campaign_fatigue_score": 3,
        "last_campaign_date": TODAY - timedelta(days=10),
        "last_campaign_outcome": "ACCEPTED",
        "preferred_contact_time": "morning",
        "response_latency_avg_hours": 2.0,
    },
]

# ── Products ───────────────────────────────────────────────────────────────────
def make_product(pid, name, category, qty, cost, retail, days, tags):
    expiry = TODAY + timedelta(days=days)
    margin = cost * 1.05
    max_disc = max(0.0, round((1 - margin / retail) * 100, 1))
    if days <= 2:
        tier = "HOT"
    elif days <= 5:
        tier = "WARM"
    else:
        tier = "COOL"
    return {
        "product_id": pid,
        "name": name,
        "category": category,
        "quantity": qty,
        "cost_price": cost,
        "retail_price": retail,
        "expiry_date": expiry,
        "urgency_tier": tier,
        "margin_floor": round(margin, 2),
        "max_discount_pct": max_disc,
        "tags": tags,
    }


PRODUCTS = [
    make_product("P001", "Greek Yogurt 500g",   "dairy",     45,  28.0,  65.0,  1, ["perishable", "organic"]),
    make_product("P002", "Whole Milk 1L",        "dairy",     80,  22.0,  55.0,  2, ["perishable", "impulse"]),
    make_product("P003", "Sourdough Bread",      "bakery",    30,  35.0,  80.0,  3, ["perishable", "artisan"]),
    make_product("P004", "Spinach 200g",         "produce",   50,  15.0,  40.0,  4, ["perishable", "organic"]),
    make_product("P005", "Feta Cheese 200g",     "dairy",     25,  55.0, 130.0,  5, ["perishable", "imported"]),
    make_product("P006", "Croissant Pack 4pk",   "bakery",    40,  45.0,  95.0,  6, ["perishable", "bakery", "impulse"]),
    make_product("P007", "Hummus 200g",          "deli",      35,  30.0,  70.0,  2, ["perishable", "healthy"]),
    make_product("P008", "Organic Eggs 6pk",     "dairy",     60,  50.0, 110.0,  7, ["organic", "protein"]),
    make_product("P009", "Fresh Orange Juice 1L","beverages", 20,  25.0,  60.0,  1, ["perishable", "fresh", "impulse"]),
    make_product("P010", "Caesar Salad Kit",     "produce",   15,  40.0,  90.0,  3, ["perishable", "ready-to-eat"]),
]


# ── Purchase History ───────────────────────────────────────────────────────────
PURCHASE_HISTORY = [
    # Priya (C001) — dairy + bakery heavy
    {"customer_id": "C001", "product_id": "P001", "purchase_date": TODAY - timedelta(days=5), "quantity": 2, "price_paid": 65.0, "channel": "instore"},
    {"customer_id": "C001", "product_id": "P002", "purchase_date": TODAY - timedelta(days=3), "quantity": 3, "price_paid": 55.0, "channel": "instore"},
    {"customer_id": "C001", "product_id": "P003", "purchase_date": TODAY - timedelta(days=7), "quantity": 1, "price_paid": 80.0, "channel": "instore"},
    {"customer_id": "C001", "product_id": "P005", "purchase_date": TODAY - timedelta(days=14), "quantity": 1, "price_paid": 130.0, "channel": "online"},
    # Rahul (C002) — dairy + produce
    {"customer_id": "C002", "product_id": "P002", "purchase_date": TODAY - timedelta(days=8), "quantity": 2, "price_paid": 55.0, "channel": "instore"},
    {"customer_id": "C002", "product_id": "P004", "purchase_date": TODAY - timedelta(days=6), "quantity": 1, "price_paid": 40.0, "channel": "online"},
    {"customer_id": "C002", "product_id": "P009", "purchase_date": TODAY - timedelta(days=4), "quantity": 2, "price_paid": 60.0, "channel": "instore"},
    # Anjali (C003) — dairy
    {"customer_id": "C003", "product_id": "P001", "purchase_date": TODAY - timedelta(days=15), "quantity": 1, "price_paid": 58.0, "channel": "instore"},
    {"customer_id": "C003", "product_id": "P003", "purchase_date": TODAY - timedelta(days=12), "quantity": 1, "price_paid": 72.0, "channel": "instore"},
    # Vikram (C004) — dairy + deli
    {"customer_id": "C004", "product_id": "P005", "purchase_date": TODAY - timedelta(days=3), "quantity": 2, "price_paid": 130.0, "channel": "online"},
    {"customer_id": "C004", "product_id": "P007", "purchase_date": TODAY - timedelta(days=5), "quantity": 1, "price_paid": 70.0, "channel": "instore"},
    {"customer_id": "C004", "product_id": "P001", "purchase_date": TODAY - timedelta(days=2), "quantity": 3, "price_paid": 65.0, "channel": "online"},
    # Deepa (C007) — bakery + dairy + deli
    {"customer_id": "C007", "product_id": "P003", "purchase_date": TODAY - timedelta(days=4), "quantity": 2, "price_paid": 80.0, "channel": "instore"},
    {"customer_id": "C007", "product_id": "P006", "purchase_date": TODAY - timedelta(days=6), "quantity": 1, "price_paid": 95.0, "channel": "instore"},
    {"customer_id": "C007", "product_id": "P007", "purchase_date": TODAY - timedelta(days=3), "quantity": 2, "price_paid": 70.0, "channel": "online"},
    # Suresh (C008) — dairy + beverages
    {"customer_id": "C008", "product_id": "P002", "purchase_date": TODAY - timedelta(days=7), "quantity": 4, "price_paid": 55.0, "channel": "instore"},
    {"customer_id": "C008", "product_id": "P009", "purchase_date": TODAY - timedelta(days=5), "quantity": 2, "price_paid": 60.0, "channel": "instore"},
    # Ravi (C012) — dairy + deli + organic
    {"customer_id": "C012", "product_id": "P001", "purchase_date": TODAY - timedelta(days=2), "quantity": 3, "price_paid": 65.0, "channel": "online"},
    {"customer_id": "C012", "product_id": "P005", "purchase_date": TODAY - timedelta(days=4), "quantity": 2, "price_paid": 130.0, "channel": "online"},
    {"customer_id": "C012", "product_id": "P007", "purchase_date": TODAY - timedelta(days=1), "quantity": 1, "price_paid": 70.0, "channel": "instore"},
    {"customer_id": "C012", "product_id": "P008", "purchase_date": TODAY - timedelta(days=6), "quantity": 2, "price_paid": 110.0, "channel": "online"},
    # Divya (C015) — dairy + organic + beverages
    {"customer_id": "C015", "product_id": "P001", "purchase_date": TODAY - timedelta(days=4), "quantity": 2, "price_paid": 65.0, "channel": "instore"},
    {"customer_id": "C015", "product_id": "P009", "purchase_date": TODAY - timedelta(days=3), "quantity": 3, "price_paid": 60.0, "channel": "online"},
    {"customer_id": "C015", "product_id": "P004", "purchase_date": TODAY - timedelta(days=7), "quantity": 1, "price_paid": 40.0, "channel": "instore"},
]

# ── Past Campaigns (30) ────────────────────────────────────────────────────────
def make_camp(cid, pid, days_ago, strategy, disc, outcome, reasoning="Based on customer affinity and urgency analysis."):
    camp_date = datetime.now() - timedelta(days=days_ago)
    camp_id = f"CAMP_{camp_date.strftime('%Y%m%d')}_{cid}_{pid}"
    return {
        "campaign_id": camp_id,
        "customer_id": cid,
        "product_id": pid,
        "run_date": camp_date,
        "strategy": strategy,
        "discount_pct": disc,
        "agent_reasoning": reasoning,
        "urgency_score": random.uniform(0.6, 0.95),
        "confidence": random.choice(["HIGH", "HIGH", "MEDIUM"]),
        "message_draft": f"Dear customer, we have a special {'offer' if strategy == 'DISCOUNT_OFFER' else 'notification'} for you on {pid}.",
        "outcome": outcome,
        "outcome_updated_at": camp_date + timedelta(hours=random.randint(1, 24)),
    }


PAST_CAMPAIGNS = [
    make_camp("C001", "P001", 45, "NOTIFY_ONLY",    0,  "ACCEPTED",  "GOLD customer with low price sensitivity — notify only strategy optimal."),
    make_camp("C001", "P002", 30, "NOTIFY_ONLY",    0,  "ACCEPTED",  "Consistent buyer of dairy. Notification sufficient to trigger purchase."),
    make_camp("C001", "P003", 20, "DISCOUNT_OFFER", 5,  "ACCEPTED",  "Slight discount applied as product had 2 days left. Customer accepted quickly."),
    make_camp("C002", "P001", 40, "DISCOUNT_OFFER", 10, "ACCEPTED",  "SILVER tier, medium sensitivity — 10% threshold met campaign goals."),
    make_camp("C002", "P009", 25, "DISCOUNT_OFFER", 12, "ACCEPTED",  "Beverage affinity confirmed, 12% moved within 4 hours."),
    make_camp("C002", "P004", 15, "DISCOUNT_OFFER", 10, "IGNORED",   "Product not in primary affinity. Lower relevance caused ignore."),
    make_camp("C003", "P003", 50, "DISCOUNT_OFFER", 15, "ACCEPTED",  "High sensitivity BRONZE — 15% triggered purchase within 8 hours."),
    make_camp("C003", "P001", 35, "DISCOUNT_OFFER", 20, "ACCEPTED",  "Increased to 20% for HOT urgency. Customer responded on last day."),
    make_camp("C003", "P002", 18, "DISCOUNT_OFFER", 10, "REJECTED",  "Threshold underestimated — 10% insufficient for high sensitivity tier."),
    make_camp("C004", "P005", 20, "DISCOUNT_OFFER", 10, "ACCEPTED",  "GOLD affinity for dairy — deli product, 10% moved inventory."),
    make_camp("C004", "P007", 12, "NOTIFY_ONLY",    0,  "REJECTED",  "Customer showed fatigue. Notify only strategy failed with fatigued user."),
    make_camp("C004", "P001", 5,  "DISCOUNT_OFFER", 10, "REJECTED",  "Fatigue too high — campaign should have been skipped."),
    make_camp("C005", "P003", 30, "DISCOUNT_OFFER", 15, "REJECTED",  "Customer had prior rejections — strategy miscalibrated."),
    make_camp("C005", "P006", 15, "DISCOUNT_OFFER", 20, "ACCEPTED",  "Maximum discount on HOT item finally triggered response."),
    make_camp("C006", "P004", 60, "DISCOUNT_OFFER", 15, "ACCEPTED",  "GOLD churn-risk — retention discount worked for organic produce."),
    make_camp("C006", "P009", 40, "DISCOUNT_OFFER", 15, "IGNORED",   "Customer went inactive again — likely browsing pattern."),
    make_camp("C007", "P003", 35, "DISCOUNT_OFFER", 10, "ACCEPTED",  "Bakery affinity strong — 10% moved sourdough in 3 hours."),
    make_camp("C007", "P006", 20, "DISCOUNT_OFFER", 10, "ACCEPTED",  "Cross-category bakery match — croissant pack accepted quickly."),
    make_camp("C007", "P007", 10, "DISCOUNT_OFFER", 12, "ACCEPTED",  "Deli affinity confirmed, hummus at 12% sold well."),
    make_camp("C008", "P002", 45, "DISCOUNT_OFFER", 10, "ACCEPTED",  "High acceptance rate customer — 10% on milk worked perfectly."),
    make_camp("C008", "P009", 30, "DISCOUNT_OFFER", 10, "ACCEPTED",  "Beverage match — quick acceptance within 2.5 hours."),
    make_camp("C009", "P001", 55, "DISCOUNT_OFFER", 10, "ACCEPTED",  "Churn risk GOLD — retention through dairy affinity."),
    make_camp("C009", "P004", 35, "DISCOUNT_OFFER", 12, "IGNORED",   "Organic produce — customer showed no response this cycle."),
    make_camp("C011", "P004", 42, "DISCOUNT_OFFER", 8,  "ACCEPTED",  "Organic produce affinity. 8% met threshold for SILVER-LOW tier."),
    make_camp("C011", "P010", 28, "DISCOUNT_OFFER", 8,  "ACCEPTED",  "Salad kit — SILVER produce affinity. Fast acceptance."),
    make_camp("C012", "P001", 20, "NOTIFY_ONLY",    0,  "ACCEPTED",  "Top GOLD customer — notify only always sufficient."),
    make_camp("C012", "P005", 14, "NOTIFY_ONLY",    0,  "ACCEPTED",  "Premium dairy consumer — no discount needed."),
    make_camp("C015", "P001", 30, "NOTIFY_ONLY",    0,  "ACCEPTED",  "GOLD + high acceptance rate — notify triggers purchase."),
    make_camp("C015", "P009", 18, "DISCOUNT_OFFER", 8,  "ACCEPTED",  "Beverage affinity, 8% on OJ sealed the deal."),
    make_camp("C013", "P003", 25, "DISCOUNT_OFFER", 20, "ACCEPTED",  "Low frequency BRONZE — max discount needed for activation."),
]


def seed_postgres():
    """Seed all tables. Safe to re-run (upsert pattern)."""
    create_all_tables_sync()

    with get_sync_session() as session:
        # Customers
        for c in CUSTOMERS:
            obj = Customer(**c)
            session.merge(obj)
        print(f"[Seed] Upserted {len(CUSTOMERS)} customers")

        # Products
        for p in PRODUCTS:
            obj = Inventory(**p)
            session.merge(obj)
        print(f"[Seed] Upserted {len(PRODUCTS)} products")

    with get_sync_session() as session:
        # Purchase history (delete + re-insert to avoid duplication)
        from sqlalchemy import delete
        session.execute(delete(PurchaseHistory))
        for ph in PURCHASE_HISTORY:
            obj = PurchaseHistory(**ph)
            session.add(obj)
        print(f"[Seed] Inserted {len(PURCHASE_HISTORY)} purchase records")

    with get_sync_session() as session:
        # Past campaigns
        for camp in PAST_CAMPAIGNS:
            obj = CampaignLog(**camp)
            session.merge(obj)
        print(f"[Seed] Upserted {len(PAST_CAMPAIGNS)} past campaigns")

    print("[Seed] Postgres seeding complete ✓")


if __name__ == "__main__":
    seed_postgres()
