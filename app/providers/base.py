from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any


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
    include_usage: bool = False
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


class BaseProvider(ABC):
    def __init__(self, config: ProviderConfig) -> None:
        self.config = config

    @abstractmethod
    async def chat(self, req: NormalizedRequest) -> NormalizedResponse:
        pass

    @abstractmethod
    def chat_stream(
        self, req: NormalizedRequest
    ) -> AsyncIterator[dict[str, Any]]:
        pass
