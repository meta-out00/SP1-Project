import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import GatewayError
from app.core.security import hash_api_key
from app.db.models import ApiKey, Model, Provider, RequestLog, Role
from app.db.session import AsyncSessionLocal

# จำนวนโทเค็นขาออกที่จองเมื่อผู้ใช้ไม่ส่ง max_tokens (ใช้จองเท่านั้น ไม่จำกัดคำตอบ)
DEFAULT_OUTPUT_RESERVE = 1024


def compute_next_reset(now_utc: datetime, period: str, tz_name: str) -> datetime:
    tz = ZoneInfo(tz_name)
    local_now = now_utc.astimezone(tz)
    if period == "daily":
        next_local = (local_now + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
    else:
        if local_now.month == 12:
            next_local = local_now.replace(
                year=local_now.year + 1,
                month=1,
                day=1,
                hour=0,
                minute=0,
                second=0,
                microsecond=0,
            )
        else:
            next_local = local_now.replace(
                month=local_now.month + 1,
                day=1,
                hour=0,
                minute=0,
                second=0,
                microsecond=0,
            )
    return next_local.astimezone(UTC)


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
            code="INVALID_API_KEY",
            message="Invalid API key",
            retryable=False,
        )
    if not api_key.is_active or api_key.revoked_at is not None:
        raise GatewayError(
            status_code=401,
            code="API_KEY_REVOKED",
            message="API key has been revoked or deactivated",
            retryable=False,
        )
    if api_key.expires_at is not None and api_key.expires_at <= datetime.now(UTC):
        raise GatewayError(
            status_code=401,
            code="API_KEY_EXPIRED",
            message="API key has expired",
            retryable=False,
        )
    if not api_key.role.is_active:
        raise GatewayError(
            status_code=403,
            code="ROLE_INACTIVE",
            message=f"Role '{api_key.role.name}' is currently inactive",
            retryable=False,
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
                code="DEFAULT_MODEL_NOT_FOUND",
                message="No active default model configured",
                retryable=False,
            )
    else:
        model = (
            await db.execute(
                select(Model)
                .where(Model.model_name == name, Model.is_active.is_(True))
                .options(selectinload(Model.provider))
            )
        ).scalar_one_or_none()
        if model is None:
            raise GatewayError(
                status_code=404,
                code="MODEL_NOT_FOUND",
                message=f"Model '{name}' not found or inactive",
                retryable=False,
            )

    if not model.provider.is_active:
        raise GatewayError(
            status_code=503,
            code="PROVIDER_INACTIVE",
            message=f"Provider '{model.provider.name}' is currently inactive",
            retryable=True,
        )

    allowed_ids = {m.id for m in api_key.role.models}
    if model.id not in allowed_ids:
        raise GatewayError(
            status_code=403,
            code="MODEL_NOT_ALLOWED",
            message=f"Role '{api_key.role.name}' cannot access model '{model.model_name}'",
            retryable=False,
        )
    return model, model.provider


async def reset_quota_if_due(
    db: AsyncSession,
    api_key: ApiKey,
    now: datetime | None = None,
) -> tuple[int, datetime]:
    current = now or datetime.now(UTC)
    next_reset = compute_next_reset(
        current, api_key.quota_period, api_key.quota_timezone
    )
    row = (
        await db.execute(
            text(
                """
                UPDATE api_keys
                SET
                    quota_used = CASE
                        WHEN quota_reset_at IS NOT NULL AND quota_reset_at <= :now
                        THEN 0
                        ELSE quota_used
                    END,
                    quota_reset_at = :next_reset
                WHERE id = :key_id
                  AND (quota_reset_at IS NULL OR quota_reset_at <= :now)
                RETURNING quota_used, quota_reset_at
                """
            ),
            {"key_id": api_key.id, "now": current, "next_reset": next_reset},
        )
    ).first()
    await db.commit()

    if row is not None:
        return int(row.quota_used), row.quota_reset_at

    refreshed = (
        await db.execute(
            select(ApiKey.quota_used, ApiKey.quota_reset_at).where(
                ApiKey.id == api_key.id
            )
        )
    ).one()
    return int(refreshed.quota_used), refreshed.quota_reset_at


