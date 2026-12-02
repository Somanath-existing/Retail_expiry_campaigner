"""
Central configuration — reads from environment / .env file.
"""
import os
from dotenv import load_dotenv

load_dotenv()


class Settings:
    # ── Postgres ──────────────────────────────────────────────────────────────
    POSTGRES_URL: str = os.getenv(
        "POSTGRES_URL",
        "postgresql://admin:admin123@localhost:5432/retail_campaigner",
    )
    # asyncpg needs postgresql+asyncpg:// scheme
    @property
    def ASYNC_POSTGRES_URL(self) -> str:
        if self.POSTGRES_URL.startswith("postgresql://"):
            return self.POSTGRES_URL.replace("postgresql://", "postgresql+asyncpg://", 1)
        return self.POSTGRES_URL

    # psycopg2 needs postgresql+psycopg2:// scheme in SQLAlchemy 2.0+
    @property
    def SYNC_POSTGRES_URL(self) -> str:
        if self.POSTGRES_URL.startswith("postgresql://"):
            return self.POSTGRES_URL.replace("postgresql://", "postgresql+psycopg2://", 1)
        return self.POSTGRES_URL

    # ── Neo4j ─────────────────────────────────────────────────────────────────
    NEO4J_URL: str = os.getenv("NEO4J_URL", "bolt://localhost:7687")
    NEO4J_USER: str = os.getenv("NEO4J_USER", "neo4j")
    NEO4J_PASSWORD: str = os.getenv("NEO4J_PASSWORD", "neo4j123")

    # ── ChromaDB ──────────────────────────────────────────────────────────────
    CHROMADB_HOST: str = os.getenv("CHROMADB_HOST", "localhost")
    CHROMADB_PORT: int = int(os.getenv("CHROMADB_PORT", "8000"))

    # ── LLM (Google AI Studio & Groq) ─────────────────────────────────────────
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    _raw_gemini_keys: str = os.getenv("GEMINI_API_KEYS", os.getenv("GEMINI_API_KEY", ""))
    GEMINI_API_KEYS: list = [k.strip() for k in _raw_gemini_keys.split(",") if k.strip()]
    GEMINI_BASE_URL: str = "https://generativelanguage.googleapis.com/v1beta/openai/"

    GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")
    GROQ_BASE_URL: str = "https://api.groq.com/openai/v1"


    # Model priority list — agent tries each in order on rate-limit / error
    GROQ_MODELS: list = [
        "gemini-3.5-flash-lite",  # 1st choice: Google AI Studio (500 RPD, 15 RPM, high speed)
        "gemini-3.1-flash-lite",  # 2nd choice: Google AI Studio backup (500 RPD, 15 RPM)
        "gemini-3.8-flash",       # 3rd choice: Google AI Studio high reasoning
        "openai/gpt-oss-120b",    # 4th choice: Groq - Best quality fallback
        "openai/gpt-oss-20b",     # 5th choice: Groq - Ultra-fast emergency fallback
    ]

    # Primary model (also readable via LLM_MODEL env var override)
    LLM_MODEL: str = os.getenv("LLM_MODEL", "gemini-3.5-flash-lite")

    LLM_MAX_TOKENS: int = 2000

    # ── Business rules ────────────────────────────────────────────────────────
    URGENCY_HOT_DAYS: int = 2
    URGENCY_WARM_DAYS: int = 5
    URGENCY_COOL_DAYS: int = 7
    DEFAULT_SCAN_DAYS: int = 7

    # Chroma collection names
    COLLECTION_CUSTOMERS: str = "customer_profiles"
    COLLECTION_CAMPAIGNS: str = "campaign_history"
    COLLECTION_PRODUCTS: str = "product_profiles"


settings = Settings()
