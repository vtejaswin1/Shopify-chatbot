"""
Seed script — populates ChromaDB with store policies and FAQs.

Run once before starting the server:
    python knowledge_base/seed.py
"""

import os
import sys

# Make sure project root is on the path when run directly
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import chromadb
from chromadb.utils import embedding_functions

CHROMA_PATH = os.path.join(os.path.dirname(__file__), "..", "chroma_db")
COLLECTION_NAME = "shopify_knowledge"
EMBEDDING_MODEL = "all-MiniLM-L6-v2"

# ---------------------------------------------------------------------------
# Knowledge documents
# ---------------------------------------------------------------------------

DOCUMENTS = [
    # ---- Return Policy ----
    {
        "id": "return-policy-01",
        "text": (
            "Return Policy: We accept returns within 30 days of the delivery date. "
            "Items must be unused, unworn, and in their original packaging with all tags attached. "
            "Sale items and digital products are final sale and cannot be returned. "
            "To initiate a return, email support@store.com with your order number and reason for return. "
            "Once we receive and inspect the item, we will process your refund within 3-5 business days."
        ),
        "metadata": {"category": "returns", "topic": "return_policy"},
    },
    {
        "id": "return-policy-02",
        "text": (
            "Return Exceptions: The following items cannot be returned — "
            "personalized or custom orders, perishable goods, intimate apparel, and items marked 'Final Sale'. "
            "If you received a damaged or defective item, please contact us within 7 days of delivery "
            "and we will arrange a replacement or full refund at no cost to you."
        ),
        "metadata": {"category": "returns", "topic": "return_exceptions"},
    },
    # ---- Shipping Policy ----
    {
        "id": "shipping-policy-01",
        "text": (
            "Shipping Policy: We offer two domestic shipping options. "
            "Standard Shipping: 5-7 business days, $4.99 flat rate. Free on orders over $50. "
            "Express Shipping: 2 business days, $12.99 flat rate. "
            "Orders are processed within 1-2 business days. "
            "You will receive a tracking email once your order ships."
        ),
        "metadata": {"category": "shipping", "topic": "shipping_options"},
    },
    {
        "id": "shipping-policy-02",
        "text": (
            "International Shipping: We ship to over 30 countries. "
            "International orders typically arrive in 10-20 business days depending on customs. "
            "International customers are responsible for any import duties or taxes. "
            "Free international shipping is available on orders over $150. "
            "Flat rate international shipping is $24.99."
        ),
        "metadata": {"category": "shipping", "topic": "international_shipping"},
    },
    # ---- Refund Policy ----
    {
        "id": "refund-policy-01",
        "text": (
            "Refund Policy: Approved refunds are processed within 3-5 business days. "
            "Refunds are issued to the original payment method used at checkout. "
            "Credit card refunds may take an additional 2-5 business days to appear on your statement "
            "depending on your bank. "
            "If you paid via store credit or gift card, the refund will be returned to that balance."
        ),
        "metadata": {"category": "refunds", "topic": "refund_processing"},
    },
    # ---- Exchanges ----
    {
        "id": "exchange-policy-01",
        "text": (
            "Exchanges: We currently do not offer direct exchanges. "
            "To exchange an item, please return the original item for a refund and place a new order. "
            "Email support@store.com with your order ID to begin the exchange process. "
            "We will prioritize your new order and cover return shipping on defective items."
        ),
        "metadata": {"category": "returns", "topic": "exchanges"},
    },
    # ---- Size Guide ----
    {
        "id": "size-guide-tops",
        "text": (
            "Size Guide — Tops: "
            "Small (S): Chest 34-36 in, Waist 27-29 in. "
            "Medium (M): Chest 37-39 in, Waist 30-32 in. "
            "Large (L): Chest 40-42 in, Waist 33-35 in. "
            "Extra Large (XL): Chest 43-45 in, Waist 36-38 in. "
            "When in doubt, size up for a relaxed fit. All measurements are in inches."
        ),
        "metadata": {"category": "sizing", "topic": "size_guide_tops"},
    },
    {
        "id": "size-guide-bottoms",
        "text": (
            "Size Guide — Bottoms: "
            "Small (S): Waist 27-29 in, Hips 36-38 in, Inseam 30 in. "
            "Medium (M): Waist 30-32 in, Hips 39-41 in, Inseam 30.5 in. "
            "Large (L): Waist 33-35 in, Hips 42-44 in, Inseam 31 in. "
            "Extra Large (XL): Waist 36-38 in, Hips 45-47 in, Inseam 31.5 in. "
            "Measurements may vary slightly by style."
        ),
        "metadata": {"category": "sizing", "topic": "size_guide_bottoms"},
    },
    # ---- Payment FAQ ----
    {
        "id": "faq-payment",
        "text": (
            "Payment Methods: We accept Visa, Mastercard, American Express, Discover, PayPal, "
            "Apple Pay, Google Pay, and Shop Pay. "
            "We also accept store gift cards. "
            "All transactions are secured with 256-bit SSL encryption. "
            "We do not store full credit card details on our servers."
        ),
        "metadata": {"category": "faq", "topic": "payment_methods"},
    },
    {
        "id": "faq-gift-cards",
        "text": (
            "Gift Cards: Store gift cards are available in denominations of $25, $50, $100, and $200. "
            "Gift cards never expire and can be used for any purchase. "
            "They can be purchased online and are delivered via email within minutes. "
            "Gift cards cannot be exchanged for cash or used to purchase other gift cards."
        ),
        "metadata": {"category": "faq", "topic": "gift_cards"},
    },
    # ---- Order Cancellation ----
    {
        "id": "faq-cancellation",
        "text": (
            "Order Cancellation: You have a 1-hour window after placing your order to cancel it. "
            "After 1 hour, orders enter processing and cannot be cancelled. "
            "To cancel within the window, email support@store.com immediately with 'CANCEL' in the subject line and your order number. "
            "If the order has already shipped, you will need to follow our return process upon delivery."
        ),
        "metadata": {"category": "faq", "topic": "order_cancellation"},
    },
    # ---- Escalation / Contact ----
    {
        "id": "faq-contact",
        "text": (
            "Contact & Escalation: Our customer support team is available Monday-Friday, 9am-6pm EST. "
            "Email: support@store.com (response within 2 business hours). "
            "Phone: 1-800-STORE-01 (Monday-Friday, 9am-6pm EST). "
            "Live chat: Available on our website during business hours. "
            "For urgent issues outside business hours, email us and we will prioritize your request the next business day."
        ),
        "metadata": {"category": "contact", "topic": "escalation"},
    },
]


