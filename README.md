# Shopify AI Support Assistant

An end-to-end AI-powered customer support platform for Shopify merchants. Merchants connect their Shopify store, upload their policies and FAQs, and embed a single `<script>` tag into their storefront. Customers get instant, accurate answers about orders, refunds, and inventory — 24/7 — powered by a local LLM with no external API costs.

**Team:** Supradeep Chitumalla · Vishnu Swarup Pujari · Tejaswini Varampati
---

## Table of Contents

- [Project Overview](#project-overview)
- [Architecture](#architecture)
- [Features](#features)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [Prerequisites](#prerequisites)
- [How to Run](#how-to-run)
- [Running Tests](#running-tests)
- [API Endpoints](#api-endpoints)
- [Code Sources](#code-sources)

---

## Project Overview

Shopify merchants spend hours daily answering repetitive customer questions — order status, refunds, shipping, and product availability. This platform solves that by combining:

- **Multi-Agent LLM Pipeline** — four cooperating agents: Planner, RAG, Tool, and Response
- **Per-Merchant RAG** — isolated ChromaDB vector store per merchant, populated from uploaded PDFs, DOCX, and text files
- **Live Shopify Data** — real order lookups, inventory checks, and refund initiation via Shopify Admin REST API after OAuth connection
- **Deterministic Identity Validation** — a state machine (not the LLM) verifies customer identity before exposing any order data
- **Real-Time Chat** — WebSocket communication between the browser widget and the backend, with Kafka as the async message queue
- **One-Line Embed** — a single `<script>` tag injects the full chat widget into any Shopify theme

---

## Architecture

```
Customer Browser
      │  WebSocket /ws/{merchant_id}/{session_id}
      ▼
FastAPI Backend (Python 3.13)
      │
      ├── Kafka Topic: customer-messages
      │         │
      │         ▼
      │   Agent Pipeline Consumer
      │         │
      │    ┌────┴────────────────────────────┐
      │    ▼           ▼              ▼       ▼
      │  Planner    RAG Agent     Tool Agent  Response Agent
      │  (llama3)  (ChromaDB)   (Shopify API)  (llama3)
      │         │
      ├── Kafka Topic: agent-responses
      │         │
      │   WS Dispatcher → asyncio.Queue → WebSocket → Browser
      │
      └── PostgreSQL (Merchants · ShopifyConnections · KnowledgeDocs)
```

**Data flow:**
1. Customer types a message in the embedded widget
2. Browser sends it over WebSocket to FastAPI
3. FastAPI publishes to Kafka `customer-messages` topic
4. `agent_pipeline_consumer` picks it up and runs the 4-agent pipeline
5. Planner classifies intent → RAG retrieves relevant knowledge chunks → Tool Agent calls Shopify API → Response Agent generates reply
6. Reply is published to Kafka `agent-responses` topic
7. `ws_dispatcher_consumer` puts the reply into the session's `asyncio.Queue`
8. WebSocket handler sends the reply to the browser

---

## Features

- Merchant registration and login with JWT authentication
- Shopify OAuth 2.0 integration — HMAC-SHA256 validated callbacks, permanent access token storage
- Knowledge base management — upload PDF, DOCX, TXT files or paste raw text; chunked and embedded per merchant
- Real-time chat widget — self-injecting JavaScript, WebSocket with exponential backoff reconnection
- Identity validation state machine — order ID + email verification against Shopify before exposing any data
- Per-merchant ChromaDB vector isolation — zero cross-tenant data leakage
- Kafka-based async pipeline — decouples chat from processing; falls back to direct mode if Kafka is unavailable
- Rate limiting — 200 requests/minute per IP via slowapi
- Mock Shopify fallback — develop and demo without a live Shopify store

---

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Backend | FastAPI, Python 3.13, uvicorn |
| LLM | Ollama + llama3 (local, AsyncClient) |
| Vector DB | ChromaDB + sentence-transformers (all-MiniLM-L6-v2) |
| Message Queue | Apache Kafka (Confluent 7.7.1, KRaft mode) |
| Database | PostgreSQL 15 + SQLAlchemy async ORM + Alembic |
| Auth | JWT (python-jose) + bcrypt |
| Shopify | OAuth 2.0 + Admin REST API (httpx) |
| Infra | Docker Compose, slowapi rate limiting |
| Testing | pytest + pytest-asyncio |

---

## Project Structure

```
shopify-chatbot/
├── shopify-agent/
│   ├── main.py                  # FastAPI app, WebSocket handler, lifespan
│   ├── requirements.txt
│   ├── Dockerfile
│   ├── docker-compose.yml
│   ├── alembic.ini
│   ├── .env.example
│   ├── agents/
│   │   ├── planner.py           # Intent classification (llama3 + regex fallback)
│   │   ├── rag_agent.py         # ChromaDB semantic search
│   │   ├── tool_agent.py        # Shopify API dispatcher
│   │   └── response_agent.py    # Final reply generation (llama3)
│   ├── alembic/
│   │   ├── env.py               # Async Alembic environment
│   │   └── versions/            # Migration scripts
│   ├── db/
│   │   ├── models.py            # Merchant, ShopifyConnection, KnowledgeDoc
│   │   └── session.py           # Async engine, session factory, get_db
│   ├── kafka/
│   │   ├── consumer.py          # agent_pipeline_consumer, ws_dispatcher_consumer
│   │   ├── producer.py          # Kafka producer
│   │   └── topics.py            # Topic name constants
│   ├── routers/
│   │   ├── auth.py              # /auth/register, /auth/login, /auth/me
│   │   ├── merchant.py          # /merchant/config, /merchant/status
│   │   ├── knowledge.py         # /knowledge/upload, /knowledge/text, /knowledge/docs
│   │   └── shopify_oauth.py     # /auth/install, /auth/callback
│   ├── shopify/
│   │   ├── client.py            # Shopify Admin REST API (httpx)
│   │   └── oauth.py             # OAuth helpers, HMAC validation
│   ├── shopify_mock/
│   │   └── api.py               # Mock Shopify API for development
│   ├── portal/
│   │   └── index.html           # Merchant portal SPA
│   ├── widget/
│   │   └── widget.js            # Self-injecting chat widget
│   └── tests/
│       ├── test_mock_api.py         # 18 Shopify API tests
│       ├── test_planner_fallback.py # 15 intent classifier tests
│       └── test_rag_chunker.py      # 5 chunker tests
└── README.md
```

---

## Prerequisites

Make sure the following are installed before running:

- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (for Kafka + PostgreSQL)
- [Python 3.11+](https://www.python.org/downloads/)
- [Ollama](https://ollama.com/) (for running llama3 locally)

---

## How to Run

### Step 1 — Clone the repository

```bash
git clone <your-repo-url>
cd shopify-chatbot/shopify-agent
```

### Step 2 — Set up environment variables

```bash
cp .env.example .env
```

Open `.env` and fill in:

```env
DATABASE_URL=postgresql+asyncpg://shopbot:shopbot@localhost:5432/shopbot
KAFKA_BOOTSTRAP_SERVERS=localhost:29092
JWT_SECRET=change-me-to-a-long-random-secret
SHOPIFY_API_KEY=your_shopify_api_key
SHOPIFY_API_SECRET=your_shopify_api_secret
APP_URL=http://localhost:8000
USE_MOCK_FALLBACK=true
```

> Set `USE_MOCK_FALLBACK=true` to run without a real Shopify store (uses realistic fake data).

### Step 3 — Start infrastructure (Kafka + PostgreSQL)

```bash
docker compose up -d
```

Wait about 15 seconds for Kafka and PostgreSQL to be ready.

### Step 4 — Create and activate Python virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate       # Mac/Linux
# .venv\Scripts\activate        # Windows
```

### Step 5 — Install dependencies

```bash
pip install -r requirements.txt
```

### Step 6 — Run database migrations

```bash
alembic upgrade head
```

### Step 7 — Start the LLM

```bash
ollama serve &
ollama pull llama3
```

### Step 8 — Start the server

```bash
uvicorn main:app --reload --port 8000
```

### Step 9 — Open the merchant portal

Visit `http://localhost:8000/portal` in your browser.

1. Register a merchant account
2. Upload a policy document (PDF, DOCX, or paste text)
3. Copy the embed snippet from the portal
4. Paste it into any HTML page to test the chat widget

### Step 10 — Test the chat widget

Paste this into any `.html` file and open it in a browser (replace `YOUR-MERCHANT-ID` with the UUID from the portal):

```html
<!DOCTYPE html>
<html>
<head>
  <script src="http://localhost:8000/widget.js" data-merchant-id="YOUR-MERCHANT-ID"></script>
</head>
<body>
  <h1>Test Store</h1>
</body>
</html>
```

---

## Running Tests

```bash
cd shopify-agent
source .venv/bin/activate
pytest tests/ -v
```

Expected output:
```
tests/test_mock_api.py          18 passed
tests/test_planner_fallback.py  15 passed
tests/test_rag_chunker.py        5 passed
============ 38 passed in X.XXs ============
```

---

## API Endpoints

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| POST | `/auth/register` | — | Create merchant account |
| POST | `/auth/login` | — | Login, returns JWT |
| GET | `/auth/me` | Bearer JWT | Current merchant profile |
| GET | `/auth/install` | ?_token=JWT | Start Shopify OAuth |
| GET | `/auth/callback` | — | Shopify OAuth callback |
| GET | `/merchant/config` | Bearer JWT | Get widget config |
| PUT | `/merchant/config` | Bearer JWT | Update theme / welcome message |
| GET | `/merchant/status` | Bearer JWT | Shopify status + embed snippet |
| POST | `/knowledge/upload` | Bearer JWT | Upload PDF/DOCX/TXT |
| POST | `/knowledge/text` | Bearer JWT | Paste raw text |
| GET | `/knowledge/docs` | Bearer JWT | List documents |
| DELETE | `/knowledge/docs/{id}` | Bearer JWT | Delete document |
| GET | `/widget.js` | — | Chat widget script |
| GET/POST | `/widget/config` | — | Public widget config |
| WS | `/ws/{merchant_id}/{session_id}` | — | Real-time chat |
| GET | `/health` | — | Health check |

Interactive API docs: `http://localhost:8000/docs`

---

## Code Sources

In accordance with academic integrity requirements, we declare the following:

**Code written by the team:**
- All agent logic — `agents/planner.py`, `agents/rag_agent.py`, `agents/tool_agent.py`, `agents/response_agent.py`
- All API routers — `routers/auth.py`, `routers/merchant.py`, `routers/knowledge.py`, `routers/shopify_oauth.py`
- Database models and session management — `db/models.py`, `db/session.py`
- Kafka consumer and producer — `kafka/consumer.py`, `kafka/producer.py`
- Shopify client and OAuth — `shopify/client.py`, `shopify/oauth.py`
- Mock Shopify API — `shopify_mock/api.py`
- Chat widget — `widget/widget.js`
- Merchant portal SPA — `portal/index.html`
- All tests — `tests/`
- Alembic migration scripts — `alembic/versions/`
- Docker configuration — `Dockerfile`, `docker-compose.yml`

**Third-party libraries used (via pip):**
- [FastAPI](https://fastapi.tiangolo.com/) — web framework (MIT License)
- [Ollama Python](https://github.com/ollama/ollama-python) — LLM client (MIT License)
- [ChromaDB](https://github.com/chroma-core/chroma) — vector database (Apache 2.0)
- [sentence-transformers](https://www.sbert.net/) — text embeddings (Apache 2.0)
- [aiokafka](https://github.com/aio-libs/aiokafka) — async Kafka client (Apache 2.0)
- [SQLAlchemy](https://www.sqlalchemy.org/) — ORM (MIT License)
- [Alembic](https://alembic.sqlalchemy.org/) — database migrations (MIT License)
- [asyncpg](https://github.com/MagicStack/asyncpg) — async PostgreSQL driver (Apache 2.0)
- [python-jose](https://github.com/mpdavis/python-jose) — JWT handling (MIT License)
- [bcrypt](https://github.com/pyca/bcrypt/) — password hashing (Apache 2.0)
- [httpx](https://www.python-httpx.org/) — async HTTP client (BSD License)
- [pypdf](https://github.com/py-pdf/pypdf) — PDF text extraction (BSD License)
- [python-docx](https://python-docx.readthedocs.io/) — DOCX text extraction (MIT License)
- [slowapi](https://github.com/laurentS/slowapi) — rate limiting (MIT License)
- [pytest](https://pytest.org/) — testing framework (MIT License)