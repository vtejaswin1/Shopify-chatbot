"""
Two Kafka consumer loops that run as background asyncio tasks.

Loop 1 — agent_pipeline_consumer
  Reads from: customer-messages
  For each message: runs the full agent pipeline (planner → validation → tool/RAG → response)
  Writes to: agent-responses

Loop 2 — ws_dispatcher_consumer
  Reads from: agent-responses
  Finds the asyncio.Queue for the session's WebSocket connection
  Puts the reply into the queue so the WS handler can forward it to the browser
"""

import asyncio
import json
import logging
import os
from typing import TYPE_CHECKING

from aiokafka import AIOKafkaConsumer
from dotenv import load_dotenv

from kafka.topics import AGENT_RESPONSES, CUSTOMER_MESSAGES

if TYPE_CHECKING:
    pass

load_dotenv()

logger = logging.getLogger(__name__)
KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")

# session_key → asyncio.Queue   (populated by main.py's WebSocket handler)
WS_QUEUES: dict[str, asyncio.Queue] = {}

# merchant_id → ShopifyClient   (cached per merchant)
_SHOPIFY_CLIENTS: dict[str, object] = {}


# ─────────────────────────────────────────────────────────────────────────────
# ShopifyClient cache
# ─────────────────────────────────────────────────────────────────────────────

def register_shopify_client(merchant_id: str, client) -> None:
    _SHOPIFY_CLIENTS[merchant_id] = client


def get_shopify_client(merchant_id: str):
    return _SHOPIFY_CLIENTS.get(merchant_id)


# ─────────────────────────────────────────────────────────────────────────────
# Agent pipeline
# ─────────────────────────────────────────────────────────────────────────────

