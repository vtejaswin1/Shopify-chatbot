"""
Planner Agent — intent classification + entity extraction (async Ollama).

Uses ollama.AsyncClient → llama3 to classify customer messages and extract entities.
Falls back to regex rules if LLM is unavailable.
"""

import json
import logging
import re
from typing import Any

import ollama

logger = logging.getLogger(__name__)

INTENTS = [
    "order_status",
    "refund_request",
    "inventory_check",
    "faq",
    "escalate",
    "greeting",
    "identity_validation",
]

VALIDATION_REQUIRED = {"order_status", "refund_request"}

SYSTEM_PROMPT = """You are an intent classifier and entity extractor for a Shopify customer support chatbot.

Given a customer message, respond with ONLY a single valid JSON object. No other text.

JSON schema:
{
  "intent": "<one of: order_status | refund_request | inventory_check | faq | escalate | greeting | identity_validation>",
  "entities": {
    "order_id": "<string with # prefix, or null>",
    "email": "<string, or null>",
    "product_name": "<string, or null>",
    "customer_name": "<string, or null>",
    "refund_reason": "<string, or null>"
  },
  "requires_validation": <true|false>,
  "confidence": <0.0-1.0>
}

Rules:
- requires_validation MUST be true for: order_status, refund_request
- Extract order IDs like #1234 or 1234 (always include # prefix)
- If intent is genuinely unclear, default to "faq"
- Output ONLY the JSON object, nothing else
"""


def _extract_json(text: str) -> dict:
    try:
        return json.loads(text.strip())
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            pass
    return {}


def _fallback_plan(message: str) -> dict:
    """Rule-based fallback when LLM is unavailable."""
    msg = message.lower()

    if any(w in msg for w in ["hello", "hi", "hey", "good morning", "good evening", "howdy"]):
        intent = "greeting"
    elif any(w in msg for w in ["refund", "money back", "return my money", "get my money"]):
        intent = "refund_request"
    elif any(w in msg for w in ["order", "where is", "tracking", "delivery", "shipped", "dispatch"]):
        intent = "order_status"
    elif any(w in msg for w in ["stock", "available", "inventory", "in stock", "have", "sizes"]):
        intent = "inventory_check"
    elif any(w in msg for w in ["human", "agent", "person", "speak to", "talk to", "escalate", "manager"]):
        intent = "escalate"
    else:
        intent = "faq"

    order_id = None
    email = None
    product_name = None
    refund_reason = None

    m = re.search(r"#?(\d{4,})", message)
    if m:
        order_id = f"#{m.group(1)}"

    m = re.search(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}", message)
    if m:
        email = m.group()

    return {
        "intent": intent,
        "entities": {
            "order_id": order_id,
            "email": email,
            "product_name": product_name,
            "customer_name": None,
            "refund_reason": refund_reason,
        },
        "requires_validation": intent in VALIDATION_REQUIRED,
        "confidence": 0.6,
        "source": "fallback",
    }


async def classify(
    message: str,
    conversation_history: list[dict] | None = None,
) -> dict[str, Any]:
    """
    Async intent classification.

    Args:
        message              : Raw customer message.
        conversation_history : Prior turns for context (last 4 used).

    Returns:
        { intent, entities, requires_validation, confidence, source }
    """
    logger.info("[Planner] Classifying: %r", message)

    messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]

    if conversation_history:
        for turn in conversation_history[-4:]:
            messages.append({"role": turn["role"], "content": turn["content"]})

    messages.append({"role": "user", "content": message})

    try:
        client = ollama.AsyncClient()
        response = await client.chat(
            model="llama3",
            messages=messages,
            options={"temperature": 0.1, "num_predict": 300},
        )
        raw = response["message"]["content"]
        logger.debug("[Planner] Raw LLM output: %s", raw)
        result = _extract_json(raw)
    except Exception as exc:
        logger.warning("[Planner] LLM failed (%s) — using rule-based fallback.", exc)
        return _fallback_plan(message)

    if not result or "intent" not in result:
        logger.warning("[Planner] Unparseable LLM output — using fallback.")
        return _fallback_plan(message)

    intent = result.get("intent", "faq")
    if intent not in INTENTS:
        intent = "faq"

    entities = result.get("entities") or {}
    if not isinstance(entities, dict):
        entities = {}

    plan = {
        "intent": intent,
        "entities": {
            "order_id":      entities.get("order_id"),
            "email":         entities.get("email"),
            "product_name":  entities.get("product_name"),
            "customer_name": entities.get("customer_name"),
            "refund_reason": entities.get("refund_reason"),
        },
        "requires_validation": intent in VALIDATION_REQUIRED,
        "confidence": float(result.get("confidence", 0.9)),
        "source": "llm",
    }

    logger.info(
        "[Planner] Intent=%s | Entities=%s | NeedsValidation=%s",
        plan["intent"],
        {k: v for k, v in plan["entities"].items() if v},
        plan["requires_validation"],
    )
    return plan
