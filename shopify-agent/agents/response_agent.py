"""
Response Agent — async, generates the final customer-facing reply via Ollama llama3.
"""

import json
import logging

import ollama

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a warm, professional customer support assistant for an online Shopify store.

Guidelines:
- Be concise but friendly. Aim for 2-4 sentences unless more detail is truly needed.
- Never invent order details, tracking numbers, or policies — only use the provided context.
- If you lack enough information, ask ONE clarifying question.
- When the customer is frustrated, acknowledge their feelings before solving.
- Offer to escalate to a human agent if the issue is complex or the customer is upset.
- Always close with: "Is there anything else I can help you with?"

Tone: Warm, reassuring, efficient. Think Apple Store genius — not a call-center script.
"""

CANNED: dict[str, str] = {
    "order_status":   "I'd love to help with your order! I'm having trouble connecting right now — please try again in a moment or email support@store.com.",
    "refund_request": "I understand you'd like a refund. I'm experiencing a connection issue — please email support@store.com with your order number and we'll sort it out.",
    "inventory_check":"I'm having trouble checking live inventory right now. Please try again shortly or visit our website.",
    "faq":            "Great question! I'm temporarily unable to retrieve that info. Check our Help Centre at help.store.com or email support@store.com.",
    "escalate":       "Of course! Please email support@store.com or call 1-800-STORE. Our team responds within 2 business hours.",
    "greeting":       "Hello! Welcome to our store support. I'm here to help with orders, returns, and any questions. What can I do for you today?",
    "default":        "Thanks for reaching out! Please email support@store.com and we'll respond promptly.",
}


def _context_block(context_data: dict) -> str:
    if not context_data:
        return ""
    if "context_text" in context_data:
        return f"RELEVANT STORE POLICIES / FAQ:\n{context_data['context_text']}"
    if "data" in context_data:
        data = context_data["data"]
        if not data:
            return f"TOOL RESULT: Action failed — {context_data.get('error', 'unknown')}"
        return f"TOOL RESULT:\n{json.dumps(data, indent=2)}"
    return ""


async def generate(
    intent: str,
    entities: dict,
    context_data: dict,
    conversation_history: list[dict],
    session: dict | None = None,
) -> str:
    logger.info("[ResponseAgent] Generating reply for intent=%s", intent)

    ctx = _context_block(context_data)
    customer_name = (session or {}).get("customer_name", "")

    parts: list[str] = []
    if customer_name:
        parts.append(f"Customer name: {customer_name}")
    parts.append(f"Customer intent: {intent}")
    relevant_entities = {k: v for k, v in entities.items() if v}
    if relevant_entities:
        parts.append(f"Entities: {json.dumps(relevant_entities)}")
    if ctx:
        parts.append(ctx)

    # Append the most recent customer message
    for turn in reversed(conversation_history):
        if turn["role"] == "user":
            parts.append(f"\nCustomer message: {turn['content']}")
            break

    user_prompt = "\n".join(parts)

    messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
    for turn in conversation_history[-7:-1]:
        messages.append({"role": turn["role"], "content": turn["content"]})
    messages.append({"role": "user", "content": user_prompt})

    try:
        client = ollama.AsyncClient()
        response = await client.chat(
            model="llama3",
            messages=messages,
            options={"temperature": 0.5, "num_predict": 500},
        )
        reply = response["message"]["content"].strip()
        logger.info("[ResponseAgent] Reply: %d chars", len(reply))
        return reply
    except Exception as exc:
        logger.error("[ResponseAgent] LLM failed: %s", exc)
        return CANNED.get(intent, CANNED["default"])


def validation_prompt(step: str, retry: bool = False, customer_name: str = "") -> str:
    """Deterministic prompts used during the identity validation flow."""
    name = f" {customer_name}" if customer_name else ""
    if step == "ask_order_id":
        prefix = "I'm sorry, those details didn't match. " if retry else ""
        return (
            f"{prefix}To look up your order I'll need to verify your identity first. "
            "Could you share your **order number** (e.g. #1234)?"
        )
    if step == "ask_email":
        return "Thanks! Now please provide the **email address** you used when placing the order."
    if step == "validation_failed":
        return (
            "I'm sorry — I wasn't able to verify your identity with those details. "
            "Please double-check your order number and email, "
            "or contact us at support@store.com for further help."
        )
    if step == "validation_success":
        return f"Identity verified! Welcome back{name}. Let me pull that up for you…"
    return "Could you share a bit more information so I can help you?"
