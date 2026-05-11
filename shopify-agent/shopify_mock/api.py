"""
Mock Shopify API — hardcoded store data, no real DB.
Simulates: orders, inventory, refunds, customer lookup.
"""

from datetime import datetime, timedelta

# ---------------------------------------------------------------------------
# Mock data stores
# ---------------------------------------------------------------------------

ORDERS: dict = {
    "1001": {
        "order_id": "#1001",
        "email": "alice@example.com",
        "status": "Delivered",
        "items": [{"name": "AirPods Pro", "qty": 1, "price": 249.99}],
        "estimated_delivery": "December 10, 2024",
        "tracking_url": "https://tracking.example.com/1001",
        "delivered_at": "2024-12-10",
        "refund_eligible": False,  # delivered > 30 days ago
    },
    "1002": {
        "order_id": "#1002",
        "email": "bob@example.com",
        "status": "In Transit",
        "items": [{"name": "Nike Shoes Size 10", "qty": 1, "price": 120.00}],
        "estimated_delivery": (datetime.today() + timedelta(days=2)).strftime("%B %d, %Y"),
        "tracking_url": "https://tracking.example.com/1002",
        "delivered_at": None,
        "refund_eligible": False,
    },
    "1003": {
        "order_id": "#1003",
        "email": "carol@example.com",
        "status": "Processing",
        "items": [{"name": "Yoga Mat", "qty": 1, "price": 45.00}],
        "estimated_delivery": (datetime.today() + timedelta(days=5)).strftime("%B %d, %Y"),
        "tracking_url": None,
        "delivered_at": None,
        "refund_eligible": False,
    },
    "1004": {
        "order_id": "#1004",
        "email": "alice@example.com",
        "status": "Delivered",
        "items": [{"name": "Phone Case", "qty": 1, "price": 19.99}],
        "estimated_delivery": (datetime.today() - timedelta(days=10)).strftime("%B %d, %Y"),
        "tracking_url": "https://tracking.example.com/1004",
        "delivered_at": (datetime.today() - timedelta(days=10)).strftime("%Y-%m-%d"),
        "refund_eligible": True,  # within 30-day window
    },
    "1005": {
        "order_id": "#1005",
        "email": "dave@example.com",
        "status": "Cancelled",
        "items": [{"name": "Laptop Stand", "qty": 1, "price": 59.99}],
        "estimated_delivery": None,
        "tracking_url": None,
        "delivered_at": None,
        "refund_eligible": False,
    },
}

CUSTOMERS: dict = {
    "alice@example.com": {
        "name": "Alice Johnson",
        "email": "alice@example.com",
        "order_history": ["#1001", "#1004"],
    },
    "bob@example.com": {
        "name": "Bob Smith",
        "email": "bob@example.com",
        "order_history": ["#1002"],
    },
    "carol@example.com": {
        "name": "Carol White",
        "email": "carol@example.com",
        "order_history": ["#1003"],
    },
    "dave@example.com": {
        "name": "Dave Brown",
        "email": "dave@example.com",
        "order_history": ["#1005"],
    },
}

INVENTORY: dict = {
    "nike air max": {
        "product": "Nike Air Max",
        "variants": [
            {"size": "8",  "color": "White", "in_stock": True,  "qty": 12},
            {"size": "9",  "color": "White", "in_stock": True,  "qty": 8},
            {"size": "10", "color": "White", "in_stock": True,  "qty": 5},
            {"size": "11", "color": "White", "in_stock": False, "qty": 0},
            {"size": "12", "color": "White", "in_stock": True,  "qty": 3},
            {"size": "8",  "color": "Black", "in_stock": True,  "qty": 10},
            {"size": "9",  "color": "Black", "in_stock": True,  "qty": 7},
            {"size": "10", "color": "Black", "in_stock": False, "qty": 0},
            {"size": "11", "color": "Black", "in_stock": True,  "qty": 6},
            {"size": "12", "color": "Black", "in_stock": True,  "qty": 4},
        ],
    },
    "yoga mat": {
        "product": "Yoga Mat",
        "variants": [
            {"size": "Standard", "color": "Purple", "in_stock": True,  "qty": 25},
            {"size": "Standard", "color": "Blue",   "in_stock": True,  "qty": 18},
            {"size": "Standard", "color": "Green",  "in_stock": True,  "qty": 20},
        ],
    },
    "airpods pro": {
        "product": "AirPods Pro",
        "variants": [
            {"size": "One Size", "color": "White", "in_stock": True, "qty": 3},
        ],
    },
}

# Refund ledger (in-memory, grows during session)
_REFUNDS: dict = {}
_refund_counter = 5000


# ---------------------------------------------------------------------------
# API functions
# ---------------------------------------------------------------------------

def get_order(order_id: str, email: str) -> dict | None:
    """
    Look up an order by ID + email.
    Strips leading '#' from order_id for normalisation.
    Returns order dict on match, None on mismatch.
    """
    oid = order_id.lstrip("#")
    order = ORDERS.get(oid)
    if order is None:
        return None
    if order["email"].lower() != email.lower().strip():
        return None
    return dict(order)


def check_inventory(product_name: str) -> dict | None:
    """
    Returns inventory info for a product (fuzzy key match).
    Returns None when product not found.
    """
    key = product_name.lower().strip()
    # Exact match first
    if key in INVENTORY:
        return dict(INVENTORY[key])
    # Partial match
    for inv_key, data in INVENTORY.items():
        if key in inv_key or inv_key in key:
            return dict(data)
    return None


def initiate_refund(order_id: str, email: str, reason: str) -> dict:
    """
    Initiates a refund for an eligible order.
    Returns success/failure with refund_id or error message.
    """
    global _refund_counter
    oid = order_id.lstrip("#")
    order = ORDERS.get(oid)

    if order is None:
        return {"success": False, "error": "Order not found."}
    if order["email"].lower() != email.lower().strip():
        return {"success": False, "error": "Email does not match order."}
    if not order.get("refund_eligible", False):
        status = order["status"]
        if status == "Cancelled":
            return {"success": False, "error": "Order was already cancelled. Any charge will be voided automatically."}
        if status in ("Processing", "In Transit"):
            return {"success": False, "error": "Order is still being fulfilled. Please wait until delivery to request a refund."}
        return {"success": False, "error": "This order is not eligible for a refund (outside 30-day window or already refunded)."}

    _refund_counter += 1
    refund_id = f"REF-{_refund_counter}"
    eta = (datetime.today() + timedelta(days=4)).strftime("%B %d, %Y")

    _REFUNDS[refund_id] = {
        "order_id": f"#{oid}",
        "email": email,
        "reason": reason,
        "refund_id": refund_id,
        "eta": eta,
        "created_at": datetime.today().isoformat(),
    }

    # Mark order as no longer refund-eligible (idempotency)
    ORDERS[oid]["refund_eligible"] = False

    return {"success": True, "refund_id": refund_id, "eta": eta}


def get_customer(email: str) -> dict | None:
    """Returns customer profile or None."""
    return CUSTOMERS.get(email.lower().strip())


def validate_identity(order_id: str, email: str) -> tuple[bool, str]:
    """
    Returns (is_valid, customer_name | error_reason).
    Used by the identity validation flow.
    """
    oid = order_id.lstrip("#")
    order = ORDERS.get(oid)
    if order is None:
        return False, "order_not_found"
    if order["email"].lower() != email.lower().strip():
        return False, "email_mismatch"
    customer = get_customer(email)
    name = customer["name"] if customer else email.split("@")[0].capitalize()
    return True, name
