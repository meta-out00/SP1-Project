import asyncio
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.models import AdminUser, Model, Provider, Role, RoleModel
from app.db.session import AsyncSessionLocal, engine, init_db
from app.schemas.mapping import DynamicMapping

CUSTOM_MAPPING: dict[str, Any] = {
    "request_template": {
        "model_id": "{{model}}",
        "prompt_items": "{{messages}}",
        "temperature": "{{temperature}}",
    },
    "message_item_template": {"speaker": "{{role}}", "text": "{{content}}"},
    "role_map": {"user": "human", "assistant": "ai"},
    "response": {
        "content": "$.result.reply_text",
        "finish_reason": "$.result.stop_code",
        "blocked": "$.result.blocked",
        "prompt_tokens": "$.stats.in_tok",
        "completion_tokens": "$.stats.out_tok",
        "error_message": "$.err.detail",
    },
    "finish_reason_map": {"done": "stop", "safety_stop": "content_filter"},
    "omit_null": True,
}

DEMO_PROVIDERS: list[dict[str, Any]] = [
    {
        "name": "mock-openai",
        "mode": "openai_compatible",
        "base_url": "http://127.0.0.1:8001",
        "endpoint_path": "/v1/chat/completions",
        "mapping": {},
    },
    {
        "name": "mock-custom",
        "mode": "dynamic_json",
        "base_url": "http://127.0.0.1:8002",
        "endpoint_path": "/custom/generate",
        "mapping": CUSTOM_MAPPING,
    },
]

DEMO_MODELS: list[dict[str, Any]] = [
    {
        "provider_name": "mock-openai",
        "model_name": "mock-openai/gpt",
        "display_name": "Mock GPT",
        "real_model_name": "mock-gpt",
        "is_default": True,
    },
    {
        "provider_name": "mock-custom",
        "model_name": "mock-custom/fast",
        "display_name": "Mock Custom",
        "real_model_name": "custom-fast",
        "is_default": False,
    },
]

DEMO_ROLES: list[dict[str, Any]] = [
    {
        "name": "student",
        "display_name": "นักศึกษา",
        "default_quota_period": "monthly",
        "default_quota_timezone": "Asia/Bangkok",
        "default_quota_limit": 100_000,
        "default_rpm_limit": 20,
        "model_names": ["mock-openai/gpt"],
    },
    {
        "name": "instructor",
        "display_name": "อาจารย์",
        "default_quota_period": "monthly",
        "default_quota_timezone": "Asia/Bangkok",
        "default_quota_limit": 500_000,
        "default_rpm_limit": None,
        "model_names": ["mock-openai/gpt", "mock-custom/fast"],
    },
]


async def seed_admin(db: AsyncSession, username: str, password: str) -> None:
    result = await db.execute(
        select(AdminUser).where(AdminUser.username == username)
    )
    if result.scalar_one_or_none() is not None:
        print(f"[skip] admin_user: {username}")
        return

    db.add(
        AdminUser(
            username=username,
            password_hash=hash_password(password),
            is_active=True,
        )
    )
    print(f"[add] admin_user: {username}")


async def seed_providers(db: AsyncSession) -> dict[str, Provider]:
    providers: dict[str, Provider] = {}
    for spec in DEMO_PROVIDERS:
        existing = (
            await db.execute(select(Provider).where(Provider.name == spec["name"]))
        ).scalar_one_or_none()
        if existing is not None:
            print(f"[skip] provider: {spec['name']}")
            providers[spec["name"]] = existing
            continue

        mapping = spec["mapping"]
        if spec["mode"] == "dynamic_json":
            mapping = DynamicMapping.model_validate(mapping).model_dump(
                exclude_none=True
            )

        provider = Provider(
            name=spec["name"],
            mode=spec["mode"],
            base_url=spec["base_url"],
            endpoint_path=spec["endpoint_path"],
            auth_mode="none",
            mapping=mapping,
            is_active=True,
        )
        db.add(provider)
        await db.flush()
        print(f"[add] provider: {spec['name']}")
        providers[spec["name"]] = provider
    return providers


async def seed_models(
    db: AsyncSession, providers: dict[str, Provider]
) -> dict[str, Model]:
    models: dict[str, Model] = {}
    has_default = (
        await db.execute(select(Model).where(Model.is_default.is_(True)))
    ).scalars().first() is not None

    for spec in DEMO_MODELS:
        existing = (
            await db.execute(
                select(Model).where(Model.model_name == spec["model_name"])
            )
        ).scalar_one_or_none()
        if existing is not None:
            print(f"[skip] model: {spec['model_name']}")
            models[spec["model_name"]] = existing
            continue

        # กันชนกับ Partial Unique Index uq_models_single_default หากมีโมเดลเริ่มต้นอยู่แล้ว
        is_default = bool(spec["is_default"]) and not has_default
        if is_default:
            has_default = True

        model = Model(
            provider_id=providers[spec["provider_name"]].id,
            model_name=spec["model_name"],
            display_name=spec["display_name"],
            real_model_name=spec["real_model_name"],
            is_default=is_default,
            is_active=True,
        )
        db.add(model)
        await db.flush()
        print(f"[add] model: {spec['model_name']} (default={is_default})")
        models[spec["model_name"]] = model
    return models


async def seed_roles(db: AsyncSession, models: dict[str, Model]) -> None:
    default_model = (
        await db.execute(
            select(Model).where(Model.is_default.is_(True), Model.is_active.is_(True))
        )
    ).scalars().first()

    for spec in DEMO_ROLES:
        existing = (
            await db.execute(select(Role).where(Role.name == spec["name"]))
        ).scalar_one_or_none()
        if existing is not None:
            print(f"[skip] role: {spec['name']}")
            continue

        role = Role(
            name=spec["name"],
            display_name=spec["display_name"],
            default_quota_period=spec["default_quota_period"],
            default_quota_timezone=spec["default_quota_timezone"],
            default_quota_limit=spec["default_quota_limit"],
            default_rpm_limit=spec["default_rpm_limit"],
            is_active=True,
        )
        db.add(role)
        await db.flush()

        target_ids = {
            models[name].id for name in spec["model_names"] if name in models
        }
        if default_model is not None:
            target_ids.add(default_model.id)

        db.add_all(
            [RoleModel(role_id=role.id, model_id=mid) for mid in sorted(target_ids)]
        )
        print(f"[add] role: {spec['name']}")


async def main() -> None:
    settings = get_settings()
    await init_db()

    try:
        async with AsyncSessionLocal() as db:
            await seed_admin(db, settings.admin_username, settings.admin_password)
            providers = await seed_providers(db)
            models = await seed_models(db, providers)
            await seed_roles(db, models)
            await db.commit()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