def estimate_tokens(text_value: str) -> int:
    """ประมาณโทเค็นคร่าว ๆ: อังกฤษ ~4 ตัวอักษร/โทเค็น, ไทยและอื่น ๆ ~2 ตัวอักษร/โทเค็น"""
    ascii_chars = sum(1 for ch in text_value if ch.isascii())
    return math.ceil(ascii_chars / 4 + (len(text_value) - ascii_chars) / 2)


@dataclass(frozen=True)
class QuotaReservation:
    api_key_id: int
    tokens: int
    reset_at: datetime | None


async def reserve_quota(
    db: AsyncSession, api_key: ApiKey, tokens: int
) -> QuotaReservation:
    """จองโควตาแบบ atomic ก่อนส่งไปค่ายปลายทาง ต้องปิดด้วย settle_quota เสมอ"""
    quota_used, _ = await reset_quota_if_due(db, api_key)
    row = (
        await db.execute(
            text(
                """
                UPDATE api_keys
                SET quota_used = quota_used + :tokens
                WHERE id = :key_id AND quota_used + :tokens <= quota_limit
                RETURNING quota_reset_at
                """
            ),
            {"key_id": api_key.id, "tokens": tokens},
        )
    ).first()
    await db.commit()
    if row is None:
        if quota_used >= api_key.quota_limit:
            message = f"Token quota exceeded ({quota_used}/{api_key.quota_limit})"
        else:
            message = (
                f"Not enough token quota for this request (needs about {tokens}); "
                "try a smaller max_tokens"
            )
        raise GatewayError(
            status_code=429,
            code="QUOTA_EXCEEDED",
            message=message,
            retryable=False,
            retry_after=None,
        )
    return QuotaReservation(api_key.id, tokens, row.quota_reset_at)


async def settle_quota(reservation: QuotaReservation, actual_tokens: int) -> None:
    """แทนยอดที่จองด้วยยอดจริง (0 = คืนทั้งหมด)"""
    async with AsyncSessionLocal() as quota_db:
        await quota_db.execute(
            text(
                """
                UPDATE api_keys
                SET quota_used = CASE
                    WHEN quota_reset_at IS NOT DISTINCT FROM :reset_at
                    THEN GREATEST(0, quota_used + :delta)
                    -- ขึ้นรอบใหม่ระหว่างประมวลผล: ยอดที่จองถูกล้างไปแล้ว
                    ELSE quota_used + :actual
                END
                WHERE id = :key_id
                """
            ),
            {
                "key_id": reservation.api_key_id,
                "reset_at": reservation.reset_at,
                "delta": actual_tokens - reservation.tokens,
                "actual": actual_tokens,
            },
        )
        await quota_db.commit()


async def enforce_rpm_limit(db: AsyncSession, api_key: ApiKey) -> None:
    limit = (
        api_key.rpm_limit
        if api_key.rpm_limit is not None
        else api_key.role.default_rpm_limit
    )
    now = datetime.now(UTC)

    # NULL = ไม่จำกัดตาม SRS
    if limit is None:
        await db.execute(
            text("UPDATE api_keys SET last_used_at = :now WHERE id = :key_id"),
            {"key_id": api_key.id, "now": now},
        )
        await db.commit()
        return

    cutoff = now - timedelta(seconds=60)
    row = (
        await db.execute(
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
    ).first()
    await db.commit()

    if row is None:
        window_start = (
            await db.execute(
                select(ApiKey.rpm_window_start).where(ApiKey.id == api_key.id)
            )
        ).scalar_one_or_none()
        retry_after = (
            max(1, math.ceil(60 - (now - window_start).total_seconds()))
            if window_start is not None
            else 60
        )
        raise GatewayError(
            status_code=429,
            code="RATE_LIMITED",
            message=f"Rate limit exceeded ({limit} requests per minute)",
            retryable=True,
            retry_after=retry_after,
        )


async def save_request_log(
    *,
    request_id: str,
    api_key_id: int | None,
    model_id: int | None,
    provider_id: int | None,
    is_stream: bool,
    status_code: int,
    input_tokens: int = 0,
    output_tokens: int = 0,
    latency_ms: int = 0,
    error_code: str | None = None,
) -> None:
    async with AsyncSessionLocal() as log_db:
        log_db.add(
            RequestLog(
                request_id=request_id,
                api_key_id=api_key_id,
                model_id=model_id,
                provider_id=provider_id,
                is_stream=is_stream,
                status_code=status_code,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                latency_ms=latency_ms,
                error_code=error_code,
            )
        )
        await log_db.commit()
