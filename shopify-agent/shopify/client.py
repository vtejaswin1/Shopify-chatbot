"""
Real Shopify Admin REST API client (async, httpx).

API version: 2024-01
Docs: https://shopify.dev/docs/api/admin-rest
"""

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

SHOPIFY_API_VERSION = "2024-01"
REQUEST_TIMEOUT = 15  # seconds


class ShopifyClient:
    """
    Async Shopify Admin API client tied to a single merchant.

    Args:
        shop_domain  : e.g. 'mystore.myshopify.com'
        access_token : Permanent OAuth access token (shpat_...)
    """

    def __init__(self, shop_domain: str, access_token: str) -> None:
        domain = shop_domain.strip().rstrip("/")
        if not domain.endswith(".myshopify.com"):
            domain = f"{domain}.myshopify.com"
        self.shop_domain = domain
        self.access_token = access_token
        self.base_url = f"https://{domain}/admin/api/{SHOPIFY_API_VERSION}"
        self._headers = {
            "X-Shopify-Access-Token": access_token,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    # ------------------------------------------------------------------
    # Store info
    # ------------------------------------------------------------------

    async def get_shop(self) -> dict:
        """Return basic shop info (name, email, currency, etc.)."""
        data = await self._get("/shop.json")
        return data.get("shop", {})

    # ------------------------------------------------------------------
    # Orders
    # ------------------------------------------------------------------

    async def get_order(self, order_id: str, email: str) -> dict | None:
        """
        Fetch a single order by ID and verify the email matches.

        Returns normalised order dict, or None if not found / email mismatch.
        """
        oid = order_id.lstrip("#")
        fields = "id,name,email,financial_status,fulfillment_status,line_items,fulfillments,created_at,cancelled_at,tags"
        data = await self._get(f"/orders/{oid}.json", params={"fields": fields})
        if not data or "order" not in data:
            logger.warning("[Shopify] Order %s not found.", oid)
            return None

        order = data["order"]
        if order.get("email", "").lower().strip() != email.lower().strip():
            logger.warning("[Shopify] Email mismatch for order %s.", oid)
            return None

        return self._normalise_order(order)

    async def get_orders_by_email(self, email: str, limit: int = 10) -> list[dict]:
        """Return recent orders for a customer email."""
        data = await self._get(
            "/orders.json",
            params={"email": email, "status": "any", "limit": limit},
        )
        return [self._normalise_order(o) for o in data.get("orders", [])]

    def _normalise_order(self, order: dict) -> dict:
        """Convert raw Shopify order to our internal format."""
        fulfillments = order.get("fulfillments", [])
        tracking_url = None
        if fulfillments:
            urls = fulfillments[-1].get("tracking_urls", [])
            if urls:
                tracking_url = urls[0]
            elif fulfillments[-1].get("tracking_url"):
                tracking_url = fulfillments[-1]["tracking_url"]

        # Map Shopify fulfillment_status → friendly status
        fs = order.get("fulfillment_status")
        cancelled = bool(order.get("cancelled_at"))
        if cancelled:
            status = "Cancelled"
        elif fs == "fulfilled":
            status = "Delivered"
        elif fs in ("in_transit", "out_for_delivery"):
            status = "In Transit"
        elif fs == "partial":
            status = "Partially Shipped"
        elif fs == "attempted_delivery":
            status = "Delivery Attempted"
        elif fs:
            status = fs.replace("_", " ").title()
        else:
            status = "Processing"

        items = [
            {
                "name": item.get("name"),
                "qty": item.get("quantity"),
                "price": float(item.get("price", 0)),
            }
            for item in order.get("line_items", [])
        ]

        # Estimate delivery (crude: 5-7 days from created_at if not fulfilled)
        estimated_delivery = None
        if fulfillments:
            # use last shipment
            ship_date = fulfillments[-1].get("created_at", "")
            if ship_date:
                from datetime import datetime, timedelta
                try:
                    dt = datetime.fromisoformat(ship_date.replace("Z", "+00:00"))
                    eta = dt + timedelta(days=5)
                    estimated_delivery = eta.strftime("%B %d, %Y")
                except Exception:
                    pass

        return {
            "order_id": order.get("name", f"#{order['id']}"),
            "email": order.get("email"),
            "status": status,
            "items": items,
            "estimated_delivery": estimated_delivery,
            "tracking_url": tracking_url,
            "financial_status": order.get("financial_status"),
            "created_at": order.get("created_at"),
            "refund_eligible": order.get("financial_status") in ("paid", "partially_refunded")
                               and not cancelled
                               and status not in ("Processing",),
        }

    # ------------------------------------------------------------------
    # Inventory / Products
    # ------------------------------------------------------------------

    async def check_inventory(self, product_name: str) -> dict | None:
        """
        Search products by title (partial match).
        Returns product + variants with inventory levels.
        """
        data = await self._get("/products.json", params={"title": product_name, "limit": 5})
        products = data.get("products", [])
        if not products:
            logger.warning("[Shopify] No products found for '%s'.", product_name)
            return None

        product = products[0]
        variants = []
        for v in product.get("variants", []):
            qty = v.get("inventory_quantity", 0)
            variants.append(
                {
                    "title": v.get("title", "Default"),
                    "sku": v.get("sku", ""),
                    "price": v.get("price"),
                    "in_stock": qty > 0,
                    "qty": qty,
                }
            )

        return {"product": product.get("title"), "variants": variants}

    # ------------------------------------------------------------------
    # Refunds
    # ------------------------------------------------------------------

    async def initiate_refund(self, order_id: str, reason: str) -> dict:
        """
        Create a full refund for an order.
        Shopify calculates the refund amount automatically.
        """
        oid = order_id.lstrip("#")

        # Fetch order first to get line item IDs
        data = await self._get(f"/orders/{oid}.json")
        if not data or "order" not in data:
            return {"success": False, "error": "Order not found."}

        order = data["order"]

        if order.get("financial_status") not in ("paid", "partially_refunded"):
            return {
                "success": False,
                "error": f"Order cannot be refunded (financial status: {order.get('financial_status')}).",
            }

        if order.get("cancelled_at"):
            return {"success": False, "error": "Order is already cancelled."}

        # Build refund line items
        refund_line_items = [
            {
                "line_item_id": item["id"],
                "quantity": item["quantity"],
                "restock_type": "return",
            }
            for item in order.get("line_items", [])
        ]

        payload = {
            "refund": {
                "currency": order.get("currency", "USD"),
                "note": reason,
                "refund_line_items": refund_line_items,
                "transactions": [
                    {
                        "parent_id": order.get("id"),
                        "amount": order.get("total_price"),
                        "kind": "refund",
                        "gateway": order.get("gateway", ""),
                    }
                ],
            }
        }

        result = await self._post(f"/orders/{oid}/refunds.json", json=payload)
        if "refund" in result:
            refund = result["refund"]
            from datetime import datetime, timedelta
            eta = (datetime.today() + timedelta(days=4)).strftime("%B %d, %Y")
            logger.info("[Shopify] Refund created: id=%s", refund.get("id"))
            return {"success": True, "refund_id": str(refund.get("id")), "eta": eta}

        errors = result.get("errors", result.get("error", "Refund failed."))
        logger.error("[Shopify] Refund error: %s", errors)
        return {"success": False, "error": str(errors)}

    # ------------------------------------------------------------------
    # Customers
    # ------------------------------------------------------------------

    async def get_customer(self, email: str) -> dict | None:
        """Look up a customer by email."""
        data = await self._get("/customers/search.json", params={"query": f"email:{email}", "limit": 1})
        customers = data.get("customers", [])
        if not customers:
            return None
        c = customers[0]
        return {
            "name": f"{c.get('first_name', '')} {c.get('last_name', '')}".strip(),
            "email": c.get("email"),
            "orders_count": c.get("orders_count", 0),
            "total_spent": c.get("total_spent"),
        }

    async def validate_identity(self, order_id: str, email: str) -> tuple[bool, str]:
        """
        Check if order_id + email match.
        Returns (True, customer_name) or (False, reason).
        """
        order = await self.get_order(order_id, email)
        if order is None:
            # distinguish "not found" vs "email mismatch"
            oid = order_id.lstrip("#")
            check = await self._get(f"/orders/{oid}.json", params={"fields": "id,email"})
            if "order" not in check:
                return False, "order_not_found"
            return False, "email_mismatch"

        # Try to get proper customer name
        customer = await self.get_customer(email)
        name = customer["name"] if customer and customer.get("name") else email.split("@")[0].capitalize()
        return True, name

    # ------------------------------------------------------------------
    # Low-level HTTP helpers
    # ------------------------------------------------------------------

    async def _get(self, path: str, params: dict | None = None) -> dict:
        url = f"{self.base_url}{path}"
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as http:
            try:
                r = await http.get(url, headers=self._headers, params=params)
                if r.status_code == 200:
                    return r.json()
                logger.error("[Shopify] GET %s → %s: %s", path, r.status_code, r.text[:200])
                return {}
            except Exception as exc:
                logger.error("[Shopify] GET %s exception: %s", path, exc)
                return {}

    async def _post(self, path: str, json: dict | None = None) -> dict:
        url = f"{self.base_url}{path}"
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as http:
            try:
                r = await http.post(url, headers=self._headers, json=json)
                if r.status_code in (200, 201):
                    return r.json()
                logger.error("[Shopify] POST %s → %s: %s", path, r.status_code, r.text[:200])
                try:
                    return r.json()
                except Exception:
                    return {"error": r.text}
            except Exception as exc:
                logger.error("[Shopify] POST %s exception: %s", path, exc)
                return {"error": str(exc)}
