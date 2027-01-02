from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from typing import Any

from app.core.errors import GatewayError


@dataclass
class ProviderConfig:
    name: str
    mode: str
    base_url: str
    endpoint_path: str
    auth_mode: str = "none"
    auth_key_name: str | None = None
    api_key: str | None = None
    timeout_seconds: float = 30.0
    mapping: dict[str, Any] = field(default_factory=dict)


@dataclass
class NormalizedRequest:
    model: str
    messages: list[dict[str, Any]]
    stream: bool = False
    temperature: float | None = None
    max_tokens: int | None = None


@dataclass
class NormalizedResponse:
    id: str
    model: str
    content: str
    finish_reason: str = "stop"
    usage: dict[str, int] = field(
        default_factory=lambda: {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
        }
    )


def _parse_retry_after(value: str | None) -> int | None:
    # รองรับเฉพาะแบบจำนวนวินาที (ไม่รองรับแบบวันที่)
    if value and value.strip().isdecimal():
        return int(value.strip())
    return None


class BaseProvider(ABC):
    def __init__(self, config: ProviderConfig) -> None:
        self.config = config

    def _build_url(self) -> str:
        base = self.config.base_url.rstrip("/")
        path = self.config.endpoint_path.lstrip("/")
        return f"{base}/{path}"

    def _build_auth(self) -> tuple[dict[str, str], dict[str, str]]:
        """คืน (headers, params) สำหรับยืนยันตัวตนกับค่าย"""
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

    def _upstream_error(
        self, status_code: int, detail: str, retry_after: str | None = None
    ) -> GatewayError:
        """แปลง HTTP error ของค่ายเป็นรหัสกลาง โดยเก็บข้อความดิบไว้ใน detail เท่านั้น"""
        retryable = False
        wait: int | None = None
        if status_code == 400:
            out_status, code = 400, "UPSTREAM_BAD_REQUEST"
            message = "Upstream provider rejected the request"
        elif status_code in (401, 403):
            out_status, code = 502, "UPSTREAM_AUTH_ERROR"
            message = "Upstream provider authentication failed"
        elif status_code == 429:
            out_status, code = 429, "UPSTREAM_RATE_LIMITED"
            message = "Upstream provider is rate limiting requests"
            retryable, wait = True, _parse_retry_after(retry_after)
        elif status_code >= 500:
            out_status, code = 502, "UPSTREAM_SERVER_ERROR"
            message = "Upstream provider is currently unavailable"
            retryable, wait = True, _parse_retry_after(retry_after)
        else:
            out_status, code = 502, "UPSTREAM_ERROR"
            message = "Upstream provider returned an error"
            retryable = status_code == 408
        return GatewayError(
            status_code=out_status,
            code=code,
            message=message,
            error_type="upstream_error",
            provider=self.config.name,
            retryable=retryable,
            retry_after=wait,
            detail=f"HTTP {status_code}: {detail}" if detail else f"HTTP {status_code}",
        )

    @abstractmethod
    async def chat(self, req: NormalizedRequest) -> NormalizedResponse:
        pass

    @abstractmethod
    def chat_stream(
        self, req: NormalizedRequest
    ) -> AsyncGenerator[dict[str, Any], None]:
        pass
