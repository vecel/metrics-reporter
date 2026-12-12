from fastapi import FastAPI
from prometheus_fastapi_instrumentator import Instrumentator

from app.routers.alerts import router as alerts_router
from app.routers.historical import router as historical_router
from app.routers.scrapes import router as scrapes_router

app = FastAPI(title="System Monitor Gateway")
app.include_router(scrapes_router)
app.include_router(alerts_router)
app.include_router(historical_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}