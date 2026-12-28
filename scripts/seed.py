import asyncio

from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.models import AdminUser
from app.db.session import AsyncSessionLocal, engine, init_db


async def main() -> None:
    settings = get_settings()
    await init_db()

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(AdminUser).where(AdminUser.username == settings.admin_username)
        )
        existing = result.scalar_one_or_none()

        if existing is None:
            db.add(
                AdminUser(
                    username=settings.admin_username,
                    password_hash=hash_password(settings.admin_password),
                    is_active=True,
                )
            )
            await db.commit()
            print(f"[add] admin_user: {settings.admin_username}")
        else:
            print(f"[skip] admin_user: {settings.admin_username}")

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
