from fastapi import FastAPI
from app.api.client import router as client_router
from app.core.errors import GatewayError, gateway_error_handler

app = FastAPI(title="AI Gateway (Project-SP1)")

app.add_exception_handler(GatewayError, gateway_error_handler)
app.include_router(client_router)

@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}