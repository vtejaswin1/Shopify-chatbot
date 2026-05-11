"""
Unit tests for the mock Shopify API — no network, no DB required.
Run: .venv/bin/pytest tests/ -v
"""

import pytest
from shopify_mock.api import (
    check_inventory,
    get_order,
    initiate_refund,
    get_customer,
    validate_identity,
)


# ── get_order ─────────────────────────────────────────────────────────────────

def test_get_order_valid():
    order = get_order("#1002", "bob@example.com")
    assert order is not None
    assert order["status"] == "In Transit"
    assert order["order_id"] == "#1002"


def test_get_order_strips_hash():
    assert get_order("1002", "bob@example.com") is not None


def test_get_order_email_mismatch():
    assert get_order("#1002", "wrong@example.com") is None


def test_get_order_not_found():
    assert get_order("#9999", "nobody@example.com") is None


def test_get_order_case_insensitive_email():
    assert get_order("#1001", "ALICE@EXAMPLE.COM") is not None


# ── check_inventory ───────────────────────────────────────────────────────────

def test_inventory_exact_match():
    inv = check_inventory("yoga mat")
    assert inv is not None
    assert inv["product"] == "Yoga Mat"
    assert len(inv["variants"]) == 3


def test_inventory_partial_match():
    inv = check_inventory("airpods")
    assert inv is not None
    assert inv["product"] == "AirPods Pro"


def test_inventory_not_found():
    assert check_inventory("invisible unicorn") is None


def test_inventory_nike_has_multiple_variants():
    inv = check_inventory("Nike Air Max")
    assert inv is not None
    assert len(inv["variants"]) == 10


# ── initiate_refund ───────────────────────────────────────────────────────────

def test_refund_eligible_order():
    result = initiate_refund("#1004", "alice@example.com", "Changed mind")
    assert result["success"] is True
    assert result["refund_id"].startswith("REF-")
    assert "eta" in result


def test_refund_ineligible_in_transit():
    result = initiate_refund("#1002", "bob@example.com", "Want refund")
    assert result["success"] is False
    assert "error" in result


def test_refund_cancelled_order():
    result = initiate_refund("#1005", "dave@example.com", "Already cancelled")
    assert result["success"] is False


def test_refund_wrong_email():
    result = initiate_refund("#1004", "wrong@example.com", "test")
    assert result["success"] is False


# ── validate_identity ─────────────────────────────────────────────────────────

def test_validate_identity_success():
    valid, name = validate_identity("#1003", "carol@example.com")
    assert valid is True
    assert name == "Carol White"


def test_validate_identity_email_mismatch():
    valid, reason = validate_identity("#1003", "bob@example.com")
    assert valid is False
    assert reason == "email_mismatch"


def test_validate_identity_order_not_found():
    valid, reason = validate_identity("#0000", "alice@example.com")
    assert valid is False
    assert reason == "order_not_found"


# ── get_customer ──────────────────────────────────────────────────────────────

def test_get_customer_found():
    c = get_customer("alice@example.com")
    assert c is not None
    assert c["name"] == "Alice Johnson"
    assert "#1001" in c["order_history"]


def test_get_customer_not_found():
    assert get_customer("ghost@example.com") is None
