import re
from typing import Any

from jsonpath_ng import parse as parse_jsonpath
from pydantic import BaseModel, ConfigDict, Field, field_validator

PLACEHOLDER_RE = re.compile(r"\{\{(.*?)\}\}")
ALLOWED_REQ_KEYS = {"model", "messages", "temperature", "max_tokens"}
ALLOWED_MSG_KEYS = {"role", "content"}


def _check_placeholders(obj: Any, allowed: set[str]) -> set[str]:
    """ตรวจชื่อ placeholder ทุกชั้น แล้วคืนชื่อที่ถูกใช้จริง"""
    used: set[str] = set()
    if isinstance(obj, str):
        for raw in PLACEHOLDER_RE.findall(obj):
            key = raw.strip()
            if key not in allowed:
                raise ValueError(
                    f"Unknown placeholder '{{{{{key}}}}}', allowed: {sorted(allowed)}"
                )
            used.add(key)
    elif isinstance(obj, list):
        for item in obj:
            used |= _check_placeholders(item, allowed)
    elif isinstance(obj, dict):
        for value in obj.values():
            used |= _check_placeholders(value, allowed)
    return used


class ResponseMapping(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str
    finish_reason: str | None = None
    blocked: str | None = None
    prompt_tokens: str | None = None
    completion_tokens: str | None = None
    total_tokens: str | None = None
    id: str | None = None
    model: str | None = None
    error_message: str | None = None

    @field_validator("*")
    @classmethod
    def check_jsonpath(cls, value: str | None) -> str | None:
        if value is None:
            return None
        path = value.strip()
        if not path.startswith("$"):
            raise ValueError("JSONPath must start with '$'")
        try:
            parse_jsonpath(path)
        except Exception as exc:
            raise ValueError(f"Invalid JSONPath '{path}': {exc}") from exc
        return path


class DynamicMapping(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_template: dict[str, Any]
    message_item_template: dict[str, Any] | None = None
    role_map: dict[str, str] = Field(default_factory=dict)
    response: ResponseMapping
    finish_reason_map: dict[str, str] = Field(default_factory=dict)
    omit_null: bool = True

    @field_validator("request_template")
    @classmethod
    def check_request_template(cls, value: dict[str, Any]) -> dict[str, Any]:
        if not value:
            raise ValueError("request_template must not be empty")
        # ขาดตัวนี้ ข้อความของผู้ใช้จะไม่ถูกส่งไปค่าย
        if "messages" not in _check_placeholders(value, ALLOWED_REQ_KEYS):
            raise ValueError("request_template must contain '{{messages}}'")
        return value

    @field_validator("message_item_template")
    @classmethod
    def check_message_item_template(
        cls, value: dict[str, Any] | None
    ) -> dict[str, Any] | None:
        if value is not None and "content" not in _check_placeholders(
            value, ALLOWED_MSG_KEYS
        ):
            raise ValueError("message_item_template must contain '{{content}}'")
        return value
