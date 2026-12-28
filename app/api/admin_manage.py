from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_admin
from app.core.errors import GatewayError
from app.core.security import generate_virtual_api_key, hash_api_key
from app.db.models import AdminUser, ApiKey, Model, Provider, RequestLog, Role, RoleModel
from app.db.session import get_db
from app.schemas.admin import (
    ApiKeyCreate,
    ApiKeyCreatedOut,
    ApiKeyOut,
    ModelCreate,
    ModelOut,
    RequestLogOut,
    RoleCreate,
    RoleOut,
)

router = APIRouter(prefix="/admin", tags=["admin"])


def _err(status_code: int, code: str, message: str) -> GatewayError:
    return GatewayError(
        status_code=status_code,
        code=code,
        message=message,
        error_type="invalid_request_error",
    )


def _to_model_out(m: Model, provider_name: str) -> ModelOut:
    return ModelOut(
        id=m.id,
        provider_id=m.provider_id,
        provider_name=provider_name,
        name=m.name,
        upstream_model=m.upstream_model,
        is_default=m.is_default,
        is_active=m.is_active,
        created_at=m.created_at,
        updated_at=m.updated_at,
    )


def _to_role_out(r: Role, models: list[Model]) -> RoleOut:
    return RoleOut(
        id=r.id,
        name=r.name,
        description=r.description,
        rpm_limit=r.rpm_limit,
        model_ids=[m.id for m in models],
        model_names=[m.name for m in models],
        created_at=r.created_at,
    )


def _to_key_out(k: ApiKey, role_name: str) -> ApiKeyOut:
    return ApiKeyOut(
        id=k.id,
        name=k.name,
        key_prefix=k.key_prefix,
        role_id=k.role_id,
        role_name=role_name,
        is_active=k.is_active,
        revoked_at=k.revoked_at,
        expires_at=k.expires_at,
        rpm_limit=k.rpm_limit,
        quota_limit=k.quota_limit,
        quota_used=k.quota_used,
        last_used_at=k.last_used_at,
        created_at=k.created_at,
    )


async def _validate_models(db: AsyncSession, model_ids: list[int]) -> list[Model]:
    unique_ids = list(dict.fromkeys(model_ids))
    if not unique_ids:
        return []
    rows = (
        await db.execute(select(Model).where(Model.id.in_(unique_ids)).order_by(Model.id))
    ).scalars().all()
    found = {m.id for m in rows}
    missing = [mid for mid in unique_ids if mid not in found]
    if missing:
        raise _err(404, "model_not_found", f"Model IDs not found: {missing}")
    return list(rows)


# --- Models ---
@router.get("/models", response_model=list[ModelOut])
async def list_models(
    _admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> list[ModelOut]:
    rows = (
        await db.execute(
            select(Model).options(selectinload(Model.provider)).order_by(Model.id)
        )
    ).scalars().all()
    return [_to_model_out(m, m.provider.name) for m in rows]


@router.post("/models", response_model=ModelOut, status_code=201)
async def create_model(
    payload: ModelCreate,
    _admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> ModelOut:
    provider = await db.get(Provider, payload.provider_id)
    if provider is None:
        raise _err(404, "provider_not_found", f"Provider id={payload.provider_id} not found")

    if payload.is_default:
        await db.execute(update(Model).values(is_default=False))

    model = Model(
        provider_id=provider.id,
        name=payload.name.strip(),
        upstream_model=payload.upstream_model.strip(),
        is_default=payload.is_default,
        is_active=payload.is_active,
    )
    db.add(model)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise _err(409, "model_name_exists", f"Model '{model.name}' already exists")
    await db.refresh(model)
    return _to_model_out(model, provider.name)


# --- Roles ---
@router.get("/roles", response_model=list[RoleOut])
async def list_roles(
    _admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> list[RoleOut]:
    rows = (
        await db.execute(select(Role).options(selectinload(Role.models)).order_by(Role.id))
    ).scalars().all()
    return [_to_role_out(r, sorted(r.models, key=lambda m: m.id)) for r in rows]


@router.post("/roles", response_model=RoleOut, status_code=201)
async def create_role(
    payload: RoleCreate,
    _admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> RoleOut:
    models = await _validate_models(db, payload.model_ids)
    role = Role(
        name=payload.name.strip(),
        description=payload.description.strip() if payload.description else None,
        rpm_limit=payload.rpm_limit,
    )
    db.add(role)
    try:
        await db.flush()
        db.add_all([RoleModel(role_id=role.id, model_id=m.id) for m in models])
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise _err(409, "role_name_exists", f"Role '{role.name}' already exists")
    await db.refresh(role)
    return _to_role_out(role, models)


# --- API Keys ---
@router.get("/api-keys", response_model=list[ApiKeyOut])
async def list_api_keys(
    _admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> list[ApiKeyOut]:
    rows = (
        await db.execute(
            select(ApiKey).options(selectinload(ApiKey.role)).order_by(ApiKey.id)
        )
    ).scalars().all()
    return [_to_key_out(k, k.role.name) for k in rows]


@router.post("/api-keys", response_model=ApiKeyCreatedOut, status_code=201)
async def create_api_key(
    payload: ApiKeyCreate,
    _admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> ApiKeyCreatedOut:
    role = await db.get(Role, payload.role_id)
    if role is None:
        raise _err(404, "role_not_found", f"Role id={payload.role_id} not found")

    raw_key = generate_virtual_api_key()
    key = ApiKey(
        name=payload.name.strip(),
        key_prefix=raw_key[:10],
        key_hash=hash_api_key(raw_key),
        role_id=role.id,
        is_active=True,
        rpm_limit=payload.rpm_limit,
        quota_limit=payload.quota_limit,
        expires_at=payload.expires_at,
    )
    db.add(key)
    await db.commit()
    await db.refresh(key)
    return ApiKeyCreatedOut(**_to_key_out(key, role.name).model_dump(), api_key=raw_key)


@router.post("/api-keys/{key_id}/revoke", response_model=ApiKeyOut)
async def revoke_api_key(
    key_id: int,
    _admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> ApiKeyOut:
    key = (
        await db.execute(
            select(ApiKey).options(selectinload(ApiKey.role)).where(ApiKey.id == key_id)
        )
    ).scalar_one_or_none()
    if key is None:
        raise _err(404, "api_key_not_found", f"API key id={key_id} not found")

    key.is_active = False
    if key.revoked_at is None:
        key.revoked_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(key)
    return _to_key_out(key, key.role.name)


# --- Logs ---
@router.get("/logs", response_model=list[RequestLogOut])
async def list_logs(
    limit: int = Query(default=50, ge=1, le=200),
    status_code: int | None = None,
    _admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> list[RequestLogOut]:
    stmt = select(RequestLog).order_by(RequestLog.id.desc()).limit(limit)
    if status_code is not None:
        stmt = stmt.where(RequestLog.status_code == status_code)
    rows = (await db.execute(stmt)).scalars().all()
    return [RequestLogOut.model_validate(row) for row in rows]