# 🛒 Retail Expiry Campaigner

AI-driven campaign decision system for clearing expiring grocery store inventory.
Combines **GraphRAG (Neo4j + ChromaDB)**, **MCP-style tool execution**, and an **LLM Strategy Agent** with multi-provider fallbacks to generate margin-safe, personalized marketing actions for customer × product pairs.

---

## 🛠️ Technology Stack

| Layer | Component | Details |
|---|---|---|
| **Relational Database** | PostgreSQL 15 | Customers, inventory records, campaign logs, daily budget ledger |
| **Graph Database** | Neo4j 5 (Bolt) | Customer-product purchase graphs, category affinities, campaign response history |
| **Vector Database** | ChromaDB | Semantic embeddings for customer profiles, product descriptions, past campaign logs |
| **Embeddings** | `sentence-transformers/all-MiniLM-L6-v2` | Local embeddings; pre-computed and reused across similarity lookups |
| **LLM Provider** | Google Gemini / Groq | Primary: `gemini-3.5-flash-lite` via OpenAI compatibility API; Fallback: `gemini-3.1-flash-lite`, `gemini-3.8-flash`, `openai/gpt-oss-120b`, `openai/gpt-oss-20b` |
| **Agent Architecture** | MCP Tool Loop | Structured asynchronous tool pipeline with error isolation and token trimming |
| **UI Dashboard** | Streamlit | 3-tab interface with live agent log streaming, budget tracking, and outcome actions |
| **Orchestration** | Docker Compose | Multi-container setup (Postgres, Neo4j, ChromaDB, Streamlit App) |

---

## 📐 System Architecture & Flow

```
┌────────────────────────────────────────────────────────┐
│               Streamlit UI / User Trigger              │
└───────────────────────────┬────────────────────────────┘
                            │
                            ▼
┌────────────────────────────────────────────────────────┐
│            Campaign Runner (runner.py)                 │
│  1. scan_expiring_inventory (within cutoff days)       │
│  2. find_relevant_customers via GraphRAG:              │
│     - Neo4j: Customer-category affinity traversal      │
│     - ChromaDB: Semantic profile matching              │
│     - Composite ranking (affinity × loyalty × accept)  │
└───────────────────────────┬────────────────────────────┘
                            │ (Customer × Product pairs)
                            ▼
┌────────────────────────────────────────────────────────┐
│            Strategy Agent (strategy_agent.py)          │
│                                                        │
│  Tool 1: build_strategy_inputs (Async parallelized)    │
│    ├── Postgres: Customer profile & product margins    │
│    ├── Neo4j: Purchase graph & customer campaign logs  │
│    ├── ChromaDB: Pre-computed vector similarity RAG    │
│    └── Budget Manager: Active budget & rationing status│
│                                                        │
│  Tool 2: decide_campaign_strategy                      │
│    └── LLM reasoning against business constraints:     │
│        - Fatigue check (SKIP if fatigue ≥ 8)           │
│        - Margin preservation (NOTIFY_ONLY for GOLD)    │
│        - Discount calibration & 80% budget rationing   │
│                                                        │
│  Tool 3: write_campaign_record                         │
│    ├── Postgres: Insert CampaignLog (PENDING)          │
│    ├── Neo4j: MERGE Campaign node & RECEIVED edge      │
│    ├── ChromaDB: Upsert campaign vector document       │
│    └── Budget: Reserve discount amount & clear cache   │
│                                                        │
│  Tool 4: render_campaign_payload                       │
│    └── Formats structured output for UI presentation   │
└───────────────────────────┬────────────────────────────┘
                            │
                            ▼
┌────────────────────────────────────────────────────────┐
│               Outcome Update Lifecycle                 │
│  User accepts, rejects, or ignores in UI:              │
│  - Neo4j: Updates Campaign node and RECEIVED edge      │
│  - Postgres: Updates log outcome and customer fatigue  │
│  - ChromaDB: Updates outcome metadata for future RAG   │
│  - Budget: Reconciles spent vs reserved balance        │
└────────────────────────────────────────────────────────┘
```

---

## 💰 Store Budget & Rationing Engine

The system includes a daily discount budget manager (`backend/budget/manager.py`):
- **Base Budget & Rollover**: Maintains a daily store budget plus unspent funds rolled over from preceding days.
- **Reserved vs. Spent**: Pending campaigns reserve discount funds; accepted campaigns commit them as spent; rejected or ignored campaigns release reserved funds.
- **80% Consumption Constraint**: If ≥ 80% of the total budget is consumed, the engine activates rationing: discounts are strictly reserved for **🔴 HOT items (≤ 2 days to expiry)**. All **WARM** and **COOL** inventory pairs are downgraded to **NOTIFY_ONLY (0% discount)** to prevent margin burn.
- **0% Balance Floor**: If the budget reaches zero, all offers default to `NOTIFY_ONLY`.

---

## 🗂️ Project Structure

