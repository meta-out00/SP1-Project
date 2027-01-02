from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import delete, select, update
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
from app.services.access import compute_next_reset

router = APIRouter(prefix="/admin", tags=["admin"])


def _err(status_code: int, code: str, message: str) -> GatewayError:
    return GatewayError(
        status_code=status_code,
        code=code,
        message=message,
        retryable=False,
    )


def _constraint_name(exc: IntegrityError) -> str | None:
    """ชื่อ constraint ที่ถูกละเมิด (asyncpg เก็บไว้ใน error ต้นเหตุ)"""
    return getattr(getattr(exc.orig, "__cause__", None), "constraint_name", None)


def _to_model_out(m: Model, provider_name: str) -> ModelOut:
    return ModelOut(
        id=m.id,
        provider_id=m.provider_id,
        provider_name=provider_name,
        model_name=m.model_name,
        display_name=m.display_name,
        real_model_name=m.real_model_name,
        is_default=m.is_default,
        is_active=m.is_active,
        created_at=m.created_at,
        updated_at=m.updated_at,
    )


def _to_role_out(
    r: Role, model_ids: list[int], model_names: list[str]
) -> RoleOut:
    return RoleOut(
        id=r.id,
        name=r.name,
        display_name=r.display_name,
        default_quota_period=r.default_quota_period,
        default_quota_timezone=r.default_quota_timezone,
        default_quota_limit=r.default_quota_limit,
        default_rpm_limit=r.default_rpm_limit,
        is_active=r.is_active,
        model_ids=model_ids,
        model_names=model_names,
        created_at=r.created_at,
        updated_at=r.updated_at,
    )


def _to_key_out(k: ApiKey, role_name: str) -> ApiKeyOut:
    return ApiKeyOut(
        id=k.id,
        owner_label=k.owner_label,
        key_prefix=k.key_prefix,
        role_id=k.role_id,
        role_name=role_name,
        quota_period=k.quota_period,
        quota_timezone=k.quota_timezone,
        quota_limit=k.quota_limit,
        quota_used=k.quota_used,
        quota_reset_at=k.quota_reset_at,
        rpm_limit=k.rpm_limit,
        expires_at=k.expires_at,
        is_active=k.is_active,
        revoked_at=k.revoked_at,
        last_used_at=k.last_used_at,
        created_at=k.created_at,
        updated_at=k.updated_at,
    )


async def _validate_models(db: AsyncSession, model_ids: list[int]) -> list[Model]:
    unique_ids = list(dict.fromkeys(model_ids))
    if not unique_ids:
        return []
    rows = (
        await db.execute(
            select(Model).where(Model.id.in_(unique_ids)).order_by(Model.id)
        )
    ).scalars().all()
    found = {m.id for m in rows}
    missing = [mid for mid in unique_ids if mid not in found]
    if missing:
        raise _err(404, "MODEL_NOT_FOUND", f"Model IDs not found: {missing}")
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
    # FR-01: default ต้องใช้งานได้จริง ตรวจก่อนปลด default ตัวเดิม
    if payload.is_default and not payload.is_active:
        raise _err(
            400, "DEFAULT_MODEL_INACTIVE", "Default model must be active"
        )

    provider = await db.get(Provider, payload.provider_id)
    if provider is None:
        raise _err(
            404, "PROVIDER_NOT_FOUND", f"Provider id={payload.provider_id} not found"
        )

    provider_name = provider.name
    model_name = payload.model_name

    if payload.is_default:
        await db.execute(
            update(Model).where(Model.is_default.is_(True)).values(is_default=False)
        )

    model = Model(
        provider_id=provider.id,
        model_name=model_name,
        display_name=payload.display_name or None,
        real_model_name=payload.real_model_name,
        is_default=payload.is_default,
        is_active=payload.is_active,
    )
    db.add(model)
    try:
        await db.flush()
        # FR-12 / FR-16: ตั้ง is_default แล้วต้องเปิดสิทธิ์ให้ทุกกลุ่มใช้งานได้
        if payload.is_default:
            role_ids = (await db.execute(select(Role.id))).scalars().all()
            db.add_all([RoleModel(role_id=rid, model_id=model.id) for rid in role_ids])
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        constraint = _constraint_name(exc)
        if constraint == "ix_models_model_name":
            raise _err(
                409, "MODEL_NAME_EXISTS", f"Model '{model_name}' already exists"
            )
        if constraint == "uq_models_single_default":
            raise _err(
                409,
                "DEFAULT_MODEL_CONFLICT",
                "Another default model was set at the same time, please try again",
            )
        raise _err(
            409, "MODEL_CONFLICT", "Model conflicts with existing or changed data"
        )
    await db.refresh(model)
    return _to_model_out(model, provider_name)


