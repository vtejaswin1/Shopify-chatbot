"""
main.py — FastAPI entrypoint.

Startup:
  • Creates DB tables
  • Loads ShopifyClient for every connected merchant (cached in kafka.consumer)
  • Starts two Kafka consumer background tasks
  • Serves widget.js

WebSocket flow:
  Customer → ws://.../ws/{merchant_id}/{session_id}
           → message published to Kafka "customer-messages"
           → agent_pipeline_consumer runs the pipeline
           → publishes to "agent-responses"
           → ws_dispatcher_consumer puts reply into asyncio.Queue
           → WebSocket sends reply to browser
"""

import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from sqlalchemy import select

import kafka.producer as kprod
from db.session import AsyncSessionLocal, init_db
from db.models import ShopifyConnection
from kafka.consumer import (
    WS_QUEUES,
    agent_pipeline_consumer,
    register_shopify_client,
    ws_dispatcher_consumer,
)
from kafka.topics import CUSTOMER_MESSAGES
from routers import auth, knowledge, merchant, shopify_oauth
from shopify.client import ShopifyClient

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

# ── In-process session store (shared with kafka.consumer) ────────────────────
# session_id → { history, validated, customer_email, ... }
SESSIONS: dict[str, dict] = {}
SESSION_TTL = 30 * 60  # 30 min

WIDGET_JS_PATH = Path(__file__).parent / "widget" / "widget.js"
PORTAL_PATH    = Path(__file__).parent / "portal" / "index.html"


# ── Lifespan ──────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(_app: FastAPI):
    # ---- Startup ----
    logger.info("Starting up…")

    # 1. Create DB tables
    await init_db()
    logger.info("DB tables ready.")

    # 2. Pre-load ShopifyClient for every connected merchant
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(ShopifyConnection))
        connections = result.scalars().all()
        for conn in connections:
            client = ShopifyClient(conn.shop_domain, conn.access_token)
            register_shopify_client(str(conn.merchant_id), client)
            logger.info("Loaded Shopify client: merchant=%s shop=%s", conn.merchant_id, conn.shop_domain)

    # 3. Start Kafka producer
    try:
        producer = await kprod.get_producer()
        logger.info("Kafka producer ready.")
    except Exception as exc:
        logger.warning("Kafka not available (%s). Running without Kafka.", exc)
        producer = None

    # 4. Start consumer background tasks (only if Kafka is up)
    tasks = []
    if producer:
        tasks.append(asyncio.create_task(
            agent_pipeline_consumer(SESSIONS, producer),
            name="agent-pipeline-consumer",
        ))
        tasks.append(asyncio.create_task(
            ws_dispatcher_consumer(),
            name="ws-dispatcher-consumer",
        ))
        logger.info("Kafka consumers started.")

    yield  # ← app runs here

    # ---- Shutdown ----
    logger.info("Shutting down…")
    for t in tasks:
        t.cancel()
        try:
            await t
        except asyncio.CancelledError:
            pass
    await kprod.stop_producer()
    logger.info("Goodbye.")


# ── Rate limiter ──────────────────────────────────────────────────────────────

limiter = Limiter(key_func=get_remote_address, default_limits=["200/minute"])

# ── App ───────────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Shopify Support Assistant",
    version="2.0.0",
    lifespan=lifespan,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Routers
app.include_router(auth.router)
app.include_router(shopify_oauth.router)
app.include_router(merchant.router)
app.include_router(knowledge.router)


# ── Static files ──────────────────────────────────────────────────────────────

@app.get("/widget.js")
async def serve_widget():
    """Serve the self-injecting chat widget JavaScript."""
    if not WIDGET_JS_PATH.exists():
        return HTMLResponse("// widget.js not found", status_code=404, media_type="application/javascript")
    return FileResponse(WIDGET_JS_PATH, media_type="application/javascript")


