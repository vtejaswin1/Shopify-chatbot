"""
Tool Agent — async dispatcher that calls the real Shopify API (or mock fallback).

Each call receives a ShopifyClient instance bound to the merchant's credentials.
If no client is provided (dev mode), falls back to shopify_mock.
"""

import logging
import os
from typing import Any

logger = logging.getLogger(__name__)

USE_MOCK_FALLBACK = os.getenv("USE_MOCK_FALLBACK", "true").lower() == "true"


# ---------------------------------------------------------------------------
# Public async dispatcher
# ---------------------------------------------------------------------------

async def execute(
    intent: str,
    entities: dict,
    session: dict,
    shopify_client=None,          # shopify.client.ShopifyClient | None
) -> dict[str, Any]:
    """
    Dispatch to the correct Shopify API call based on intent.

    Args:
        intent         : Classified intent string.
        entities       : Extracted entities.
        session        : Current session (holds validated email, order_id).
        shopify_client : Bound ShopifyClient for the merchant. Falls back to
                         mock data when None and USE_MOCK_FALLBACK is true.

    Returns:
        { success, data, error, tool_called }
    """
    logger.info("[ToolAgent] intent=%s client=%s", intent, "real" if shopify_client else "mock")

    if shopify_client is None:
        if USE_MOCK_FALLBACK:
            return await _mock_execute(intent, entities, session)
        return _err("no_shopify_client", "none")

    if intent == "order_status":
        return await _order_status(entities, session, shopify_client)
    elif intent == "refund_request":
        return await _refund(entities, session, shopify_client)
    elif intent == "inventory_check":
        return await _inventory(entities, shopify_client)
    else:
        logger.warning("[ToolAgent] No tool for intent '%s'.", intent)
        return _err(f"no_tool_for:{intent}", "none")


# ---------------------------------------------------------------------------
# Real Shopify handlers
# ---------------------------------------------------------------------------

async def _order_status(entities: dict, session: dict, client) -> dict:
    order_id = entities.get("order_id") or session.get("pending_order_id")
    email    = session.get("customer_email") or entities.get("email")

    if not order_id or not email:
        return _err("missing_credentials", "get_order")

    order = await client.get_order(order_id, email)
    if order is None:
        logger.warning("[ToolAgent] Order not found: %s / %s", order_id, email)
        return _err("order_not_found", "get_order")

    logger.info("[ToolAgent] Order %s → status=%s", order_id, order["status"])
    return {"success": True, "data": order, "error": None, "tool_called": "get_order"}


async def _refund(entities: dict, session: dict, client) -> dict:
    order_id = entities.get("order_id") or session.get("pending_order_id")
    email    = session.get("customer_email") or entities.get("email")
    reason   = entities.get("refund_reason", "Customer request")

    if not order_id or not email:
        return _err("missing_credentials", "initiate_refund")

    result = await client.initiate_refund(order_id, reason)
    if result["success"]:
        logger.info("[ToolAgent] Refund initiated: %s", result.get("refund_id"))
    else:
        logger.warning("[ToolAgent] Refund failed: %s", result.get("error"))

    return {
        "success": result["success"],
        "data": result,
        "error": result.get("error") if not result["success"] else None,
        "tool_called": "initiate_refund",
    }


async def _inventory(entities: dict, client) -> dict:
    product_name = entities.get("product_name")
    if not product_name:
        return _err("missing_product_name", "check_inventory")

    inv = await client.check_inventory(product_name)
    if inv is None:
        return _err("product_not_found", "check_inventory")

    logger.info("[ToolAgent] Inventory for '%s' → %d variants.", product_name, len(inv.get("variants", [])))
    return {"success": True, "data": inv, "error": None, "tool_called": "check_inventory"}


# ---------------------------------------------------------------------------
# Identity validation — async wrapper used by main.py
# ---------------------------------------------------------------------------

async def verify_identity(
    order_id: str,
    email: str,
    shopify_client=None,
) -> tuple[bool, str]:
    """
    Returns (is_valid, customer_name | error_reason).
    Uses real Shopify client when available, falls back to mock.
    """
    if shopify_client is not None:
        return await shopify_client.validate_identity(order_id, email)

    if USE_MOCK_FALLBACK:
        from shopify_mock.api import validate_identity as mock_validate
        return mock_validate(order_id, email)

    return False, "no_shopify_client"


# ---------------------------------------------------------------------------
# Mock fallback (wraps synchronous mock API as async)
# ---------------------------------------------------------------------------

async def _mock_execute(intent: str, entities: dict, session: dict) -> dict:
    import asyncio
    from shopify_mock import api as mock

    if intent == "order_status":
        order_id = entities.get("order_id") or session.get("pending_order_id")
        email    = session.get("customer_email") or entities.get("email")
        if not order_id or not email:
            return _err("missing_credentials", "get_order")
        order = mock.get_order(order_id, email)
        if order is None:
            return _err("order_not_found", "get_order")
        return {"success": True, "data": order, "error": None, "tool_called": "get_order[mock]"}

    elif intent == "refund_request":
        order_id = entities.get("order_id") or session.get("pending_order_id")
        email    = session.get("customer_email") or entities.get("email")
        reason   = entities.get("refund_reason", "Customer request")
        if not order_id or not email:
            return _err("missing_credentials", "initiate_refund")
        result = mock.initiate_refund(order_id, email, reason)
        return {
            "success": result["success"],
            "data": result,
            "error": result.get("error") if not result["success"] else None,
            "tool_called": "initiate_refund[mock]",
        }

    elif intent == "inventory_check":
        product_name = entities.get("product_name")
        if not product_name:
            return _err("missing_product_name", "check_inventory")
        inv = mock.check_inventory(product_name)
        if inv is None:
            return _err("product_not_found", "check_inventory")
        return {"success": True, "data": inv, "error": None, "tool_called": "check_inventory[mock]"}

    return _err(f"no_tool_for:{intent}", "none")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _err(error: str, tool: str) -> dict:
    return {"success": False, "data": None, "error": error, "tool_called": tool}
