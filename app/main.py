from fastapi import FastAPI
from pydantic import BaseModel
from app.routers import clientes, membresias, pagos

app = FastAPI()

class Payment(BaseModel):
    customer_name: str
    amount: int
    payment_method: str


@app.get("/")
async def root() -> dict[str, str]:
    return {"message": "Power Gym API running"}

@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}

@app.post("/payments")
async def create_payment(payment: Payment) -> Payment:
    return payment

app.include_router(clientes.router)

app.include_router(membresias.router)
app.include_router(pagos.router)