@app.get("/portal", response_class=HTMLResponse)
@app.get("/portal/", response_class=HTMLResponse)
async def serve_portal():
    """Serve the merchant portal SPA."""
    if not PORTAL_PATH.exists():
        return HTMLResponse("<h1>Portal not found</h1>", status_code=404)
    return HTMLResponse(PORTAL_PATH.read_text())


# ── Session helpers ───────────────────────────────────────────────────────────

def _new_session(merchant_id: str) -> dict:
    return {
        "history": [],
        "validated": False,
        "customer_email": None,
        "customer_name": None,
        "pending_order_id": None,
        "validation_step": None,
        "validation_retries": 0,
        "last_active": time.time(),
        "pending_intent": None,
        "merchant_id": merchant_id,
    }


def _prune_sessions() -> None:
    now = time.time()
    expired = [k for k, s in SESSIONS.items() if now - s["last_active"] > SESSION_TTL]
    for k in expired:
        SESSIONS.pop(k, None)
        WS_QUEUES.pop(k, None)


# ── WebSocket endpoint ────────────────────────────────────────────────────────

@app.websocket("/ws/{merchant_id}/{session_id}")
async def ws_chat(websocket: WebSocket, merchant_id: str, session_id: str):
    """
    Real-time chat via WebSocket.

    Frame types sent from server:
      { "type": "connected",  "session_id": "..." }
      { "type": "typing" }
      { "type": "message",    "reply": "...", "intent": "...", "agent_used": "..." }
      { "type": "error",      "reply": "..." }
      { "type": "validation", "reply": "..." }   ← identity check in progress
    """
    await websocket.accept()
    _prune_sessions()

    # Ensure session exists
    if session_id not in SESSIONS:
        SESSIONS[session_id] = _new_session(merchant_id)

    # Register WS queue for this session
    queue: asyncio.Queue = asyncio.Queue()
    WS_QUEUES[session_id] = queue

    logger.info("[WS] Connected: merchant=%s session=%s", merchant_id, session_id)
    await websocket.send_json({"type": "connected", "session_id": session_id})

    # Check if Kafka is available — fall back to direct pipeline if not
    kafka_available = kprod._producer is not None

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                data = {"message": raw}

            message = data.get("message", "").strip()
            if not message:
                continue

            logger.info("[WS] Message from session=%s: %r", session_id, message[:80])

            # Send typing indicator immediately
            await websocket.send_json({"type": "typing"})

            if kafka_available:
                # ── Kafka path ──────────────────────────────────────────────
                await kprod.send_message(CUSTOMER_MESSAGES, {
                    "session_id":  session_id,
                    "merchant_id": merchant_id,
                    "message":     message,
                })
                # Wait for the response from the agent pipeline (via queue)
                try:
                    response = await asyncio.wait_for(queue.get(), timeout=90)
                    frame_type = "validation" if response.get("requires_action") else "message"
                    await websocket.send_json({"type": frame_type, **response})
                except asyncio.TimeoutError:
                    await websocket.send_json({
                        "type": "error",
                        "reply": "The response took too long. Please try again.",
                    })
            else:
                # ── Direct path (no Kafka) ──────────────────────────────────
                from kafka.consumer import _run_pipeline
                try:
                    response = await _run_pipeline(message, session_id, merchant_id, SESSIONS)
                    frame_type = "validation" if response.get("requires_action") else "message"
                    await websocket.send_json({"type": frame_type, **response})
                except Exception as exc:
                    logger.error("[WS] Direct pipeline error: %s", exc, exc_info=True)
                    await websocket.send_json({
                        "type": "error",
                        "reply": "Something went wrong. Please try again.",
                    })

    except WebSocketDisconnect:
        logger.info("[WS] Disconnected: session=%s", session_id)
    finally:
        WS_QUEUES.pop(session_id, None)


# ── Health ────────────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    kafka_ok = kprod._producer is not None
    return {
        "status": "ok",
        "version": "2.0.0",
        "kafka": "connected" if kafka_ok else "unavailable (direct mode)",
    }


# ── Dev entrypoint ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
