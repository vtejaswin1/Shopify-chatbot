"""
Unit tests for the Planner Agent's rule-based fallback (no Ollama needed).
"""

import pytest
from agents.planner import _fallback_plan, VALIDATION_REQUIRED


@pytest.mark.parametrize("message,expected_intent", [
    ("Hi there!",                    "greeting"),
    ("Hello",                        "greeting"),
    ("Where is my order #1002?",     "order_status"),
    ("I want a refund please",       "refund_request"),
    ("Is the yoga mat in stock?",    "inventory_check"),
    ("I want to speak to a human",   "escalate"),
    ("What is your return policy?",  "faq"),
    ("Do you accept PayPal?",        "faq"),
])
def test_fallback_intent(message, expected_intent):
    plan = _fallback_plan(message)
    assert plan["intent"] == expected_intent


def test_fallback_extracts_order_id():
    plan = _fallback_plan("What happened to order #1234?")
    assert plan["entities"]["order_id"] == "#1234"


def test_fallback_extracts_email():
    plan = _fallback_plan("My email is alice@example.com")
    assert plan["entities"]["email"] == "alice@example.com"


def test_fallback_requires_validation_for_order_status():
    plan = _fallback_plan("where is my order")
    assert plan["requires_validation"] is True


def test_fallback_requires_validation_for_refund():
    plan = _fallback_plan("I want a refund")
    assert plan["requires_validation"] is True


def test_fallback_no_validation_for_faq():
    plan = _fallback_plan("what is your return policy?")
    assert plan["requires_validation"] is False


def test_fallback_confidence_is_float():
    plan = _fallback_plan("hello")
    assert isinstance(plan["confidence"], float)


def test_validation_required_set():
    assert "order_status" in VALIDATION_REQUIRED
    assert "refund_request" in VALIDATION_REQUIRED
    assert "faq" not in VALIDATION_REQUIRED
