from app.core.errors import GatewayError
from app.core.security import decrypt_secret
from app.db.models import Provider
from app.providers.base import BaseProvider, ProviderConfig
from app.providers.dynamic_json import DynamicJsonProvider
from app.providers.openai_compatible import OpenAICompatibleProvider

PROVIDER_CLASSES: dict[str, type[BaseProvider]] = {
    "openai_compatible": OpenAICompatibleProvider,
    "dynamic_json": DynamicJsonProvider,
}


def to_provider_config(p: Provider) -> ProviderConfig:
    """แปลงแถวจากฐานข้อมูลเป็นค่าที่ adapter ใช้ (ถอดรหัสคีย์ค่ายแล้ว ห้ามส่งออก API)"""
    api_key = decrypt_secret(p.encrypted_api_key) if p.encrypted_api_key else None
    return ProviderConfig(
        name=p.name,
        mode=p.mode,
        base_url=p.base_url,
        endpoint_path=p.endpoint_path,
        auth_mode=p.auth_mode,
        auth_key_name=p.auth_key_name,
        api_key=api_key,
        timeout_seconds=p.timeout_seconds,
        mapping=p.mapping or {},
    )


def get_provider(config: ProviderConfig) -> BaseProvider:
    provider_cls = PROVIDER_CLASSES.get(config.mode)
    if provider_cls is None:
        raise GatewayError(
            status_code=500,
            code="UNSUPPORTED_PROVIDER_MODE",
            message=f"Unsupported provider mode: '{config.mode}'",
            error_type="configuration_error",
            provider=config.name,
        )
    return provider_cls(config)
