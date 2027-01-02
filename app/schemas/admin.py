from datetime import UTC, datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from app.schemas.mapping import DynamicMapping

ProviderMode = Literal["openai_compatible", "dynamic_json"]
AuthMode = Literal["none", "bearer", "header", "query"]
QuotaPeriod = Literal["daily", "monthly"]


def _validate_tz(value: str) -> str:
    tz_name = value.strip()
    try:
        ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"Invalid timezone '{tz_name}'") from exc
    return tz_name


class AdminLoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1)


class AdminLoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_minutes: int


# --- Providers ---
class ProviderCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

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
        if self.auth_mode in ("header", "query") and not self.auth_key_name:
            raise ValueError(
                "auth_key_name is required when auth_mode is header or query"
            )
        if self.auth_mode != "none" and not self.api_key:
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
    model_config = ConfigDict(str_strip_whitespace=True)

    provider_id: int
    model_name: str = Field(min_length=1, max_length=150)
    display_name: str | None = Field(default=None, max_length=150)
    real_model_name: str = Field(min_length=1, max_length=150)
    is_default: bool = False
    is_active: bool = True


class ModelOut(BaseModel):
    id: int
    provider_id: int
    provider_name: str
    model_name: str
    display_name: str | None
    real_model_name: str
    is_default: bool
    is_active: bool
    created_at: datetime
    updated_at: datetime


# --- Roles ---
class RoleCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=50)
    display_name: str | None = Field(default=None, max_length=100)
    default_quota_period: QuotaPeriod = "monthly"
    default_quota_timezone: str = Field(default="Asia/Bangkok", max_length=64)
    default_quota_limit: int = Field(default=100_000, gt=0)
    default_rpm_limit: int | None = Field(default=None, gt=0)
    is_active: bool = True
    model_ids: list[int] = Field(default_factory=list)

    @field_validator("default_quota_timezone")
    @classmethod
    def check_tz(cls, value: str) -> str:
        return _validate_tz(value)


class RoleOut(BaseModel):
    id: int
    name: str
    display_name: str
    default_quota_period: str
    default_quota_timezone: str
    default_quota_limit: int
    default_rpm_limit: int | None
    is_active: bool
    model_ids: list[int]
    model_names: list[str]
    created_at: datetime
    updated_at: datetime


# --- API Keys ---
class ApiKeyCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    owner_label: str = Field(min_length=1, max_length=150)
    role_id: int
    quota_period: QuotaPeriod | None = None
    quota_timezone: str | None = Field(default=None, max_length=64)
    quota_limit: int | None = Field(default=None, gt=0)
    rpm_limit: int | None = Field(default=None, gt=0)
    expires_at: datetime | None = None

    @field_validator("quota_timezone")
    @classmethod
    def check_tz(cls, value: str | None) -> str | None:
        return _validate_tz(value) if value is not None else None

    @field_validator("expires_at")
    @classmethod
    def ensure_tz(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


class ApiKeyOut(BaseModel):
    id: int
    owner_label: str
    key_prefix: str
    role_id: int
    role_name: str
    quota_period: str
    quota_timezone: str
    quota_limit: int
    quota_used: int
    quota_reset_at: datetime | None
    rpm_limit: int | None
    expires_at: datetime | None
    is_active: bool
    revoked_at: datetime | None
    last_used_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ApiKeyCreatedOut(ApiKeyOut):
    api_key: str


# --- Usage Logs ---
class RequestLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    request_id: str
    api_key_id: int | None
    model_id: int | None
    provider_id: int | None
    input_tokens: int
    output_tokens: int
    status_code: int
    error_code: str | None
    latency_ms: int
    is_stream: bool
    created_at: datetime
