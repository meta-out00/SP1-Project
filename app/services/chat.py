import json
import time
import uuid
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from typing import Any

import anyio
from fastapi.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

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
from app.services.access import estimate_tokens

StreamDoneCallback = Callable[
    [int, dict[str, Any], str | None], Awaitable[None]
]


def estimate_input_tokens(req: ChatCompletionRequest) -> int:
    # บวกเผื่อโครงสร้างข้อความ (role ฯลฯ) ข้อความละ 4 โทเค็น
    return sum(estimate_tokens(msg.content) + 4 for msg in req.messages)


def _to_normalized_request(
    req: ChatCompletionRequest, model_name: str
) -> NormalizedRequest:
    return NormalizedRequest(
        model=model_name,
        messages=[msg.model_dump() for msg in req.messages],
        stream=req.stream,
        temperature=req.temperature,
        max_tokens=req.max_tokens,
    )


def _resolve_usage(
    req: ChatCompletionRequest, usage: dict[str, int], content: str
) -> UsageInfo:
    """เติมยอดโทเค็นที่ค่ายไม่ได้ส่งมา: คำนวณจากยอดรวมก่อน ถ้าไม่มีจึงประมาณ"""
    prompt = usage.get("prompt_tokens") or 0
    completion = usage.get("completion_tokens") or 0
    total = usage.get("total_tokens") or 0

    if not prompt and not completion and total:
        # ค่ายส่งแค่ยอดรวม: แบ่งให้ผลบวกเท่ายอดจริงเสมอ
        prompt = min(estimate_input_tokens(req), total)
        completion = total - prompt
    else:
        if not prompt:
            prompt = max(0, total - completion) or estimate_input_tokens(req)
        if not completion and content:
            completion = max(0, total - prompt) or estimate_tokens(content)

    return UsageInfo(
        prompt_tokens=prompt,
        completion_tokens=completion,
        total_tokens=max(total, prompt + completion),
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
        usage=_resolve_usage(req, res.usage, res.content),
    )


class ChatStream:
    """SSE หนึ่งสาย: รับประกันว่า on_complete ถูกเรียกครั้งเดียว ไม่ว่าจบแบบใด"""

    def __init__(
        self,
        req: ChatCompletionRequest,
        raw_stream: AsyncGenerator[dict[str, Any], None],
        first_chunk: dict[str, Any],
        model_name: str,
        request_id: str,
        on_complete: StreamDoneCallback,
    ) -> None:
        self._req = req
        self._raw_stream = raw_stream
        self._first_chunk = first_chunk
        self._model_name = model_name
        self._request_id = request_id
        self._on_complete = on_complete
        self._send_usage = bool(req.stream_options and req.stream_options.include_usage)
        self._usage: dict[str, int] = {}
        self._text: list[str] = []
        self._finished = False

    def _final_usage(self, completed: bool) -> dict[str, int]:
        text = "".join(self._text)
        if completed:
            return _resolve_usage(self._req, self._usage, text).model_dump()
        # จบกลางทาง: ยอดจากค่ายอาจยังไม่ครบ จึงเทียบกับข้อความที่ได้รับแล้ว
        prompt = int(self._usage.get("prompt_tokens") or 0)
        completion = int(self._usage.get("completion_tokens") or 0)
        return {
            "prompt_tokens": prompt or estimate_input_tokens(self._req),
            "completion_tokens": max(completion, estimate_tokens(text)),
        }

    async def _finish(self, status_code: int, error_code: str | None) -> None:
        if self._finished:
            return
        self._finished = True
        await self._on_complete(
            status_code, self._final_usage(error_code is None), error_code
        )

    async def close(self) -> None:
        """เรียกหลังตอบเสร็จหรือสายหลุดเสมอ: ปิดสายค่ายและสรุปยอดหากยังไม่ได้สรุป"""
        try:
            await self._raw_stream.aclose()
        finally:
            await self._finish(499, "CLIENT_DISCONNECTED")

    def _render(
        self, chunk: dict[str, Any], fallback_id: str, created: int
    ) -> str | None:
        if chunk.get("usage"):
            self._usage = chunk["usage"]
        if chunk.get("content"):
            self._text.append(chunk["content"])
        if not self._send_usage and chunk.get("usage") is not None:
            if not chunk.get("content") and chunk.get("finish_reason") is None:
                return None
            chunk = {**chunk, "usage": None}
        return _format_sse_chunk(chunk, fallback_id, created, self._model_name)

    async def body(self) -> AsyncIterator[str]:
        fallback_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
        created = int(time.time())
        try:
            line = self._render(self._first_chunk, fallback_id, created)
            if line is not None:
                yield line
            async for chunk in self._raw_stream:
                line = self._render(chunk, fallback_id, created)
                if line is not None:
                    yield line
        except GatewayError as exc:
            exc.request_id = self._request_id
            error = exc
        except Exception:
            error = GatewayError(
                status_code=500,
                code="STREAM_ERROR",
                message="Upstream stream interrupted",
                request_id=self._request_id,
                retryable=True,
            )
        else:
            await self._finish(200, None)
            yield "data: [DONE]\n\n"
            return
        await self._finish(error.status_code, error.code)
        yield f"data: {json.dumps(error.to_payload(), ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"


class ChatStreamResponse(StreamingResponse):
    def __init__(self, stream: ChatStream) -> None:
        super().__init__(
            stream.body(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
        self._stream = stream

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            # กันการยกเลิกตอนผู้ใช้ตัดสาย เพื่อให้บันทึก log และโควตาได้เสมอ
            with anyio.CancelScope(shield=True):
                await self._stream.close()


async def prepare_chat_stream(
    req: ChatCompletionRequest,
    config: ProviderConfig,
    model_name: str,
    request_id: str,
    on_complete: StreamDoneCallback,
) -> ChatStreamResponse:
    provider = get_provider(config)
    raw_stream = provider.chat_stream(_to_normalized_request(req, model_name))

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
    return ChatStreamResponse(
        ChatStream(req, raw_stream, first_chunk, model_name, request_id, on_complete)
    )
