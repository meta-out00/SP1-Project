from fastapi import Depends, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import GatewayError
from app.core.security import decode_access_token
from app.db.models import AdminUser
from app.db.session import get_db

bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_admin(
    creds: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> AdminUser:
    if creds is None or creds.scheme.lower() != "bearer":
        raise GatewayError(
            status_code=401,
            code="missing_token",
            message="Missing Bearer token",
            error_type="authentication_error",
        )

    payload = decode_access_token(creds.credentials)
    try:
        admin_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError):
        raise GatewayError(
            status_code=401,
            code="invalid_token",
            message="Invalid token subject",
            error_type="authentication_error",
        )

    result = await db.execute(
        select(AdminUser).where(
            AdminUser.id == admin_id,
            AdminUser.is_active.is_(True),
        )
    )
    admin = result.scalar_one_or_none()
    if admin is None:
        raise GatewayError(
            status_code=401,
            code="invalid_token",
            message="Admin user not found or inactive",
            error_type="authentication_error",
        )
    return admin
