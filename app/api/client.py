from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app.core.errors import GatewayError
from app.providers.base import ProviderConfig
from app.schemas.client import ChatCompletionRequest, ChatCompletionResponse
from app.services.chat import prepare_chat_stream, run_chat

router = APIRouter(prefix="/v1", tags=["client"])

# ชั่วคราวสำหรับทดสอบก่อนเชื่อม DB และระบบ Role ใน Step 3
DEFAULT_MODEL = "mock-gpt"

TEMP_ROUTES: dict[str, tuple[ProviderConfig, str]] = {
    "mock-gpt": (
        ProviderConfig(
            name="mock-openai",
            mode="openai_compatible",
            base_url="http://127.0.0.1:8001",
            endpoint_path="/v1/chat/completions",
        ),
        "mock-gpt",
    ),
    "custom-fast": (
        ProviderConfig(
            name="mock-custom",
            mode="dynamic_json",
            base_url="http://127.0.0.1:8002",
            endpoint_path="/custom/generate",
            mapping={
                "request_template": {
                    "model_id": "{{model}}",
                    "prompt_items": "{{messages}}",
                    "temperature": "{{temperature}}",
                },
                "message_item_template": {
                    "speaker": "{{role}}",
                    "text": "{{content}}",
                },
                "role_map": {"user": "human", "assistant": "ai"},
                "response": {
                    "content": "$.result.reply_text",
                    "finish_reason": "$.result.stop_code",
                    "blocked": "$.result.blocked",
                    "prompt_tokens": "$.stats.in_tok",
                    "completion_tokens": "$.stats.out_tok",
                    "error_message": "$.err.detail",
                },
                "finish_reason_map": {
                    "done": "stop",
                    "safety_stop": "content_filter",
                },
                "omit_null": True,
            },
        ),
        "custom-fast",
    ),
}


@router.post("/chat/completions", response_model=None)
async def chat_completions(
    req: ChatCompletionRequest,
) -> ChatCompletionResponse | StreamingResponse:
    model_key = req.model or DEFAULT_MODEL
    route = TEMP_ROUTES.get(model_key)
    if route is None:
        raise GatewayError(
            status_code=404,
            code="model_not_found",
            message=f"Model '{model_key}' not found",
            error_type="invalid_request_error",
        )

    config, upstream_model = route

    if req.stream:
        stream_gen = await prepare_chat_stream(req, config, upstream_model)
        return StreamingResponse(
            stream_gen,
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    return await run_chat(req, config, upstream_model)
