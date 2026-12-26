import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI(title="Mock OpenAI Server")


def estimate_tokens(text: str) -> int:
    if not text.strip():
        return 0
    return max(1, len(text.split()))


def extract_last_text(messages: list[dict[str, Any]]) -> str:
    last_item = messages[-1]
    if not isinstance(last_item, dict):
        return ""
    content = last_item.get("content")
    if content is None:
        return "" 
    return str(content)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "mock-openai"}


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    try:
        body: dict[str, Any] = await request.json()
    except json.JSONDecodeError:
        return JSONResponse(
            status_code=400,
            content={
                "error": {
                    "message": "Invalid JSON body",
                    "type": "invalid_request_error",
                }
            },
        )
    model = str(body.get("model", "mock-gpt"))
    messages = body.get("messages")
    if not isinstance(messages, list) or not messages:
        return JSONResponse(
            status_code=400,
            content={
                "error": {
                    "message": "messages must be a non-empty list",
                    "type": "invalid_request_error",
                }
            },
        )

    is_stream = bool(body.get("stream", False))
    stream_options = body.get("stream_options")
    include_usage = (
        bool(stream_options.get("include_usage", False))
        if isinstance(stream_options, dict)
        else False
    )

    last_text = extract_last_text(messages)

    # จำลองค่ายปลายทางพังตั้งแต่ก่อนเริ่มส่งคำตอบ (ใช้เทส FR-04 และ FR-07)
    if "[error:429]" in last_text:
        return JSONResponse(
            status_code=429,
            content={"error": {"message": "Rate limit exceeded", "type": "rate_limit"}},
        )
    if "[error:500]" in last_text:
        return JSONResponse(
            status_code=500,
            content={"error": {"message": "Mock server error", "type": "server_error"}},
        )

    parts = ["[mock-openai] ", "รับข้อความแล้ว: ", last_text]
    reply_text = "".join(parts)
    prompt_tokens = estimate_tokens(last_text)
    completion_tokens = estimate_tokens(reply_text)
    usage = {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
    }
    completion_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    created = int(time.time())

    # กรณีรับคำตอบทั้งก้อน (Non-streaming)
    if not is_stream:
        return {
            "id": completion_id,
            "object": "chat.completion",
            "created": created,
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": reply_text},
                    "finish_reason": "stop",
                }
            ],
            "usage": usage,
        }

    # กรณีทยอยส่งทีละส่วน (SSE Streaming)
    async def event_generator() -> AsyncIterator[str]:
        # บรรทัดคอมเมนต์ keep-alive ของมาตรฐาน SSE (ใช้เทส FR-05)
        yield ": keep-alive\n\n"

        for idx, piece in enumerate(parts):
            chunk = {
                "id": completion_id,
                "object": "chat.completion.chunk",
                "created": created,
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "delta": {"content": piece},
                        "finish_reason": None,
                    }
                ],
            }
            yield f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"
            await asyncio.sleep(0.05)

            # จำลองหลุด/พังกลางทางหลังส่งข้อความบางส่วนไปแล้ว (ใช้เทส FR-07)
            if idx == 0 and "[stream_error]" in last_text:
                err_chunk = {"error": {"message": "Mock stream broken mid-way"}}
                yield f"data: {json.dumps(err_chunk, ensure_ascii=False)}\n\n"
                return

        final_chunk = {
            "id": completion_id,
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
        }
        yield f"data: {json.dumps(final_chunk, ensure_ascii=False)}\n\n"

        if include_usage:
            usage_chunk = {
                "id": completion_id,
                "object": "chat.completion.chunk",
                "created": created,
                "model": model,
                "choices": [],
                "usage": usage,
            }
            yield f"data: {json.dumps(usage_chunk, ensure_ascii=False)}\n\n"

        yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