```
retail-expiry-campaigner/
├── docker-compose.yml              # Defines postgres, neo4j, chromadb, app
├── Dockerfile                      # Python 3.11 container for application
├── requirements.txt                # Python dependencies
├── .env                            # Environment configuration (API keys & endpoints)
├── README.md                       # System documentation
│
├── backend/
│   ├── config.py                   # Central settings, DB URLs, model fallback priority
│   │
│   ├── db/
│   │   ├── models.py               # SQLAlchemy ORM models (Customer, Inventory, etc.)
│   │   ├── postgres.py             # Async & sync PostgreSQL engine sessions
│   │   ├── neo4j.py                # Async Neo4j driver and Cypher executor
│   │   └── chromadb.py             # ChromaDB HTTP client configuration
│   │
│   ├── budget/
│   │   └── manager.py              # Budget ledger, rollover, reservations & rationing
│   │
│   ├── graph/
│   │   └── graph_rag.py            # Cypher traversal, affinity scoring, GraphRAG pipeline
│   │
│   ├── rag/
│   │   ├── embedder.py             # SentenceTransformer wrapper & text serializers
│   │   └── retriever.py            # Vector collection retrieval with outcome filters
│   │
│   ├── mcp/
│   │   └── tools.py                # MCP tool implementations (scan, build, decide, write)
│   │
│   ├── agent/
│   │   ├── strategy_agent.py       # Async LLM agent loop, tool dispatch, model fallback
│   │   └── prompts.py              # System prompt and tool guides
│   │
│   ├── campaign/
│   │   └── runner.py               # Orchestrator for batch scanning and agent runs
│   │
│   └── seed/
│       ├── seed_postgres.py        # Seeds 15 customers, 10 products, 30 past campaigns
│       ├── seed_neo4j.py           # Populates graph nodes, categories, and relationships
│       └── seed_chromadb.py        # Generates vector embeddings for profiles & history
│
├── frontend/
│   └── app.py                      # Streamlit application:
│                                   #  - Tab 1: Inventory Dashboard & Urgency Tiers
│                                   #  - Tab 2: Run Campaign Agent (with live streaming)
│                                   #  - Tab 3: Campaign Results & Outcome Action Buttons
│
└── scripts/
    ├── init_db.py                  # Database initialization and seeding script
    ├── fact_check_lifecycle.py     # End-to-end verification of Neo4j & agent updates
    ├── verify_neo4j.py             # Verifies node and edge counts in Neo4j
    ├── test_gemini_models.py       # Diagnostic script for checking model availability
    └── test_neo4j_write.py         # Threaded driver test for Neo4j write operations
```

---

## 🚀 Getting Started

### 1. Prerequisites
- Docker and Docker Compose installed.
- Google AI Studio API key (`GEMINI_API_KEY`) and/or Groq API key (`GROQ_API_KEY`).

### 2. Configure Environment
Create or edit `.env` in the project root:

```env
# Relational DB
POSTGRES_URL=postgresql://admin:admin123@localhost:5432/retail_campaigner

# Graph DB
NEO4J_URL=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=neo4j123

# Vector DB
CHROMADB_HOST=localhost
CHROMADB_PORT=8000

# LLM Configuration
GEMINI_API_KEY=your_gemini_api_key
GROQ_API_KEY=your_groq_api_key
LLM_MODEL=gemini-3.5-flash-lite
```

### 3. Launch via Docker Compose

Run all services with a single command:

```bash
docker compose up --build -d
```

This starts:
1. **PostgreSQL** on `localhost:5432`
2. **Neo4j** on `localhost:7474` (browser) and `localhost:7687` (Bolt)
3. **ChromaDB** on `localhost:8000`
4. **App (Streamlit)** on `localhost:8501`

### 4. Initialize and Seed Databases

Inside the running application container:

```bash
docker exec -it retail-expiry-campaigner-app-1 python -m scripts.init_db
```

This creates tables, loads initial inventory and customer personas, constructs the Neo4j graph relationships, and embeds semantic vectors.

### 5. Access the Application

- **Streamlit Dashboard**: [http://localhost:8501](http://localhost:8501)
- **Neo4j Browser**: [http://localhost:7474](http://localhost:7474) (Credentials: `neo4j` / `neo4j123`)

---

## 🔍 Verification & Testing

To run the automated verification script testing the campaign lifecycle across Neo4j and the Agent:

```bash
docker exec -it retail-expiry-campaigner-app-1 python -m scripts.fact_check_lifecycle
```

This script verifies:
1. Insertion of a campaign with `PENDING` state in Neo4j.
2. Immediate update of node and relationship outcomes when user feedback is provided.
3. Accurate ingestion of updated outcomes into subsequent `build_strategy_inputs` queries.

---

## ⚙️ Strategy Framework

1. **SKIP**:
   - Triggered if `campaign_fatigue_score >= 8` or recent history shows consecutive `REJECTED` outcomes.
2. **NOTIFY_ONLY**:
   - Triggered for `GOLD` tier customers with low price sensitivity and high acceptance history (preserves margin without unnecessary discounting).
   - Triggered for all items if daily discount budget is depleted or restricted under rationing rules.
3. **DISCOUNT_OFFER**:
   - Base discount aligned with customer's historical threshold.
   - Urgency adjustments: `+5-8%` for **HOT** (≤ 2 days), `+2-4%` for **WARM** (3-5 days).
   - Hard capped at product `max_discount_pct` to prevent negative margin.
