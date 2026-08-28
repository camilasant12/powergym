from fastapi import FastAPI
from pydantic import BaseModel
from app.routers import clientes, membresias, pagos, reportes, deudas, eventos

app = FastAPI()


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
