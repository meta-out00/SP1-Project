import json
from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import Any

import httpx

from app.core.errors import GatewayError
from app.providers.base import BaseProvider, NormalizedRequest, NormalizedResponse


class _StreamOptionsRejected(Exception):
    pass


class OpenAICompatibleProvider(BaseProvider):
    def _build_url(self) -> str:
        base = self.config.base_url.rstrip("/")
        path = self.config.endpoint_path.lstrip("/")
        return f"{base}/{path}"

    def _build_auth(self) -> tuple[dict[str, str], dict[str, str]]:
        headers: dict[str, str] = {}
        params: dict[str, str] = {}
        mode = self.config.auth_mode
        key = self.config.api_key
        key_name = self.config.auth_key_name

        if mode == "bearer" and key:
            headers["Authorization"] = f"Bearer {key}"
        elif mode == "header" and key and key_name:
            headers[key_name] = key
        elif mode == "query" and key and key_name:
            params[key_name] = key

        return headers, params

    def _build_payload(
        self, req: NormalizedRequest, stream: bool, ask_usage: bool = True
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": req.model,
            "messages": req.messages,
            "stream": stream,
        }
        # ขอยอดโทเค็นเสมอเพื่อใช้ตัดโควตา แม้ผู้ใช้ไม่ได้ขอ
        if stream and ask_usage:
            payload["stream_options"] = {"include_usage": True}
        if req.temperature is not None:
            payload["temperature"] = req.temperature
        if req.max_tokens is not None:
            payload["max_tokens"] = req.max_tokens
        return payload

    def _parse_usage(self, raw_usage: Any) -> dict[str, int]:
        if not isinstance(raw_usage, dict):
            return {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        prompt_tokens = int(raw_usage.get("prompt_tokens") or 0)
        completion_tokens = int(raw_usage.get("completion_tokens") or 0)
        total_tokens = int(
            raw_usage.get("total_tokens") or (prompt_tokens + completion_tokens)
        )
        return {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
        }

    def _raise_upstream_error(
        self, status_code: int, raw_body: bytes, retry_after: str | None = None
    ) -> None:
        message = ""
        try:
            data = json.loads(raw_body.decode("utf-8", errors="replace"))
            if isinstance(data, dict) and isinstance(data.get("error"), dict):
                err_msg = data["error"].get("message")
                if err_msg:
                    message = str(err_msg)
        except ValueError:
            pass

        raise self._upstream_error(status_code, message, retry_after)

    async def chat(self, req: NormalizedRequest) -> NormalizedResponse:
        url = self._build_url()
        headers, params = self._build_auth()
        payload = self._build_payload(req, stream=False)

        try:
            async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
                resp = await client.post(
                    url, headers=headers, params=params, json=payload
                )
        except httpx.TimeoutException:
            raise GatewayError(
                status_code=504,
                code="UPSTREAM_TIMEOUT",
                message="Upstream provider timed out",
                error_type="upstream_error",
                provider=self.config.name,
            )
        except httpx.RequestError as exc:
            raise GatewayError(
                status_code=502,
                code="UPSTREAM_CONNECTION_ERROR",
                message="Could not connect to upstream provider",
                detail=str(exc),
                error_type="upstream_error",
                provider=self.config.name,
            )

        if resp.status_code >= 400:
            self._raise_upstream_error(
                resp.status_code, resp.content, resp.headers.get("retry-after")
            )

        try:
            data = resp.json()
        except ValueError:
            raise GatewayError(
                status_code=502,
                code="INVALID_UPSTREAM_RESPONSE",
                message="Upstream returned invalid JSON",
                error_type="upstream_error",
                provider=self.config.name,
            )

        if not isinstance(data, dict):
            raise GatewayError(
                status_code=502,
                code="INVALID_UPSTREAM_RESPONSE",
                message="Upstream response must be a JSON object",
                error_type="upstream_error",
                provider=self.config.name,
            )

        choices = data.get("choices")
        if (
            not isinstance(choices, list)
            or not choices
            or not isinstance(choices[0], dict)
        ):
            raise GatewayError(
                status_code=502,
                code="INVALID_UPSTREAM_RESPONSE",
                message="Upstream response is missing choices",
                error_type="upstream_error",
                provider=self.config.name,
            )

        first = choices[0]
        message = first.get("message") if isinstance(first.get("message"), dict) else {}
        content = message.get("content")

        return NormalizedResponse(
            id=str(data.get("id") or ""),
            model=str(data.get("model") or req.model),
            content="" if content is None else str(content),
            finish_reason=str(first.get("finish_reason") or "stop"),
            usage=self._parse_usage(data.get("usage")),
        )

    async def chat_stream(
        self, req: NormalizedRequest
    ) -> AsyncGenerator[dict[str, Any], None]:
        url = self._build_url()
        headers, params = self._build_auth()
        payload = self._build_payload(req, stream=True)
        try:
            async with aclosing(
                self._stream_once(req, url, headers, params, payload)
            ) as chunks:
                async for chunk in chunks:
                    yield chunk
            return
        except _StreamOptionsRejected:
            # บางค่ายไม่รู้จัก stream_options: ลองใหม่โดยไม่ขอยอด แล้วให้ระบบประมาณเอง
            payload = self._build_payload(req, stream=True, ask_usage=False)
        async with aclosing(
            self._stream_once(req, url, headers, params, payload)
        ) as chunks:
            async for chunk in chunks:
                yield chunk

    async def _stream_once(
        self,
        req: NormalizedRequest,
        url: str,
        headers: dict[str, str],
        params: dict[str, str],
        payload: dict[str, Any],
    ) -> AsyncGenerator[dict[str, Any], None]:
        saw_done = False
        saw_finish = False

        try:
            async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
                async with client.stream(
                    "POST", url, headers=headers, params=params, json=payload
                ) as resp:
                    if resp.status_code >= 400:
                        await resp.aread()
                        if (
                            resp.status_code in (400, 422)
                            and "stream_options" in payload
                            and b"stream_options" in resp.content
                        ):
                            raise _StreamOptionsRejected
                        self._raise_upstream_error(
                            resp.status_code,
                            resp.content,
                            resp.headers.get("retry-after"),
                        )

                    async for line in resp.aiter_lines():
                        # ข้ามบรรทัดว่างและคอมเมนต์ SSE เช่น : keep-alive
                        if not line or line.startswith(":") or not line.startswith("data:"):
                            continue

                        raw = line[5:].strip()
                        if raw == "[DONE]":
                            saw_done = True
                            break

                        try:
                            data = json.loads(raw)
                        except ValueError:
                            raise GatewayError(
                                status_code=502,
                                code="INVALID_UPSTREAM_RESPONSE",
                                message="Upstream sent invalid SSE JSON chunk",
                                error_type="upstream_error",
                                provider=self.config.name,
                            )

                        if not isinstance(data, dict):
                            continue

                        # กรณีค่ายปลายทางพังกลางสาย เช่น [stream_error]
                        if isinstance(data.get("error"), dict):
                            err_msg = str(
                                data["error"].get("message")
                                or "Upstream stream error"
                            )
                            raise GatewayError(
                                status_code=502,
                                code="UPSTREAM_STREAM_ERROR",
                                message="Upstream provider failed mid-stream",
                                detail=err_msg,
                                error_type="upstream_error",
                                provider=self.config.name,
                            )

                        content = ""
                        finish_reason: str | None = None
                        choices = data.get("choices")
                        if (
                            isinstance(choices, list)
                            and choices
                            and isinstance(choices[0], dict)
                        ):
                            first = choices[0]
                            delta = (
                                first.get("delta")
                                if isinstance(first.get("delta"), dict)
                                else {}
                            )
                            raw_content = delta.get("content")
                            if raw_content is not None:
                                content = str(raw_content)
                            if first.get("finish_reason") is not None:
                                finish_reason = str(first["finish_reason"])
                                saw_finish = True

                        usage = (
                            self._parse_usage(data.get("usage"))
                            if isinstance(data.get("usage"), dict)
                            else None
                        )

                        if content or finish_reason is not None or usage is not None:
                            yield {
                                "id": str(data.get("id") or ""),
                                "model": str(data.get("model") or req.model),
                                "content": content,
                                "finish_reason": finish_reason,
                                "usage": usage,
                            }
        except httpx.TimeoutException:
            raise GatewayError(
                status_code=504,
                code="UPSTREAM_TIMEOUT",
                message="Upstream provider timed out",
                error_type="upstream_error",
                provider=self.config.name,
            )
        except httpx.RequestError as exc:
            raise GatewayError(
                status_code=502,
                code="UPSTREAM_CONNECTION_ERROR",
                message="Could not connect to upstream provider",
                detail=str(exc),
                error_type="upstream_error",
                provider=self.config.name,
            )

        if not saw_done and not saw_finish:
            raise GatewayError(
                status_code=502,
                code="UPSTREAM_STREAM_INCOMPLETE",
                message="Upstream stream ended unexpectedly",
                error_type="upstream_error",
                provider=self.config.name,
            )
