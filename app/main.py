from fastapi import FastAPI

app = FastAPI(title="AI Gateway (Project-SP1)")


@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}