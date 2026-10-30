# app/routers/dashboard.py
from pathlib import Path

from datetime import date, timedelta
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.models import Aclaracion
from app.services import fechas
from app.services.agente import resolver_duda
from app.services.anulaciones import anular_pago
from app.services.clientes import listar_clientes_con_estado
from app.services.formato import pesos
from app.services.reportes import datos_reporte_dia

router = APIRouter(
    prefix="/dashboard",
    tags=["Dashboard"],
)

TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "templates"
templates = Jinja2Templates(directory=TEMPLATES_DIR)
templates.env.filters["pesos"] = pesos


def _volver_a_hoy(fecha: str, mensaje: str) -> RedirectResponse:
    return RedirectResponse(url=f"/dashboard/hoy?fecha={fecha}&msg={quote(mensaje)}", status_code=303)


@router.get("", include_in_schema=False)
def inicio_dashboard():
    return RedirectResponse(url="/dashboard/hoy", status_code=303)


@router.get("/clientes")
def vista_clientes(request: Request, db: Session = Depends(get_db)):
    clientes = listar_clientes_con_estado(db=db)
    return templates.TemplateResponse(
        request=request,
        name="clientes.html",
        context={"clientes": clientes},
    )


@router.get("/hoy")
def vista_hoy(request: Request, fecha: str | None = None, msg: str | None = None,
              db: Session = Depends(get_db)):
    try:
        dia = date.fromisoformat(fecha) if fecha else fechas.hoy()
    except ValueError:
        dia = fechas.hoy()
    return templates.TemplateResponse(
        request=request,
        name="hoy.html",
        context={
            "d": datos_reporte_dia(db, dia),
            "dia": dia,
            "anterior": dia - timedelta(days=1),
            "siguiente": dia + timedelta(days=1),
            "es_hoy": dia == fechas.hoy(),
            "msg": msg,
        },
    )


@router.post("/hoy/anular/{pago_id}", include_in_schema=False)
def anular_desde_hoy(pago_id: int, fecha: str = Form(...), motivo: str = Form(""),
                     db: Session = Depends(get_db)):
    try:
        r = anular_pago(db, pago_id, anulado_por="Dashboard", motivo=motivo.strip() or "Anulado desde el dashboard")
    except ValueError as e:
        db.rollback()
        return _volver_a_hoy(fecha, f"No se pudo anular P{pago_id}: {e}")
    texto = f"↩️ Anulé P{pago_id} ({r['cliente'] or 'sin cliente'})."
    if r["membresias_posteriores"]:
        texto += " Ojo: tiene una membresía posterior, sus fechas no se recalcularon; revísalas."
    return _volver_a_hoy(fecha, texto)


@router.post("/hoy/duda/{duda_id}", include_in_schema=False)
def responder_duda_desde_hoy(duda_id: int, fecha: str = Form(...), respuesta: str = Form(""),
                             db: Session = Depends(get_db)):
    duda = db.get(Aclaracion, duda_id)
    if duda is None:
        return _volver_a_hoy(fecha, f"No encuentro la duda D{duda_id}.")
    # se responde en nombre de quien reportó el mensaje original; desde aquí no hay sí/no:
    # quien responde en la pantalla ya está confirmando
    r = resolver_duda(db, duda_id, respuesta.strip(), telefono=duda.telefono,
                      reportado_por=duda.reportado_por, forzar_directo=True)
    texto = r.get("mensaje_bot") or f"✅ D{duda_id} resuelta."
    if r.get("status") == "accion_ejecutada" and "mensaje_bot" not in r:
        texto = f"✅ D{duda_id} resuelta y registrada."
    return _volver_a_hoy(fecha, texto)
