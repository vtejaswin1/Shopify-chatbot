"""
Shopify OAuth 2.0 helpers.

Flow:
  1. Merchant visits GET /auth/install?shop=mystore.myshopify.com&merchant_id=123
  2. Server redirects to Shopify consent URL
  3. Shopify POSTs back to GET /auth/callback?code=...&shop=...&hmac=...&state=...
  4. Server validates HMAC, exchanges code for permanent access token
  5. Token stored in MERCHANTS dict, merchant shown embed snippet
"""

import hashlib
import hmac as hmac_lib
import logging
import os
import urllib.parse

import httpx
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

SHOPIFY_API_KEY    = os.getenv("SHOPIFY_API_KEY", "")
SHOPIFY_API_SECRET = os.getenv("SHOPIFY_API_SECRET", "")
APP_URL            = os.getenv("APP_URL", "http://localhost:8000").rstrip("/")

# Permissions the app needs
SHOPIFY_SCOPES = ",".join([
    "read_orders",
    "write_orders",     # needed to create refunds
    "read_products",
    "read_inventory",
    "read_customers",
])


# ---- Nonce store (in-memory, expires after use) ----
_nonces: dict[str, str] = {}   # nonce -> merchant_id


def build_install_url(shop: str, merchant_id: str) -> str:
    """
    Build the Shopify OAuth consent URL for a merchant.

    Args:
        shop        : Shop domain, e.g. 'mystore.myshopify.com'
        merchant_id : Our internal merchant identifier

    Returns:
        URL to redirect the merchant to.
    """
    if not SHOPIFY_API_KEY:
        raise ValueError("SHOPIFY_API_KEY not set in environment.")

    import secrets
    nonce = secrets.token_urlsafe(16)
    _nonces[nonce] = merchant_id

    redirect_uri = f"{APP_URL}/auth/callback"
    params = {
        "client_id": SHOPIFY_API_KEY,
        "scope": SHOPIFY_SCOPES,
        "redirect_uri": redirect_uri,
        "state": nonce,
    }
    return f"https://{shop}/admin/oauth/authorize?{urllib.parse.urlencode(params)}"


def validate_callback(params: dict) -> tuple[bool, str]:
    """
    Validate the HMAC Shopify sends on the callback.

    Args:
        params: All query parameters from the callback request (as a plain dict).

    Returns:
        (valid: bool, merchant_id: str)
        merchant_id is empty string on failure.
    """
    params = dict(params)

    # Check nonce
    state = params.pop("state", None)
    merchant_id = _nonces.pop(state, None)
    if not merchant_id:
        logger.warning("[OAuth] Unknown or replayed nonce: %s", state)
        return False, ""

    # Validate HMAC
    received_hmac = params.pop("hmac", None)
    if not received_hmac:
        return False, ""

    # Build the message: sorted key=value pairs, excluding 'hmac'
    msg = "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    digest = hmac_lib.new(
        SHOPIFY_API_SECRET.encode("utf-8"),
        msg.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    if not hmac_lib.compare_digest(digest, received_hmac):
        logger.warning("[OAuth] HMAC mismatch for shop=%s", params.get("shop"))
        return False, ""

    return True, merchant_id


async def exchange_code_for_token(shop: str, code: str) -> str | None:
    """
    Exchange the temporary OAuth code for a permanent access token.

    Returns:
        access_token string, or None on failure.
    """
    url = f"https://{shop}/admin/oauth/access_token"
    payload = {
        "client_id": SHOPIFY_API_KEY,
        "client_secret": SHOPIFY_API_SECRET,
        "code": code,
    }
    async with httpx.AsyncClient(timeout=10) as client:
        try:
            r = await client.post(url, json=payload)
            if r.status_code == 200:
                token = r.json().get("access_token")
                logger.info("[OAuth] Token obtained for shop=%s", shop)
                return token
            logger.error("[OAuth] Token exchange failed: %s %s", r.status_code, r.text)
        except Exception as exc:
            logger.error("[OAuth] Token exchange exception: %s", exc)
    return None
