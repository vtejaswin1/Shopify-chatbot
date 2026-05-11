"""
Auth router — merchant register / login.

POST /auth/register  → create account, return JWT
POST /auth/login     → verify credentials, return JWT
GET  /auth/me        → return current merchant profile
"""

import os
from datetime import datetime, timedelta, timezone

import bcrypt
from fastapi import APIRouter, Depends, HTTPException, status
from jose import JWTError, jwt
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import Merchant
from db.session import get_db

router = APIRouter(prefix="/auth", tags=["auth"])

# ── Config ────────────────────────────────────────────────────────────────────
SECRET_KEY = os.getenv("JWT_SECRET", "change-me-in-production-please")
ALGORITHM  = "HS256"
TOKEN_TTL_HOURS = 72


# ── Helpers ───────────────────────────────────────────────────────────────────

def _hash(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def _verify(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))


def _create_token(merchant_id: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(hours=TOKEN_TTL_HOURS)
    return jwt.encode(
        {"sub": merchant_id, "exp": expire},
        SECRET_KEY,
        algorithm=ALGORITHM,
    )


# ── Schemas ───────────────────────────────────────────────────────────────────

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    store_name: str = "My Store"


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    merchant_id: str
    store_name: str


class MerchantProfile(BaseModel):
    merchant_id: str
    email: str
    store_name: str
    theme_color: str
    welcome_message: str
    shopify_connected: bool


# ── JWT dependency (shared with other routers) ────────────────────────────────

async def get_current_merchant(
    token: str = Depends(
        lambda: None  # overridden below; avoids circular import
    ),
    db: AsyncSession = Depends(get_db),
) -> Merchant:
    raise NotImplementedError  # replaced by the proper dependency below


# Real dependency used everywhere
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

_bearer = HTTPBearer(auto_error=True)


async def require_merchant(
    creds: HTTPAuthorizationCredentials = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> Merchant:
    """FastAPI dependency — extracts and verifies JWT, returns Merchant row."""
    try:
        payload = jwt.decode(creds.credentials, SECRET_KEY, algorithms=[ALGORITHM])
        merchant_id: str = payload.get("sub")
        if merchant_id is None:
            raise ValueError("No sub claim")
    except (JWTError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    result = await db.execute(select(Merchant).where(Merchant.id == merchant_id))
    merchant = result.scalar_one_or_none()
    if merchant is None or not merchant.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Merchant not found.")
    return merchant


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/register", response_model=TokenResponse, status_code=201)
async def register(body: RegisterRequest, db: AsyncSession = Depends(get_db)):
    existing = await db.execute(select(Merchant).where(Merchant.email == body.email))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Email already registered.")

    merchant = Merchant(
        email=body.email,
        password_hash=_hash(body.password),
        store_name=body.store_name,
    )
    db.add(merchant)
    await db.flush()   # get the UUID before commit

    token = _create_token(str(merchant.id))
    return TokenResponse(
        access_token=token,
        merchant_id=str(merchant.id),
        store_name=merchant.store_name,
    )


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Merchant).where(Merchant.email == body.email))
    merchant = result.scalar_one_or_none()

    if merchant is None or not _verify(body.password, merchant.password_hash):
        raise HTTPException(status_code=401, detail="Incorrect email or password.")

    if not merchant.is_active:
        raise HTTPException(status_code=403, detail="Account is disabled.")

    token = _create_token(str(merchant.id))
    return TokenResponse(
        access_token=token,
        merchant_id=str(merchant.id),
        store_name=merchant.store_name,
    )


@router.get("/me", response_model=MerchantProfile)
async def me(merchant: Merchant = Depends(require_merchant)):
    return MerchantProfile(
        merchant_id=str(merchant.id),
        email=merchant.email,
        store_name=merchant.store_name,
        theme_color=merchant.theme_color,
        welcome_message=merchant.welcome_message,
        shopify_connected=merchant.shopify is not None,
    )
