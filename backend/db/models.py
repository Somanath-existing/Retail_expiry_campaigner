"""
SQLAlchemy ORM models — mirrors the Postgres schema exactly.
"""
from datetime import date, datetime
from sqlalchemy import (
    Boolean, Column, Date, Float, Integer, String,
    Text, TIMESTAMP, ForeignKey, ARRAY, func,
)
from sqlalchemy.orm import DeclarativeBase, relationship


class Base(DeclarativeBase):
    pass


class Customer(Base):
    __tablename__ = "customers"

    customer_id = Column(String(10), primary_key=True)
    name = Column(String(100), nullable=False)
    email = Column(String(100))
    phone = Column(String(20))
    loyalty_tier = Column(String(10))           # GOLD / SILVER / BRONZE
    purchase_frequency = Column(Float)          # 0-10 score
    avg_basket_value = Column(Float)
    price_sensitivity = Column(String(10))      # HIGH / MEDIUM / LOW
    affinity_tags = Column(ARRAY(Text))
    last_purchase_days = Column(Integer)
    churn_risk = Column(Boolean, default=False)

    # Campaign acceptance stats
    total_campaigns_received = Column(Integer, default=0)
    total_accepted = Column(Integer, default=0)
    total_ignored = Column(Integer, default=0)
    total_rejected = Column(Integer, default=0)
    acceptance_rate = Column(Float, default=0.0)
    avg_discount_threshold = Column(Float, default=0.0)
    accepted_offer_types = Column(ARRAY(Text))
    rejected_offer_types = Column(ARRAY(Text))
    campaign_fatigue_score = Column(Integer, default=0)
    last_campaign_date = Column(Date)
    last_campaign_outcome = Column(String(20))
    preferred_contact_time = Column(String(20))
    response_latency_avg_hours = Column(Float)

    rag_embedding_id = Column(String(50))
    created_at = Column(TIMESTAMP, default=func.now())

    # Relationships
    purchases = relationship("PurchaseHistory", back_populates="customer")
    campaigns = relationship("CampaignLog", back_populates="customer")


class Inventory(Base):
    __tablename__ = "inventory"

    product_id = Column(String(10), primary_key=True)
    name = Column(String(100), nullable=False)
    category = Column(String(50))
    quantity = Column(Integer)
    cost_price = Column(Float)
    retail_price = Column(Float)
    expiry_date = Column(Date, nullable=False)
    urgency_tier = Column(String(10))           # HOT / WARM / COOL
    margin_floor = Column(Float)
    max_discount_pct = Column(Float)
    tags = Column(ARRAY(Text))
    rag_embedding_id = Column(String(50))
    created_at = Column(TIMESTAMP, default=func.now())

    # Relationships
    purchases = relationship("PurchaseHistory", back_populates="product")
    campaigns = relationship("CampaignLog", back_populates="product")


class PurchaseHistory(Base):
    __tablename__ = "purchase_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    customer_id = Column(String(10), ForeignKey("customers.customer_id"))
    product_id = Column(String(10), ForeignKey("inventory.product_id"))
    purchase_date = Column(Date, nullable=False)
    quantity = Column(Integer)
    price_paid = Column(Float)
    channel = Column(String(20))                # instore / online

    customer = relationship("Customer", back_populates="purchases")
    product = relationship("Inventory", back_populates="purchases")


class CampaignLog(Base):
    __tablename__ = "campaign_log"

    campaign_id = Column(String(50), primary_key=True)
    customer_id = Column(String(10), ForeignKey("customers.customer_id"))
    product_id = Column(String(10), ForeignKey("inventory.product_id"))
    run_date = Column(TIMESTAMP, default=func.now())
    strategy = Column(String(30))               # NOTIFY_ONLY / DISCOUNT_OFFER / SKIP
    discount_pct = Column(Float, default=0)
    agent_reasoning = Column(Text)
    urgency_score = Column(Float)
    confidence = Column(String(10))             # HIGH / MEDIUM / LOW
    message_draft = Column(Text)
    outcome = Column(String(20), default="PENDING")
    outcome_updated_at = Column(TIMESTAMP)
    rag_embedding_id = Column(String(50))

    customer = relationship("Customer", back_populates="campaigns")
    product = relationship("Inventory", back_populates="campaigns")


class DailyBudget(Base):
    __tablename__ = "daily_budget"

    budget_date = Column(Date, primary_key=True)
    base_budget = Column(Float, default=5000.0)         # Daily allocated limit (₹)
    rollover_budget = Column(Float, default=0.0)        # Unspent rolled over from yesterday (₹)
    spent_budget = Column(Float, default=0.0)           # Spent on ACCEPTED discounts (₹)
    reserved_budget = Column(Float, default=0.0)        # Held on PENDING discounts (₹)
    created_at = Column(TIMESTAMP, default=func.now())
    updated_at = Column(TIMESTAMP, default=func.now(), onupdate=func.now())

