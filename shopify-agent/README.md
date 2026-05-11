# Shopify Support Assistant

A production-ready, LLM-powered multi-agent customer support chatbot for Shopify merchants.
Customers chat via an embeddable widget; the system validates their identity, then routes to
the right agent (RAG for policies, Tool Agent for live order data).

---

## Architecture

```
Customer message
      │
      ▼
┌─────────────┐
│   Planner   │  Ollama llama3 — classifies intent, extracts entities
│  (planner)  │  Intents: order_status | refund_request | inventory_check
└──────┬──────┘           faq | escalate | greeting | identity_validation
       │
       ▼ requires_validation?
┌──────────────────┐     NO
│ Identity         │──────────────────────────────────────────┐
│ Validation Flow  │  Collect order_id + email (max 2 retries) │
│ (main.py)        │  Match against mock Shopify DB             │
└──────┬───────────┘                                           │
       │ validated                                             │
       ▼                                                       ▼
┌────────────┐                                        ┌──────────────┐
│ Tool Agent │  get_order / check_inventory /         │   RAG Agent  │
│            │  initiate_refund / get_customer        │  ChromaDB    │
└─────┬──────┘                                        └──────┬───────┘
      │                                                      │
      └────────────────────┬─────────────────────────────────┘
                           ▼
                  ┌─────────────────┐
                  │ Response Agent  │  Ollama llama3 — warm, professional reply
                  └────────┬────────┘
                           ▼
                      Customer reply
```

**Session memory** — in-memory dict keyed by UUID session_id:
- Stores conversation history, validated state, customer identity, pending intent.
- Sessions expire after 30 minutes of inactivity.

---

## Setup

### Prerequisites

- Python 3.11+
- [Ollama](https://ollama.com) installed and running

### 1. Install Python dependencies

```bash
cd shopify-agent
pip install -r requirements.txt
```

### 2. Pull the LLM model

```bash
ollama pull llama3
```

### 3. Seed the knowledge base

This creates the ChromaDB vector store with store policies and FAQs:

```bash
python knowledge_base/seed.py
```

Expected output:
```
Connecting to ChromaDB at: .../chroma_db
Deleted existing collection 'shopify_knowledge'.
Created collection 'shopify_knowledge'.
Seeded 12 documents into 'shopify_knowledge'.
Knowledge base ready.
```

### 4. Start the API server

```bash
uvicorn main:app --reload
```

Server runs at `http://localhost:8000`.
Interactive API docs: `http://localhost:8000/docs`

### 5. Open the chat widget

Open `widget/index.html` directly in any browser — no build step required.

---

## Embedding the Widget

Paste this snippet anywhere in your Shopify theme's HTML:

```html
<!-- Load the widget script -->
<script src="http://your-server/widget/index.html"></script>

<!-- Or simply add the mount point (widget bootstraps itself) -->
<div id="shopify-support-widget"
     data-merchant-id="123"
     data-api-url="http://localhost:8000">
</div>
```

| Data attribute      | Description                           |
|---------------------|---------------------------------------|
| `data-merchant-id`  | Your merchant ID (configures branding)|
| `data-api-url`      | Base URL of the FastAPI server        |

Widget configuration (store name, theme colour, welcome message) is fetched from
`POST /widget/config` at runtime — no hard-coding needed in the HTML.

---

## API Reference

### `POST /chat`

Main chat endpoint.

**Request**
```json
{
  "message": "Where is my order #1002?",
  "session_id": null
}
```

**Response**
```json
{
  "session_id": "3f8a2c1d-...",
  "reply": "To look up your order, I'll need to verify your identity first...",
  "intent": "identity_validation",
  "agent_used": "validation",
  "requires_action": true
}
```

---

### `POST /widget/config`

Returns merchant-specific widget configuration.

**Request**
```json
{ "merchant_id": "123" }
```

**Response**
```json
{
  "welcome_message": "Welcome to StyleHub! 👋 How can I help you today?",
  "store_name": "StyleHub",
  "theme_color": "#6C63FF"
}
```

---

### `GET /health`

```json
{ "status": "ok", "version": "1.0.0" }
```

---

## Example curl Requests

```bash
# 1. Start a conversation
curl -s -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Hi there!", "session_id": null}' | python -m json.tool

# 2. Ask about an order (triggers identity validation)
curl -s -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Where is my order #1002?", "session_id": "<session_id_from_step_1>"}' \
  | python -m json.tool

# 3. Provide order ID
curl -s -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "#1002", "session_id": "<session_id>"}' | python -m json.tool

# 4. Provide email to complete validation
curl -s -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "bob@example.com", "session_id": "<session_id>"}' | python -m json.tool

# 5. Ask a policy question (RAG agent)
curl -s -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "What is your return policy?", "session_id": "<session_id>"}' \
  | python -m json.tool

# 6. Check inventory
curl -s -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Is the Nike Air Max size 10 in stock?", "session_id": "<session_id>"}' \
  | python -m json.tool
```

---

## Mock Data Reference

### Orders

| Order | Email              | Status      | Item               |
|-------|--------------------|-------------|--------------------|
| #1001 | alice@example.com  | Delivered   | AirPods Pro        |
| #1002 | bob@example.com    | In Transit  | Nike Shoes Size 10 |
| #1003 | carol@example.com  | Processing  | Yoga Mat           |
| #1004 | alice@example.com  | Delivered   | Phone Case ✅ refundable |
| #1005 | dave@example.com   | Cancelled   | Laptop Stand       |

### Products (inventory)

| Product      | Variants                       |
|--------------|-------------------------------|
| Nike Air Max | Sizes 8-12, White & Black      |
| Yoga Mat     | Purple / Blue / Green          |
| AirPods Pro  | White (only 3 left in stock)   |

---

## Project Structure

```
shopify-agent/
├── main.py                     # FastAPI app + session management + routing
├── agents/
│   ├── planner.py              # Intent classification (Ollama llama3)
│   ├── rag_agent.py            # ChromaDB semantic search
│   ├── tool_agent.py           # Shopify API dispatcher
│   └── response_agent.py       # Final reply generation (Ollama llama3)
├── shopify_mock/
│   └── api.py                  # Hardcoded mock orders, inventory, refunds
├── knowledge_base/
│   └── seed.py                 # Populates ChromaDB with policies/FAQs
├── widget/
│   └── index.html              # Standalone embeddable chat widget
├── requirements.txt
└── README.md
```

---

## Troubleshooting

| Problem | Solution |
|---------|----------|
| `ollama: connection refused` | Run `ollama serve` in a separate terminal |
| `model 'llama3' not found` | Run `ollama pull llama3` |
| Empty RAG results | Run `python knowledge_base/seed.py` |
| CORS errors in browser | Ensure server is running and `api-url` matches |
| Session lost on refresh | `session_id` is in `localStorage` — check browser DevTools |
