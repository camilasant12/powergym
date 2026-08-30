# app/routers/dashboard.py
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from app.database import get_db
from app.services.clientes import listar_clientes_con_estado

router = APIRouter(
    prefix="/dashboard",
    tags=["Dashboard"],
)

TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "templates"
templates = Jinja2Templates(directory=TEMPLATES_DIR)


@router.get("", include_in_schema=False)
def inicio_dashboard():
    return RedirectResponse(url="/dashboard/clientes", status_code=303)


@router.get("/clientes")
def vista_clientes(request: Request, db: Session = Depends(get_db)):
    clientes = listar_clientes_con_estado(db=db)
    return templates.TemplateResponse(
        request=request,
        name="clientes.html",
        context={"clientes": clientes},
    )
