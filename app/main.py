from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.admin import router as admin_router
from app.api.admin_manage import router as admin_manage_router
from app.api.client import router as client_router
from app.core.errors import GatewayError, gateway_error_handler
from app.db.session import engine, init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield
    await engine.dispose()


app = FastAPI(title="AI Gateway (Project-SP1)", lifespan=lifespan)

app.add_exception_handler(GatewayError, gateway_error_handler)
app.include_router(client_router)
app.include_router(admin_router)
app.include_router(admin_manage_router)


@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}
