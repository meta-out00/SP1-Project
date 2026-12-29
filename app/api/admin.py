import time
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_admin
from app.core.config import get_settings
from app.core.errors import GatewayError
from app.core.security import (
    create_access_token,
    decrypt_secret,
    encrypt_secret,
    redact_secrets,
    redact_text,
    verify_password,
)
from app.db.models import AdminUser, Provider
from app.db.session import get_db
from app.providers.base import NormalizedRequest, ProviderConfig
from app.providers.registry import get_provider
from app.schemas.admin import (
    AdminLoginRequest,
    AdminLoginResponse,
    ProviderCreate,
    ProviderOut,
)

router = APIRouter(prefix="/admin", tags=["admin"])


class ProviderTestRequest(BaseModel):
    model: str = Field(default="test-model", min_length=1)
    message: str = Field(default="hello", min_length=1)


def _to_provider_out(p: Provider) -> ProviderOut:
    return ProviderOut(
        id=p.id,
        name=p.name,
        mode=p.mode,
        base_url=p.base_url,
        endpoint_path=p.endpoint_path,
        auth_mode=p.auth_mode,
        auth_key_name=p.auth_key_name,
        has_api_key=bool(p.encrypted_api_key),
        timeout_seconds=p.timeout_seconds,
        mapping=p.mapping or {},
        is_active=p.is_active,
        created_at=p.created_at,
        updated_at=p.updated_at,
    )


def _to_provider_config(p: Provider) -> ProviderConfig:
    api_key = decrypt_secret(p.encrypted_api_key) if p.encrypted_api_key else None
    return ProviderConfig(
        name=p.name,
        mode=p.mode,
        base_url=p.base_url,
        endpoint_path=p.endpoint_path,
        auth_mode=p.auth_mode,
        auth_key_name=p.auth_key_name,
        api_key=api_key,
        timeout_seconds=p.timeout_seconds,
        mapping=p.mapping or {},
    )


@router.post("/login", response_model=AdminLoginResponse)
async def admin_login(
    payload: AdminLoginRequest,
    db: AsyncSession = Depends(get_db),
) -> AdminLoginResponse:
    result = await db.execute(
        select(AdminUser).where(
            AdminUser.username == payload.username,
            AdminUser.is_active.is_(True),
        )
    )
    admin = result.scalar_one_or_none()
    if admin is None or not verify_password(payload.password, admin.password_hash):
        raise GatewayError(
            status_code=401,
            code="INVALID_CREDENTIALS",
            message="Invalid username or password",
            retryable=False,
        )

    admin_id = str(admin.id)
    admin_username = admin.username
    admin.last_login_at = datetime.now(UTC)
    await db.commit()

    token = create_access_token(admin_id, {"username": admin_username})
    return AdminLoginResponse(
        access_token=token,
        expires_in_minutes=get_settings().jwt_expire_minutes,
    )


@router.get("/providers", response_model=list[ProviderOut])
async def list_providers(
    _admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> list[ProviderOut]:
    result = await db.execute(select(Provider).order_by(Provider.id))
    return [_to_provider_out(p) for p in result.scalars().all()]


@router.post("/providers", response_model=ProviderOut, status_code=201)
async def create_provider(
    payload: ProviderCreate,
    _admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> ProviderOut:
    provider_name = payload.name.strip()
    raw_key = payload.api_key.strip() if payload.api_key else ""
    provider = Provider(
        name=provider_name,
        mode=payload.mode,
        base_url=payload.base_url.strip(),
        endpoint_path=payload.endpoint_path.strip(),
        auth_mode=payload.auth_mode,
        auth_key_name=payload.auth_key_name.strip() if payload.auth_key_name else None,
        encrypted_api_key=encrypt_secret(raw_key) if raw_key else None,
        timeout_seconds=payload.timeout_seconds,
        mapping=payload.mapping,
        is_active=payload.is_active,
    )
    db.add(provider)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise GatewayError(
            status_code=409,
            code="PROVIDER_NAME_EXISTS",
            message=f"Provider '{provider_name}' already exists",
            retryable=False,
        )
    await db.refresh(provider)
    return _to_provider_out(provider)


@router.post("/providers/{provider_id}/test")
async def test_provider(
    provider_id: int,
    body: ProviderTestRequest | None = None,
    _admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    provider = await db.get(Provider, provider_id)
    if provider is None:
        raise GatewayError(
            status_code=404,
            code="PROVIDER_NOT_FOUND",
            message=f"Provider id={provider_id} not found",
            retryable=False,
        )

    req = body or ProviderTestRequest()
    start = time.perf_counter()

    secret: str | None = None
    try:
        config = _to_provider_config(provider)
        secret = config.api_key
        adapter = get_provider(config)
        res = await adapter.chat(
            NormalizedRequest(
                model=req.model,
                messages=[{"role": "user", "content": req.message}],
            )
        )
    except GatewayError as exc:
        # แอดมินเห็นรายละเอียดจริงจากค่าย (ปิดคีย์แล้ว) ส่วนผู้ใช้เห็นแค่ข้อความกลาง
        error = exc.to_payload()
        error["message"] = redact_text(
            f"{exc.message} ({exc.detail})" if exc.detail else exc.message, secret
        )
        return {
            "ok": False,
            "provider": provider.name,
            "mode": provider.mode,
            "latency_ms": int((time.perf_counter() - start) * 1000),
            "status_code": exc.status_code,
            "error": redact_secrets(error),
        }

    return {
        "ok": True,
        "provider": provider.name,
        "mode": provider.mode,
        "latency_ms": int((time.perf_counter() - start) * 1000),
        "model": redact_text(res.model, secret),
        "content": redact_text(res.content, secret),
        "finish_reason": res.finish_reason,
        "usage": res.usage,
    }
