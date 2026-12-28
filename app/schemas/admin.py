from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict , Field, ValidationError, field_validator, model_validator

from app.schemas.mapping import DynamicMapping

ProviderMode = Literal["openai_compatible", "dynamic_json"]
AuthMode = Literal["none", "bearer", "header", "query"]


class AdminLoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1)


class AdminLoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_minutes: int


# --- Providers ---
class ProviderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    mode: ProviderMode
    base_url: str = Field(min_length=1, max_length=500)
    endpoint_path: str = Field(min_length=1, max_length=255)
    auth_mode: AuthMode = "none"
    auth_key_name: str | None = Field(default=None, max_length=100)
    api_key: str | None = None
    timeout_seconds: float = Field(default=30.0, gt=0, le=300)
    mapping: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True

    @model_validator(mode="after")
    def validate_provider(self) -> "ProviderCreate":
        if not self.base_url.startswith(("http://", "https://")):
            raise ValueError("base_url must start with http:// or https://")
        if self.auth_mode in ("header", "query") and not (
            self.auth_key_name and self.auth_key_name.strip()
        ):
            raise ValueError(
                "auth_key_name is required when auth_mode is header or query"
            )
        if self.auth_mode != "none" and not (self.api_key and self.api_key.strip()):
            raise ValueError("api_key is required when auth_mode is not none")
        if self.mode == "dynamic_json":
            try:
                validated = DynamicMapping.model_validate(self.mapping)
            except ValidationError as exc:
                err = exc.errors()[0]
                loc = ".".join(str(p) for p in err["loc"])
                raise ValueError(
                    f"Invalid mapping ({loc}): {err['msg']}"
                ) from exc
            self.mapping = validated.model_dump(exclude_none=True)
        return self


class ProviderOut(BaseModel):
    id: int
    name: str
    mode: str
    base_url: str
    endpoint_path: str
    auth_mode: str
    auth_key_name: str | None
    has_api_key: bool
    timeout_seconds: float
    mapping: dict[str, Any]
    is_active: bool
    created_at: datetime
    updated_at: datetime


# --- Models ---
class ModelCreate(BaseModel):
    provider_id: int
    name: str = Field(min_length=1, max_length=100)
    upstream_model: str = Field(min_length=1, max_length=100)
    is_default: bool = False
    is_active: bool = True


class ModelOut(BaseModel):
    id: int
    provider_id: int
    provider_name: str
    name: str
    upstream_model: str
    is_default: bool
    is_active: bool
    created_at: datetime
    updated_at: datetime


# --- Roles ---
class RoleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    description: str | None = Field(default=None, max_length=255)
    rpm_limit: int | None = Field(default=None, gt=0)
    model_ids: list[int] = Field(default_factory=list)


class RoleOut(BaseModel):
    id: int
    name: str
    description: str | None
    rpm_limit: int | None
    model_ids: list[int]
    model_names: list[str]
    created_at: datetime


# --- API Keys ---
class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    role_id: int
    rpm_limit: int | None = Field(default=None, gt=0)
    quota_limit: int | None = Field(default=None, gt=0)
    expires_at: datetime | None = None

    @field_validator("expires_at")
    @classmethod
    def ensure_tz(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


class ApiKeyOut(BaseModel):
    id: int
    name: str
    key_prefix: str
    role_id: int
    role_name: str
    is_active: bool
    revoked_at: datetime | None
    expires_at: datetime | None
    rpm_limit: int | None
    quota_limit: int | None
    quota_used: int
    last_used_at: datetime | None
    created_at: datetime


class ApiKeyCreatedOut(ApiKeyOut):
    api_key: str


# --- Logs ---
class RequestLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    api_key_id: int | None
    role_name: str | None
    provider_name: str | None
    model_name: str | None
    upstream_model: str | None
    is_stream: bool
    status_code: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    latency_ms: int
    error_code: str | None
    created_at: datetime