@router.delete("/models/{model_id}", status_code=204)
async def delete_model(
    model_id: int,
    _admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    # สิทธิ์ใน role_models ถูกลบตาม (CASCADE) ส่วน log ยังอยู่ (SET NULL)
    deleted_id = (
        await db.execute(
            delete(Model)
            .where(Model.id == model_id, Model.is_default.is_(False))
            .returning(Model.id)
        )
    ).scalar_one_or_none()
    await db.commit()
    if deleted_id is not None:
        return
    if await db.get(Model, model_id) is None:
        raise _err(404, "MODEL_NOT_FOUND", f"Model id={model_id} not found")
    # ลบ default แล้วผู้ใช้ที่ไม่ระบุโมเดลจะเรียกไม่ได้เลย
    raise _err(
        409,
        "DEFAULT_MODEL_IN_USE",
        "Cannot delete the default model, set another default model first",
    )


# --- Roles ---
@router.get("/roles", response_model=list[RoleOut])
async def list_roles(
    _admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> list[RoleOut]:
    rows = (
        await db.execute(select(Role).options(selectinload(Role.models)).order_by(Role.id))
    ).scalars().all()
    results: list[RoleOut] = []
    for r in rows:
        sorted_models = sorted(r.models, key=lambda m: m.id)
        results.append(
            _to_role_out(
                r,
                [m.id for m in sorted_models],
                [m.model_name for m in sorted_models],
            )
        )
    return results


@router.post("/roles", response_model=RoleOut, status_code=201)
async def create_role(
    payload: RoleCreate,
    _admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> RoleOut:
    models = await _validate_models(db, payload.model_ids)
    # FR-12: แนบโมเดลเริ่มต้นกลางให้กลุ่มใหม่อัตโนมัติหากยังไม่อยู่ใน model_ids
    default_model = (
        await db.execute(
            select(Model).where(Model.is_default.is_(True), Model.is_active.is_(True))
        )
    ).scalars().first()
    if default_model is not None and all(m.id != default_model.id for m in models):
        models.append(default_model)
        models.sort(key=lambda m: m.id)

    name = payload.name
    model_ids = [m.id for m in models]
    model_names = [m.model_name for m in models]

    role = Role(
        name=name,
        display_name=payload.display_name or name,
        default_quota_period=payload.default_quota_period,
        default_quota_timezone=payload.default_quota_timezone,
        default_quota_limit=payload.default_quota_limit,
        default_rpm_limit=payload.default_rpm_limit,
        is_active=payload.is_active,
    )
    db.add(role)
    try:
        await db.flush()
        db.add_all([RoleModel(role_id=role.id, model_id=mid) for mid in model_ids])
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise _err(409, "ROLE_NAME_EXISTS", f"Role '{name}' already exists")
    await db.refresh(role)
    return _to_role_out(role, model_ids, model_names)


@router.delete("/roles/{role_id}", status_code=204)
async def delete_role(
    role_id: int,
    _admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    try:
        deleted_id = (
            await db.execute(
                delete(Role).where(Role.id == role_id).returning(Role.id)
            )
        ).scalar_one_or_none()
        await db.commit()
    except IntegrityError:
        # FK แบบ RESTRICT: ยังมีคีย์ผูกอยู่ (รวมคีย์ที่ revoke แล้ว)
        await db.rollback()
        raise _err(
            409, "ROLE_IN_USE", "Role still has API keys (including revoked keys)"
        )
    if deleted_id is None:
        raise _err(404, "ROLE_NOT_FOUND", f"Role id={role_id} not found")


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
        raise _err(404, "ROLE_NOT_FOUND", f"Role id={payload.role_id} not found")

    role_name = role.name
    quota_period = payload.quota_period or role.default_quota_period
    quota_timezone = payload.quota_timezone or role.default_quota_timezone
    quota_limit = (
        payload.quota_limit
        if payload.quota_limit is not None
        else role.default_quota_limit
    )

    raw_key = generate_virtual_api_key()
    key = ApiKey(
        role_id=role.id,
        owner_label=payload.owner_label,
        key_prefix=raw_key[:10],
        key_hash=hash_api_key(raw_key),
        quota_period=quota_period,
        quota_timezone=quota_timezone,
        quota_limit=quota_limit,
        quota_used=0,
        quota_reset_at=compute_next_reset(
            datetime.now(UTC), quota_period, quota_timezone
        ),
        rpm_limit=payload.rpm_limit,
        expires_at=payload.expires_at,
        is_active=True,
    )
    db.add(key)
    await db.commit()
    await db.refresh(key)
    return ApiKeyCreatedOut(**_to_key_out(key, role_name).model_dump(), api_key=raw_key)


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
        raise _err(404, "API_KEY_NOT_FOUND", f"API key id={key_id} not found")

    role_name = key.role.name
    key.is_active = False
    if key.revoked_at is None:
        key.revoked_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(key)
    return _to_key_out(key, role_name)


# --- Usage Logs ---
@router.get("/usage-logs", response_model=list[RequestLogOut])
async def list_usage_logs(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    api_key_id: int | None = None,
    model_id: int | None = None,
    status_code: int | None = None,
    error_code: str | None = None,
    _admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> list[RequestLogOut]:
    stmt = (
        select(RequestLog)
        .order_by(RequestLog.id.desc())
        .offset(offset)
        .limit(limit)
    )
    if api_key_id is not None:
        stmt = stmt.where(RequestLog.api_key_id == api_key_id)
    if model_id is not None:
        stmt = stmt.where(RequestLog.model_id == model_id)
    if status_code is not None:
        stmt = stmt.where(RequestLog.status_code == status_code)
    if error_code is not None and error_code.strip():
        stmt = stmt.where(RequestLog.error_code == error_code.strip())
    rows = (await db.execute(stmt)).scalars().all()
    return [RequestLogOut.model_validate(row) for row in rows]