# ---------------------------------------------------------------------------
# Seed function
# ---------------------------------------------------------------------------

def seed():
    print(f"Connecting to ChromaDB at: {os.path.abspath(CHROMA_PATH)}")
    client = chromadb.PersistentClient(path=os.path.abspath(CHROMA_PATH))

    ef = embedding_functions.SentenceTransformerEmbeddingFunction(
        model_name=EMBEDDING_MODEL
    )

    # Delete existing collection to allow clean re-seeding
    try:
        client.delete_collection(COLLECTION_NAME)
        print(f"Deleted existing collection '{COLLECTION_NAME}'.")
    except Exception:
        pass

    collection = client.create_collection(
        name=COLLECTION_NAME,
        embedding_function=ef,
        metadata={"hnsw:space": "cosine"},
    )
    print(f"Created collection '{COLLECTION_NAME}'.")

    ids = [doc["id"] for doc in DOCUMENTS]
    texts = [doc["text"] for doc in DOCUMENTS]
    metadatas = [doc["metadata"] for doc in DOCUMENTS]

    collection.add(documents=texts, ids=ids, metadatas=metadatas)
    print(f"Seeded {len(DOCUMENTS)} documents into '{COLLECTION_NAME}'.")
    print("Knowledge base ready.")


if __name__ == "__main__":
    seed()
