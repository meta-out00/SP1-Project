from app.core.errors import GatewayError
from app.providers.base import BaseProvider, ProviderConfig
from app.providers.dynamic_json import DynamicJsonProvider
from app.providers.openai_compatible import OpenAICompatibleProvider

PROVIDER_CLASSES: dict[str, type[BaseProvider]] = {
    "openai_compatible": OpenAICompatibleProvider,
    "dynamic_json": DynamicJsonProvider,
}


def get_provider(config: ProviderConfig) -> BaseProvider:
    provider_cls = PROVIDER_CLASSES.get(config.mode)
    if provider_cls is None:
        raise GatewayError(
            status_code=500,
            code="unsupported_provider_mode",
            message=f"Unsupported provider mode: '{config.mode}'",
            error_type="configuration_error",
            provider=config.name,
        )
    return provider_cls(config)
