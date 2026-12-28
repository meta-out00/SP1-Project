import time
from typing import Any

from fastapi import APIRouter, Depends, Security
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import GatewayError
from app.core.security import decrypt_secret
from app.db.models import Model, Provider
from app.db.session import get_db
from app.providers.base import ProviderConfig
from app.schemas.client import ChatCompletionRequest, ChatCompletionResponse
from app.services.access import (
    authenticate_api_key,
    enforce_rpm_limit,
    resolve_model,
    save_request_log,
)
from app.services.chat import prepare_chat_stream, run_chat

router = APIRouter(prefix="/v1", tags=["client"])
client_bearer = HTTPBearer(auto_error=False, scheme_name="GatewayApiKey")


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


@router.post("/chat/completions", response_model=None)
async def chat_completions(
    req: ChatCompletionRequest,
    creds: HTTPAuthorizationCredentials | None = Security(client_bearer),
    db: AsyncSession = Depends(get_db),
) -> ChatCompletionResponse | StreamingResponse:
    start = time.perf_counter()
    api_key_id: int | None = None
    role_name: str | None = None
    provider_name: str | None = None
    model_name: str | None = req.model.strip()[:100] if req.model else None
    upstream_model: str | None = None

    try:
        if (
            creds is None
            or creds.scheme.lower() != "bearer"
            or not creds.credentials.strip()
        ):
            raise GatewayError(
                status_code=401,
                code="missing_api_key",
                message="Missing Bearer API key",
                error_type="authentication_error",
            )

        # 1. ตรวจ Virtual API Key
        api_key = await authenticate_api_key(db, creds.credentials.strip())
        api_key_id = api_key.id
        role_name = api_key.role.name

        # 2. หาโมเดล (หรือ default) + เช็กสิทธิ์ Role
        model, provider = await resolve_model(db, api_key, req.model)
        model_name = model.name
        provider_name = provider.name
        upstream_model = model.upstream_model

        # 3. คุม RPM แบบ atomic (หลังเช็กสิทธิ์แล้ว เพื่อไม่ให้ 403/404 กินโควตา)
        await enforce_rpm_limit(db, api_key)

        # 4. ถอดรหัสคีย์ของค่าย AI หลังผ่านทุกด่านแล้ว
        config = _to_provider_config(provider)

        if req.stream:
            async def log_stream(
                status_code: int,
                usage: dict[str, Any],
                error_code: str | None,
            ) -> None:
                await save_request_log(
                    api_key_id=api_key_id,
                    role_name=role_name,
                    provider_name=provider_name,
                    model_name=model_name,
                    upstream_model=upstream_model,
                    is_stream=True,
                    status_code=status_code,
                    prompt_tokens=int(usage.get("prompt_tokens") or 0),
                    completion_tokens=int(usage.get("completion_tokens") or 0),
                    total_tokens=int(usage.get("total_tokens") or 0),
                    latency_ms=int((time.perf_counter() - start) * 1000),
                    error_code=error_code,
                )

            stream_gen = await prepare_chat_stream(
                req, config, upstream_model, on_complete=log_stream
            )
            return StreamingResponse(
                stream_gen,
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "X-Accel-Buffering": "no",
                },
            )

        res = await run_chat(req, config, upstream_model)
        await save_request_log(
            api_key_id=api_key_id,
            role_name=role_name,
            provider_name=provider_name,
            model_name=model_name,
            upstream_model=upstream_model,
            is_stream=False,
            status_code=200,
            prompt_tokens=res.usage.prompt_tokens,
            completion_tokens=res.usage.completion_tokens,
            total_tokens=res.usage.total_tokens,
            latency_ms=int((time.perf_counter() - start) * 1000),
        )
        return res

    except GatewayError as exc:
        await save_request_log(
            api_key_id=api_key_id,
            role_name=role_name,
            provider_name=provider_name,
            model_name=model_name,
            upstream_model=upstream_model,
            is_stream=req.stream,
            status_code=exc.status_code,
            latency_ms=int((time.perf_counter() - start) * 1000),
            error_code=exc.code,
        )
        raise

@router.get("/models")
async def list_available_models(
    creds: HTTPAuthorizationCredentials | None = Security(client_bearer),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if (
        creds is None
        or creds.scheme.lower() != "bearer"
        or not creds.credentials.strip()
    ):
        raise GatewayError(
            status_code=401,
            code="missing_api_key",
            message="Missing Bearer API key",
            error_type="authentication_error",
        )

    api_key = await authenticate_api_key(db, creds.credentials.strip())
    allowed_ids = [m.id for m in api_key.role.models]
    if not allowed_ids:
        return {"object": "list", "data": []}

    rows = (
        await db.execute(
            select(Model, Provider.name)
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
                "id": model.name,
                "object": "model",
                "created": int(model.created_at.timestamp()),
                "owned_by": provider_name,
                "is_default": model.is_default,
            }
            for model, provider_name in rows
        ],
    }