async def _run_pipeline(
    message: str,
    session_id: str,
    merchant_id: str,
    sessions: dict,
) -> dict:
    """
    Full agent pipeline for one customer message.
    Returns the payload that goes to agent-responses.
    """
    from agents import planner, rag_agent, tool_agent, response_agent

    # ---- Retrieve / create session ----
    session = sessions.get(session_id)
    if session is None:
        import time
        session = {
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
        sessions[session_id] = session

    import time
    session["last_active"] = time.time()
    session["history"].append({"role": "user", "content": message})
    if len(session["history"]) > 20:
        session["history"] = session["history"][-20:]

    shopify_client = get_shopify_client(merchant_id)

    # ---- Mid-validation flow ----
    if session.get("validation_step"):
        reply, agent_used, requires_action = await _validation_step(
            message, session, shopify_client
        )
        session["history"].append({"role": "assistant", "content": reply})
        return _response_payload(session_id, reply, session.get("pending_intent", "identity_validation"), agent_used, requires_action)

    # ---- Classify intent ----
    plan = await planner.classify(message, session["history"][:-1])
    intent: str = plan["intent"]
    entities: dict = plan["entities"]
    logger.info("[Pipeline] session=%s intent=%s", session_id, intent)

    # ---- Greeting fast path ----
    if intent == "greeting":
        name = session.get("customer_name", "")
        reply = (
            f"Hi{' ' + name if name else ''}! Welcome! I can help with orders, "
            "returns, refunds, product availability, and general questions. What can I do for you?"
        )
        session["history"].append({"role": "assistant", "content": reply})
        return _response_payload(session_id, reply, intent, "static", False)

    # ---- Escalate ----
    if intent == "escalate":
        reply = await response_agent.generate(intent, entities, {}, session["history"], session)
        session["history"].append({"role": "assistant", "content": reply})
        return _response_payload(session_id, reply, intent, "response_agent", False)

    # ---- Identity validation gate ----
    if plan["requires_validation"] and not session.get("validated"):
        session["pending_intent"] = intent
        if entities.get("order_id"):
            session["pending_order_id"] = entities["order_id"]
            session["validation_step"] = "awaiting_email"
            reply = response_agent.validation_prompt("ask_email")
        else:
            session["validation_step"] = "awaiting_order_id"
            reply = response_agent.validation_prompt("ask_order_id")
        session["history"].append({"role": "assistant", "content": reply})
        return _response_payload(session_id, reply, "identity_validation", "validation", True)

    # ---- Tool or RAG ----
    if intent in ("order_status", "refund_request", "inventory_check"):
        logger.info("[Pipeline] → ToolAgent (real=%s)", shopify_client is not None)
        context_data = await tool_agent.execute(intent, entities, session, shopify_client)
        agent_used = "tool_agent"
    else:
        logger.info("[Pipeline] → RAG")
        context_data = rag_agent.query(message, merchant_id=merchant_id)
        agent_used = "rag_agent"

    reply = await response_agent.generate(intent, entities, context_data, session["history"], session)
    session["history"].append({"role": "assistant", "content": reply})
    return _response_payload(session_id, reply, intent, agent_used, False)


async def _validation_step(message: str, session: dict, shopify_client) -> tuple[str, str, bool]:
    """Handle one step of the identity validation state machine."""
    import re
    from agents import response_agent, tool_agent

    step = session.get("validation_step")
    MAX_RETRIES = 2

    if step == "awaiting_order_id":
        m = re.search(r"#?(\d{4,})", message)
        if not m:
            session["validation_retries"] += 1
            if session["validation_retries"] >= MAX_RETRIES:
                session.update(validation_step=None, pending_intent=None)
                return response_agent.validation_prompt("validation_failed"), "validation", False
            return "I didn't catch a valid order number. Please provide it like #1234.", "validation", True

        session["pending_order_id"] = f"#{m.group(1)}"
        session["validation_step"] = "awaiting_email"
        session["validation_retries"] = 0
        return response_agent.validation_prompt("ask_email"), "validation", True

    if step == "awaiting_email":
        import re as _re
        m = _re.search(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}", message)
        if not m:
            session["validation_retries"] += 1
            if session["validation_retries"] >= MAX_RETRIES:
                session.update(validation_step=None, pending_intent=None)
                return response_agent.validation_prompt("validation_failed"), "validation", False
            return "Please provide the email address used at checkout.", "validation", True

        email = m.group()
        order_id = session["pending_order_id"]
        valid, result = await tool_agent.verify_identity(order_id, email, shopify_client)

        if valid:
            session.update(
                validated=True,
                customer_email=email,
                customer_name=result,
                validation_step=None,
                validation_retries=0,
            )
            pending_intent = session.pop("pending_intent", None) or "order_status"
            entities = {"order_id": order_id, "email": email}
            success_msg = response_agent.validation_prompt("validation_success", customer_name=result)
            tool_result = await tool_agent.execute(pending_intent, entities, session, shopify_client)
            from agents import response_agent as ra
            full = await ra.generate(pending_intent, entities, tool_result, session["history"], session)
            return f"{success_msg}\n\n{full}", "validation+tool", False
        else:
            session["validation_retries"] += 1
            if session["validation_retries"] >= MAX_RETRIES:
                session.update(validation_step=None, pending_intent=None, pending_order_id=None)
                return response_agent.validation_prompt("validation_failed"), "validation", False
            session.update(validation_step="awaiting_order_id", pending_order_id=None)
            return response_agent.validation_prompt("ask_order_id", retry=True), "validation", True

    session["validation_step"] = None
    return "Let's start over — what can I help you with?", "validation", False


def _response_payload(session_id, reply, intent, agent_used, requires_action) -> dict:
    return {
        "session_id": session_id,
        "reply": reply,
        "intent": intent,
        "agent_used": agent_used,
        "requires_action": requires_action,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Consumer task 1 — runs agent pipeline, produces to agent-responses
# ─────────────────────────────────────────────────────────────────────────────

async def agent_pipeline_consumer(sessions: dict, kafka_producer) -> None:
    consumer = AIOKafkaConsumer(
        CUSTOMER_MESSAGES,
        bootstrap_servers=KAFKA_BOOTSTRAP,
        group_id="agent-workers",
        value_deserializer=lambda v: json.loads(v.decode("utf-8")),
        auto_offset_reset="latest",
        enable_auto_commit=True,
    )
    await consumer.start()
    logger.info("[Kafka] agent-pipeline-consumer started.")
    try:
        async for msg in consumer:
            data = msg.value
            session_id = data.get("session_id", "")
            merchant_id = data.get("merchant_id", "")
            message = data.get("message", "")

            if not message:
                continue

            logger.info("[Pipeline] Processing session=%s merchant=%s", session_id, merchant_id)
            try:
                response = await _run_pipeline(message, session_id, merchant_id, sessions)
                await kafka_producer.send_and_wait(AGENT_RESPONSES, response)
            except Exception as exc:
                logger.error("[Pipeline] Error for session=%s: %s", session_id, exc, exc_info=True)
                # Send canned error response
                err = _response_payload(
                    session_id,
                    "I'm having a technical issue. Please try again or email support@store.com.",
                    "error", "system", False,
                )
                await kafka_producer.send_and_wait(AGENT_RESPONSES, err)
    finally:
        await consumer.stop()
        logger.info("[Kafka] agent-pipeline-consumer stopped.")


# ─────────────────────────────────────────────────────────────────────────────
# Consumer task 2 — dispatches agent-responses back to WebSocket queues
# ─────────────────────────────────────────────────────────────────────────────

async def ws_dispatcher_consumer() -> None:
    consumer = AIOKafkaConsumer(
        AGENT_RESPONSES,
        bootstrap_servers=KAFKA_BOOTSTRAP,
        group_id="ws-dispatcher",
        value_deserializer=lambda v: json.loads(v.decode("utf-8")),
        auto_offset_reset="latest",
        enable_auto_commit=True,
    )
    await consumer.start()
    logger.info("[Kafka] ws-dispatcher-consumer started.")
    try:
        async for msg in consumer:
            data = msg.value
            session_id = data.get("session_id", "")
            queue = WS_QUEUES.get(session_id)
            if queue:
                await queue.put(data)
                logger.debug("[WS Dispatcher] Dispatched to session=%s", session_id)
            else:
                logger.debug("[WS Dispatcher] No active WS for session=%s — discarding.", session_id)
    finally:
        await consumer.stop()
        logger.info("[Kafka] ws-dispatcher-consumer stopped.")
