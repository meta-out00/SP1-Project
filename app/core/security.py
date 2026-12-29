import hashlib
import hmac
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote, quote_plus

import bcrypt
import jwt
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings
from app.core.errors import GatewayError

_SENSITIVE_SUBSTRINGS = (
    "authorization",
    "api_key",
    "api-key",
    "apikey",
    "secret",
    "password",
    "token",
    "cookie",
)


# 1. Virtual API Key (ผู้ใช้ Gateway)
def generate_virtual_api_key(prefix: str = "gw") -> str:
    return f"{prefix}_{secrets.token_urlsafe(24)}"


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def verify_api_key_hash(raw_key: str, expected_hash: str) -> bool:
    return hmac.compare_digest(hash_api_key(raw_key), expected_hash)


# 2. Provider API Key (คีย์ค่าย AI ของแอดมิน)
def encrypt_secret(plain: str) -> str:
    fernet = Fernet(get_settings().fernet_key.encode("utf-8"))
    return fernet.encrypt(plain.encode("utf-8")).decode("utf-8")


def decrypt_secret(token: str) -> str:
    fernet = Fernet(get_settings().fernet_key.encode("utf-8"))
    try:
        return fernet.decrypt(token.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        raise GatewayError(
            status_code=500,
            code="SECRET_DECRYPT_FAILED",
            message="Failed to decrypt stored provider secret",
            error_type="configuration_error",
        )


# 3. Admin Password
def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


# 4. Admin JWT
def create_access_token(
    subject: str, extra: dict[str, Any] | None = None
) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    payload: dict[str, Any] = dict(extra) if extra else {}
    payload.update(
        {
            "sub": subject,
            "iat": now,
            "exp": now + timedelta(minutes=settings.jwt_expire_minutes),
        }
    )
    return jwt.encode(
        payload, settings.jwt_secret, algorithm=settings.jwt_algorithm
    )


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        return jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["exp", "sub"]},
        )
    except jwt.ExpiredSignatureError:
        raise GatewayError(
            status_code=401,
            code="TOKEN_EXPIRED",
            message="Access token has expired",
            error_type="authentication_error",
        )
    except jwt.InvalidTokenError:
        raise GatewayError(
            status_code=401,
            code="INVALID_TOKEN",
            message="Invalid access token",
            error_type="authentication_error",
        )


# 5. Redact (ปิดบังค่าลับก่อนส่งออกหรือเก็บ log)
def _is_sensitive_key(key: str) -> bool:
    low = key.lower()
    return low == "key" or any(part in low for part in _SENSITIVE_SUBSTRINGS)


def redact_secrets(data: Any) -> Any:
    if isinstance(data, dict):
        return {
            k: (None if v is None else "***")
            if _is_sensitive_key(str(k))
            else redact_secrets(v)
            for k, v in data.items()
        }
    if isinstance(data, list):
        return [redact_secrets(item) for item in data]
    return data


_BEARER_RE = re.compile(r"(bearer\s+)[^\s\"',}]+", re.IGNORECASE)


def redact_text(value: str, secret: str | None) -> str:
    """ปิดบังคีย์ค่ายที่อาจถูกสะท้อนกลับมาในเนื้อข้อความ"""
    if secret:
        for form in {secret, quote(secret, safe=""), quote_plus(secret)}:
            value = value.replace(form, "***")
    return _BEARER_RE.sub(r"\1***", value)
