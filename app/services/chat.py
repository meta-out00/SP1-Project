import json
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from app.core.errors import GatewayError
from app.providers.base import NormalizedRequest, ProviderConfig
from app.providers.registry import get_provider
from app.schemas.client import (
    ChatChoice,
    ChatCompletionRequest,
    ChatCompletionResponse,
    ResponseMessage,
    UsageInfo,
)

StreamDoneCallback = Callable[
    [int, dict[str, Any], str | None], Awaitable[None]
]


def _to_normalized_request(
    req: ChatCompletionRequest, model_name: str
) -> NormalizedRequest:
    return NormalizedRequest(
        model=model_name,
        messages=[msg.model_dump() for msg in req.messages],
        stream=req.stream,
        include_usage=bool(req.stream_options and req.stream_options.include_usage),
        temperature=req.temperature,
        max_tokens=req.max_tokens,
    )


def _format_sse_chunk(
    chunk: dict[str, Any], fallback_id: str, created: int, fallback_model: str
) -> str:
    content = chunk.get("content", "")
    finish_reason = chunk.get("finish_reason")
    usage = chunk.get("usage")

    # ก้อนสรุป usage ล้วนของ OpenAI ต้องส่ง choices เป็น list ว่าง
    if not content and finish_reason is None and usage is not None:
        choices: list[dict[str, Any]] = []
    else:
        delta = {"content": content} if content else {}
        choices = [
            {"index": 0, "delta": delta, "finish_reason": finish_reason}
        ]

    payload: dict[str, Any] = {
        "id": chunk.get("id") or fallback_id,
        "object": "chat.completion.chunk",
        "created": created,
        "model": chunk.get("model") or fallback_model,
        "choices": choices,
    }
    if usage is not None:
        payload["usage"] = usage

    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def run_chat(
    req: ChatCompletionRequest, config: ProviderConfig, model_name: str
) -> ChatCompletionResponse:
    provider = get_provider(config)
    norm_req = _to_normalized_request(req, model_name)
    res = await provider.chat(norm_req)

    return ChatCompletionResponse(
        id=res.id or f"chatcmpl-{uuid.uuid4().hex[:12]}",
        created=int(time.time()),
        model=res.model or model_name,
        choices=[
            ChatChoice(
                index=0,
                message=ResponseMessage(role="assistant", content=res.content),
                finish_reason=res.finish_reason,
            )
        ],
        usage=UsageInfo(**res.usage),
    )


async def prepare_chat_stream(
    req: ChatCompletionRequest,
    config: ProviderConfig,
    model_name: str,
    request_id: str | None = None,
    on_complete: StreamDoneCallback | None = None,
) -> AsyncIterator[str]:
    provider = get_provider(config)
    norm_req = _to_normalized_request(req, model_name)
    raw_stream = provider.chat_stream(norm_req)

    # ดึงก้อนแรกก่อนเปิด StreamingResponse เพื่อให้ error ก่อนเริ่มตอบ (400/429/502) ได้ status จริง
    try:
        first_chunk = await anext(raw_stream)
    except StopAsyncIteration:
        raise GatewayError(
            status_code=502,
            code="UPSTREAM_STREAM_INCOMPLETE",
            message="Upstream stream returned no data",
            provider=config.name,
            request_id=request_id,
            retryable=True,
        )

    fallback_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    created = int(time.time())

    async def sse_generator() -> AsyncIterator[str]:
        last_usage: dict[str, Any] = {}
        if first_chunk.get("usage"):
            last_usage = first_chunk["usage"]
        yield _format_sse_chunk(first_chunk, fallback_id, created, model_name)
        try:
            async for chunk in raw_stream:
                if chunk.get("usage"):
                    last_usage = chunk["usage"]
                yield _format_sse_chunk(chunk, fallback_id, created, model_name)
        except GatewayError as exc:
            if request_id is not None:
                exc.request_id = request_id
            if on_complete is not None:
                await on_complete(exc.status_code, last_usage, exc.code)
            yield f"data: {json.dumps(exc.to_payload(), ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"
            return
        except Exception:
            stream_err = GatewayError(
                status_code=500,
                code="STREAM_ERROR",
                message="Upstream stream interrupted",
                request_id=request_id,
                retryable=True,
            )
            if on_complete is not None:
                await on_complete(500, last_usage, stream_err.code)
            yield f"data: {json.dumps(stream_err.to_payload(), ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"
            return
        if on_complete is not None:
            await on_complete(200, last_usage, None)
        yield "data: [DONE]\n\n"

    return sse_generator()
