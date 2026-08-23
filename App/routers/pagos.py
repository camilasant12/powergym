from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from App.database import get_db
from App.schemas.pagos import PagoCreate, PagoResponse
from App.services.pagos import register_payment


router = APIRouter(
    prefix="/pagos",
    tags=["Pagos"],
)