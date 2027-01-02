import logging
import time
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import GatewayError
from app.db.models import Model, Provider
from app.db.session import get_db
from app.providers.registry import to_provider_config
from app.schemas.client import ChatCompletionRequest, ChatCompletionResponse
from app.services.access import (
    DEFAULT_OUTPUT_RESERVE,
    QuotaReservation,
    authenticate_api_key,
    enforce_rpm_limit,
    reserve_quota,
    reset_quota_if_due,
    resolve_model,
    save_request_log,
    settle_quota,
)
from app.services.chat import (
    ChatStreamResponse,
    estimate_input_tokens,
    prepare_chat_stream,
    run_chat,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1", tags=["client"])
client_bearer = HTTPBearer(auto_error=False, scheme_name="GatewayApiKey")


def _require_bearer_key(
    creds: HTTPAuthorizationCredentials | None,
    request_id: str | None = None,
) -> str:
    if (
        creds is None
        or creds.scheme.lower() != "bearer"
        or not creds.credentials.strip()
    ):
        raise GatewayError(
            status_code=401,
            code="MISSING_API_KEY",
            message="Missing Bearer API key",
            request_id=request_id,
            retryable=False,
        )
    return creds.credentials.strip()


@router.post("/chat/completions", response_model=None)
async def chat_completions(
    req: ChatCompletionRequest,
    creds: HTTPAuthorizationCredentials | None = Security(client_bearer),
    db: AsyncSession = Depends(get_db),
) -> ChatCompletionResponse | ChatStreamResponse:
    request_id = f"req_{uuid.uuid4().hex[:16]}"
    start = time.perf_counter()
    api_key_id: int | None = None
    model_id: int | None = None
    provider_id: int | None = None
    # ยังไม่เป็น None = ยังต้องคืนโควตาที่จองไว้ใน finally
    pending: QuotaReservation | None = None

    try:
        raw_key = _require_bearer_key(creds, request_id)
        api_key = await authenticate_api_key(db, raw_key)
        api_key_id = api_key.id

        model, provider = await resolve_model(db, api_key, req.model)
        model_id = model.id
        provider_id = provider.id

        # FR-05: dynamic_json รองรับเฉพาะ Non-streaming
        if req.stream and provider.mode == "dynamic_json":
            raise GatewayError(
                status_code=400,
                code="STREAMING_NOT_SUPPORTED",
                message=f"Model '{model.model_name}' does not support streaming",
                request_id=request_id,
                retryable=False,
            )

        # FR-10 & FR-09: จองโควตา -> เช็ก RPM (หลังผ่าน Auth/Model/Role แล้ว)
        reservation = pending = await reserve_quota(
            db,
            api_key,
            estimate_input_tokens(req) + (req.max_tokens or DEFAULT_OUTPUT_RESERVE),
        )
        await enforce_rpm_limit(db, api_key)

        config = to_provider_config(provider)

        if req.stream:
            async def log_stream(
                status_code: int,
                usage: dict[str, Any],
                error_code: str | None,
            ) -> None:
                in_tok = int(usage.get("prompt_tokens") or 0)
                out_tok = int(usage.get("completion_tokens") or 0)
                await settle_quota(reservation, in_tok + out_tok)
                await save_request_log(
                    request_id=request_id,
                    api_key_id=api_key_id,
                    model_id=model_id,
                    provider_id=provider_id,
                    is_stream=True,
                    status_code=status_code,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    latency_ms=int((time.perf_counter() - start) * 1000),
                    error_code=error_code,
                )

            response = await prepare_chat_stream(
                req,
                config,
                model.real_model_name,
                request_id=request_id,
                on_complete=log_stream,
            )
            pending = None  # ChatStreamResponse รับช่วงสรุปโควตาต่อ
            return response

        res = await run_chat(req, config, model.real_model_name)
        in_tok = res.usage.prompt_tokens
        out_tok = res.usage.completion_tokens
        await settle_quota(reservation, in_tok + out_tok)
        pending = None
        await save_request_log(
            request_id=request_id,
            api_key_id=api_key_id,
            model_id=model_id,
            provider_id=provider_id,
            is_stream=False,
            status_code=200,
            input_tokens=in_tok,
            output_tokens=out_tok,
            latency_ms=int((time.perf_counter() - start) * 1000),
        )
        return res

    except GatewayError as exc:
        exc.request_id = request_id
        await save_request_log(
            request_id=request_id,
            api_key_id=api_key_id,
            model_id=model_id,
            provider_id=provider_id,
            is_stream=req.stream,
            status_code=exc.status_code,
            latency_ms=int((time.perf_counter() - start) * 1000),
            error_code=exc.code,
        )
        raise
    except Exception as exc:
        # บั๊กหรือฐานข้อมูลล่ม: เก็บ traceback ไว้ฝั่งเซิร์ฟเวอร์ ผู้ใช้เห็นแค่ข้อความกลาง
        logger.exception("Unexpected error in chat_completions (%s)", request_id)
        try:
            await save_request_log(
                request_id=request_id,
                api_key_id=api_key_id,
                model_id=model_id,
                provider_id=provider_id,
                is_stream=req.stream,
                status_code=500,
                latency_ms=int((time.perf_counter() - start) * 1000),
                error_code="INTERNAL_ERROR",
            )
        except Exception:
            logger.exception("Could not save request log (%s)", request_id)
        raise GatewayError(
            status_code=500,
            code="INTERNAL_ERROR",
            message="Internal server error",
            request_id=request_id,
            retryable=False,
        ) from exc
    finally:
        if pending is not None:
            await settle_quota(pending, 0)


@router.get("/models")
async def list_available_models(
    creds: HTTPAuthorizationCredentials | None = Security(client_bearer),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    raw_key = _require_bearer_key(creds)
    api_key = await authenticate_api_key(db, raw_key)
    allowed_ids = [m.id for m in api_key.role.models]
    if not allowed_ids:
        return {"object": "list", "data": []}

    rows = (
        await db.execute(
            select(Model, Provider.name, Provider.mode)
            .join(Provider, Model.provider_id == Provider.id)
            .where(
                Model.id.in_(allowed_ids),
                Model.is_active.is_(True),
                Provider.is_active.is_(True),
            )
            .order_by(Model.id)
        )
    ).all()

    return {
        "object": "list",
        "data": [
            {
                "id": model.model_name,
                "object": "model",
                "display_name": model.display_name,
                "created": int(model.created_at.timestamp()),
                "owned_by": provider_name,
                "is_default": model.is_default,
                "supports_streaming": provider_mode == "openai_compatible",
            }
            for model, provider_name, provider_mode in rows
        ],
    }


@router.get("/usage/me")
async def get_my_usage(
    creds: HTTPAuthorizationCredentials | None = Security(client_bearer),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    raw_key = _require_bearer_key(creds)
    api_key = await authenticate_api_key(db, raw_key)
    quota_used, quota_reset_at = await reset_quota_if_due(db, api_key)
    effective_rpm = (
        api_key.rpm_limit
        if api_key.rpm_limit is not None
        else api_key.role.default_rpm_limit
    )

    return {
        "owner_label": api_key.owner_label,
        "key_prefix": api_key.key_prefix,
        "role_name": api_key.role.name,
        "quota_period": api_key.quota_period,
        "quota_timezone": api_key.quota_timezone,
        "quota_limit": api_key.quota_limit,
        "quota_used": quota_used,
        "quota_remaining": max(0, api_key.quota_limit - quota_used),
        "quota_reset_at": quota_reset_at,
        "rpm_limit": effective_rpm,
        "expires_at": api_key.expires_at,
    }
