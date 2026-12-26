import json
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI(title="Mock Custom AI Server")


def estimate_tokens(text: str) -> int:
    if not text.strip():
        return 0
    return max(1, len(text.split()))


def extract_last_text(prompt_items: list[dict[str, Any]]) -> str:
    last_item = prompt_items[-1]
    if not isinstance(last_item, dict):
        return ""
    text = last_item.get("text")
    if text is None:
        return ""
    return str(text)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "mock-custom"}


@app.post("/custom/generate")
async def custom_generate(request: Request):
    try:
        body: dict[str, Any] = await request.json()
    except json.JSONDecodeError:
        return JSONResponse(
            status_code=400,
            content={"err": {"type": "bad_json", "detail": "Invalid JSON body"}},
        )

    model_id = str(body.get("model_id", "custom-mock"))
    prompt_items = body.get("prompt_items")
    if not isinstance(prompt_items, list) or not prompt_items:
        return JSONResponse(
            status_code=400,
            content={
                "err": {"type": "bad_payload", "detail": "prompt_items is required"}
            },
        )

    last_text = extract_last_text(prompt_items)

    if "[error:429]" in last_text:
        return JSONResponse(
            status_code=429,
            content={
                "err": {"type": "quota_busy", "detail": "Too many mock requests"}
            },
        )
    if "[error:500]" in last_text:
        return JSONResponse(
            status_code=500,
            content={"err": {"type": "server_boom", "detail": "Mock custom failure"}},
        )

    prompt_tokens = estimate_tokens(last_text)

    if "[blocked]" in last_text:
        return {
            "result": {
                "reply_text": "",
                "stop_code": "safety_stop",
                "blocked": True,
            },
            "stats": {"in_tok": prompt_tokens, "out_tok": 0},
        }

    reply_text = f"[mock-custom:{model_id}] รับข้อความแล้ว: {last_text}"
    completion_tokens = estimate_tokens(reply_text)

    return {
        "result": {
            "reply_text": reply_text,
            "stop_code": "done",
            "blocked": False,
        },
        "stats": {
            "in_tok": prompt_tokens,
            "out_tok": completion_tokens,
        },
    }
