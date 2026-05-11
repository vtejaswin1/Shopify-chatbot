"""
Merchant config router.

GET  /merchant/config    → return current widget config
PUT  /merchant/config    → update store name, theme, welcome message
GET  /merchant/status    → shopify connection + knowledge doc count
GET  /widget/config      → public endpoint used by widget.js (no auth)
"""

import logging

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import KnowledgeDoc, Merchant, ShopifyConnection
from db.session import get_db
from routers.auth import require_merchant

router = APIRouter(tags=["merchant"])
logger = logging.getLogger(__name__)


# ── Schemas ────────────────────────────────────────────────────────────────────

class WidgetConfig(BaseModel):
    store_name: str
    theme_color: str
    welcome_message: str


class UpdateConfigRequest(BaseModel):
    store_name: str | None = None
    theme_color: str | None = None
    welcome_message: str | None = None


class MerchantStatus(BaseModel):
    merchant_id: str
    store_name: str
    shopify_connected: bool
    shop_domain: str | None
    shop_name: str | None
    knowledge_doc_count: int
    embed_snippet: str


# ── Protected endpoints ────────────────────────────────────────────────────────

@router.get("/merchant/config", response_model=WidgetConfig)
async def get_config(merchant: Merchant = Depends(require_merchant)):
    return WidgetConfig(
        store_name=merchant.store_name,
        theme_color=merchant.theme_color,
        welcome_message=merchant.welcome_message,
    )


@router.put("/merchant/config", response_model=WidgetConfig)
async def update_config(
    body: UpdateConfigRequest,
    merchant: Merchant = Depends(require_merchant),
    db: AsyncSession = Depends(get_db),
):
    if body.store_name is not None:
        merchant.store_name = body.store_name
    if body.theme_color is not None:
        merchant.theme_color = body.theme_color
    if body.welcome_message is not None:
        merchant.welcome_message = body.welcome_message
    await db.flush()
    return WidgetConfig(
        store_name=merchant.store_name,
        theme_color=merchant.theme_color,
        welcome_message=merchant.welcome_message,
    )


@router.get("/merchant/status", response_model=MerchantStatus)
async def merchant_status(
    merchant: Merchant = Depends(require_merchant),
    db: AsyncSession = Depends(get_db),
):
    # Shopify connection
    result = await db.execute(
        select(ShopifyConnection).where(ShopifyConnection.merchant_id == merchant.id)
    )
    conn = result.scalar_one_or_none()

    # Knowledge doc count
    count_result = await db.execute(
        select(func.count()).where(KnowledgeDoc.merchant_id == merchant.id)
    )
    doc_count = count_result.scalar_one()

    from shopify.oauth import APP_URL
    snippet = f'<script src="{APP_URL}/widget.js" data-merchant-id="{merchant.id}"></script>'

    return MerchantStatus(
        merchant_id=str(merchant.id),
        store_name=merchant.store_name,
        shopify_connected=conn is not None,
        shop_domain=conn.shop_domain if conn else None,
        shop_name=conn.shop_name if conn else None,
        knowledge_doc_count=doc_count,
        embed_snippet=snippet,
    )


# ── Public widget config endpoint (called by widget.js) ───────────────────────

@router.post("/widget/config", response_model=WidgetConfig)
async def widget_config_post(
    body: dict,
    db: AsyncSession = Depends(get_db),
):
    """Public — no auth. Returns widget config for a merchant_id."""
    merchant_id = body.get("merchant_id", "")
    return await _fetch_widget_config(merchant_id, db)


@router.get("/widget/config", response_model=WidgetConfig)
async def widget_config_get(
    merchant_id: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
    """Public GET — for the widget.js fetch."""
    return await _fetch_widget_config(merchant_id, db)


async def _fetch_widget_config(merchant_id: str, db: AsyncSession) -> WidgetConfig:
    if merchant_id:
        result = await db.execute(select(Merchant).where(Merchant.id == merchant_id))
        merchant = result.scalar_one_or_none()
        if merchant:
            return WidgetConfig(
                store_name=merchant.store_name,
                theme_color=merchant.theme_color,
                welcome_message=merchant.welcome_message,
            )
    return WidgetConfig(
        store_name="Support",
        theme_color="#2C7BE5",
        welcome_message="Hello! How can I help you today?",
    )
