"""
Shopify OAuth router.

GET /auth/install   → redirect merchant to Shopify consent screen
GET /auth/callback  → exchange code for token, store in DB, return embed snippet
"""

import logging
import os

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, RedirectResponse
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import Merchant, ShopifyConnection
from db.session import get_db
from kafka.consumer import register_shopify_client
from shopify.client import ShopifyClient
from shopify.oauth import (
    APP_URL,
    build_install_url,
    exchange_code_for_token,
    validate_callback,
)

router = APIRouter(prefix="/auth", tags=["shopify-oauth"])
logger = logging.getLogger(__name__)

SECRET_KEY = os.getenv("JWT_SECRET", "change-me-in-production-please")
ALGORITHM  = "HS256"


async def _merchant_from_token_param(
    _token: str = Query(None),
    db: AsyncSession = Depends(get_db),
) -> Merchant:
    """
    Accepts JWT via ?_token= query param.
    Browser redirects cannot set Authorization headers, so the portal
    passes the token in the URL for the /auth/install redirect only.
    """
    if not _token:
        raise HTTPException(status_code=401, detail="Missing _token query parameter.")
    try:
        payload = jwt.decode(_token, SECRET_KEY, algorithms=[ALGORITHM])
        merchant_id = payload.get("sub")
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token.")
    result = await db.execute(select(Merchant).where(Merchant.id == merchant_id))
    merchant = result.scalar_one_or_none()
    if not merchant:
        raise HTTPException(status_code=401, detail="Merchant not found.")
    return merchant


@router.get("/install")
async def install(
    shop: str = Query(..., description="mystore.myshopify.com"),
    merchant: Merchant = Depends(_merchant_from_token_param),
):
    """
    Step 1 — redirect merchant browser to Shopify consent screen.
    The merchant must be logged in (JWT required).
    """
    if not shop.endswith(".myshopify.com"):
        shop = f"{shop}.myshopify.com"

    try:
        url = build_install_url(shop, str(merchant.id))
    except ValueError as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    logger.info("[OAuth] Install redirect: merchant=%s shop=%s", merchant.id, shop)
    return RedirectResponse(url=url)


@router.get("/callback")
async def callback(
    shop: str = Query(...),
    code: str = Query(...),
    state: str = Query(...),
    hmac: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
    """
    Step 2 — Shopify redirects here after merchant approves.
    Validates HMAC, exchanges code for token, stores in DB.
    """
    params = {"shop": shop, "code": code, "state": state, "hmac": hmac}
    valid, merchant_id = validate_callback(params)
    if not valid:
        raise HTTPException(status_code=400, detail="Invalid OAuth callback (HMAC mismatch or bad nonce).")

    # Exchange code for access token
    access_token = await exchange_code_for_token(shop, code)
    if not access_token:
        raise HTTPException(status_code=500, detail="Failed to obtain access token from Shopify.")

    # Fetch shop name
    client = ShopifyClient(shop, access_token)
    shop_info = await client.get_shop()
    shop_name = shop_info.get("name", shop)

    # Upsert ShopifyConnection
    result = await db.execute(
        select(ShopifyConnection).where(ShopifyConnection.merchant_id == merchant_id)
    )
    conn = result.scalar_one_or_none()
    if conn:
        conn.shop_domain = shop
        conn.access_token = access_token
        conn.shop_name = shop_name
    else:
        conn = ShopifyConnection(
            merchant_id=merchant_id,
            shop_domain=shop,
            access_token=access_token,
            shop_name=shop_name,
        )
        db.add(conn)

    await db.flush()

    # Cache the client in memory for the agent pipeline
    register_shopify_client(str(merchant_id), client)

    logger.info("[OAuth] Connected: merchant=%s shop=%s", merchant_id, shop)

    # Return success page with embed snippet
    snippet = f'<script src="{APP_URL}/widget.js" data-merchant-id="{merchant_id}"></script>'
    return HTMLResponse(_success_page(shop_name, merchant_id, snippet))


def _success_page(shop_name: str, merchant_id: str, snippet: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8"/>
  <title>Connected ✓ — Shopify Support Assistant</title>
  <style>
    body {{ font-family: system-ui, sans-serif; background:#f4f6f9; display:flex;
            align-items:center; justify-content:center; min-height:100vh; margin:0 }}
    .card {{ background:#fff; border-radius:12px; padding:40px; max-width:600px; width:90%;
             box-shadow:0 4px 24px rgba(0,0,0,.08) }}
    h1 {{ color:#1a7f37; margin-top:0 }}
    .badge {{ background:#d4edda; color:#155724; padding:4px 12px; border-radius:20px; font-size:.85rem }}
    pre {{ background:#f8f9fa; border:1px solid #dee2e6; border-radius:8px;
           padding:16px; font-size:.8rem; overflow-x:auto; white-space:pre-wrap }}
    .copy-btn {{ background:#2C7BE5; color:#fff; border:none; padding:8px 20px;
                 border-radius:6px; cursor:pointer; font-size:.875rem; margin-top:8px }}
    .copy-btn:hover {{ background:#1a6bcf }}
    p {{ color:#555 }}
  </style>
</head>
<body>
  <div class="card">
    <h1>✓ Shopify Connected!</h1>
    <p><span class="badge">Store: {shop_name}</span></p>
    <p>Your store is now connected. Paste this snippet inside the <code>&lt;head&gt;</code>
       of your Shopify theme to activate the chat widget:</p>
    <pre id="snippet">{snippet}</pre>
    <button class="copy-btn" onclick="navigator.clipboard.writeText(document.getElementById('snippet').textContent);this.textContent='Copied!'">
      Copy Snippet
    </button>
    <hr style="margin:24px 0;border:none;border-top:1px solid #eee"/>
    <p style="font-size:.8rem;color:#aaa">Merchant ID: {merchant_id}</p>
    <p><a href="{APP_URL}/portal">← Go to Dashboard</a></p>
  </div>
</body>
</html>"""
