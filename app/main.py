from pathlib import Path

from fastapi import FastAPI
from pydantic import BaseModel
from fastapi.staticfiles import StaticFiles
from app.routers import clientes, dashboard, membresias, pagos, reportes, deudas, eventos, transferencias, webhook

APP_DIR = Path(__file__).resolve().parent

app = FastAPI()
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")

@app.get("/")
async def root() -> dict[str, str]:
    return {"message": "Power Gym API running"}

@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}

app.include_router(clientes.router)
app.include_router(membresias.router)
app.include_router(pagos.router)
app.include_router(reportes.router)
app.include_router(deudas.router)
app.include_router(eventos.router)
app.include_router(dashboard.router)
app.include_router(transferencias.router)
app.include_router(webhook.router)
