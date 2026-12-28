from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.errors import GatewayError
from app.core.security import hash_api_key
from app.db.models import ApiKey, Model, Provider, RequestLog, Role
from app.db.session import AsyncSessionLocal


async def authenticate_api_key(db: AsyncSession, raw_key: str) -> ApiKey:
    result = await db.execute(
        select(ApiKey)
        .where(ApiKey.key_hash == hash_api_key(raw_key))
        .options(selectinload(ApiKey.role).selectinload(Role.models))
    )
    api_key = result.scalar_one_or_none()
    if api_key is None:
        raise GatewayError(
            status_code=401,
            code="invalid_api_key",
            message="Invalid API key",
            error_type="authentication_error",
        )
    if not api_key.is_active or api_key.revoked_at is not None:
        raise GatewayError(
            status_code=401,
            code="api_key_revoked",
            message="API key has been revoked or deactivated",
            error_type="authentication_error",
        )
    if api_key.expires_at is not None and api_key.expires_at <= datetime.now(UTC):
        raise GatewayError(
            status_code=401,
            code="api_key_expired",
            message="API key has expired",
            error_type="authentication_error",
        )
    return api_key


async def resolve_model(
    db: AsyncSession,
    api_key: ApiKey,
    requested_model: str | None,
) -> tuple[Model, Provider]:
    name = requested_model.strip() if requested_model else ""
    if not name:
        model = (
            await db.execute(
                select(Model)
                .where(Model.is_default.is_(True), Model.is_active.is_(True))
                .options(selectinload(Model.provider))
            )
        ).scalars().first()
        if model is None:
            raise GatewayError(
                status_code=404,
                code="default_model_not_found",
                message="No active default model configured",
                error_type="invalid_request_error",
            )
    else:
        model = (
            await db.execute(
                select(Model)
                .where(Model.name == name, Model.is_active.is_(True))
                .options(selectinload(Model.provider))
            )
        ).scalar_one_or_none()
        if model is None:
            raise GatewayError(
                status_code=404,
                code="model_not_found",
                message=f"Model '{name}' not found or inactive",
                error_type="invalid_request_error",
            )

    if not model.provider.is_active:
        raise GatewayError(
            status_code=503,
            code="provider_inactive",
            message=f"Provider '{model.provider.name}' is currently inactive",
            error_type="server_error",
        )

    allowed_ids = {m.id for m in api_key.role.models}
    if model.id not in allowed_ids:
        raise GatewayError(
            status_code=403,
            code="model_not_allowed",
            message=f"Role '{api_key.role.name}' cannot access model '{model.name}'",
            error_type="permission_error",
        )
    return model, model.provider


async def enforce_rpm_limit(db: AsyncSession, api_key: ApiKey) -> None:
    limit = (
        api_key.rpm_limit
        or api_key.role.rpm_limit
        or get_settings().default_rpm_limit
    )
    now = datetime.now(UTC)
    cutoff = now - timedelta(seconds=60)

    result = await db.execute(
        text(
            """
            UPDATE api_keys
            SET
                rpm_window_start = CASE
                    WHEN rpm_window_start IS NULL OR rpm_window_start <= :cutoff
                    THEN :now
                    ELSE rpm_window_start
                END,
                rpm_count = CASE
                    WHEN rpm_window_start IS NULL OR rpm_window_start <= :cutoff
                    THEN 1
                    ELSE rpm_count + 1
                END,
                last_used_at = :now
            WHERE id = :key_id
              AND (
                  rpm_window_start IS NULL
                  OR rpm_window_start <= :cutoff
                  OR rpm_count < :limit
              )
            RETURNING rpm_count
            """
        ),
        {"key_id": api_key.id, "now": now, "cutoff": cutoff, "limit": limit},
    )
    row = result.first()
    await db.commit()

    if row is None:
        raise GatewayError(
            status_code=429,
            code="rate_limit_exceeded",
            message=f"Rate limit exceeded ({limit} requests per minute)",
            error_type="rate_limit_error",
        )


async def save_request_log(
    *,
    api_key_id: int | None,
    role_name: str | None,
    provider_name: str | None,
    model_name: str | None,
    upstream_model: str | None,
    is_stream: bool,
    status_code: int,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: int = 0,
    latency_ms: int = 0,
    error_code: str | None = None,
) -> None:
    async with AsyncSessionLocal() as log_db:
        log_db.add(
            RequestLog(
                api_key_id=api_key_id,
                role_name=role_name,
                provider_name=provider_name,
                model_name=model_name,
                upstream_model=upstream_model,
                is_stream=is_stream,
                status_code=status_code,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                latency_ms=latency_ms,
                error_code=error_code,
            )
        )
        await log_db.commit()
