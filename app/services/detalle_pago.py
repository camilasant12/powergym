# app/services/detalle_pago.py
"""
Comando "pago P85" (o "ver pago P85"): muestra el detalle de un pago o venta por su número.
Es una consulta fija, sin modelo: responde al momento y no gasta una llamada a Claude.
"""
import re
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.models import EstadoPago, Evento, Pago
from app.services import fechas
from app.services.formato import pesos

_PAGO = re.compile(r"^\s*(?:ver\s+|mostrar\s+)?pago\s+p?\s*(\d+)\s*$", re.IGNORECASE)


def detectar_consulta_pago(texto: str) -> int | None:
    """Número del pago si el mensaje es exactamente 'pago P85' / 'ver pago 85'; si no, None."""
    m = _PAGO.match(texto)
    return int(m.group(1)) if m else None


def _detalle_local(db: Session, numero: int) -> dict | None:
    from app.services.reportes import _concepto_de
    pago = db.get(Pago, numero)
    if pago is None:
        return None
    cliente = pago.cliente.nombre if getattr(pago, "cliente", None) else None
    if cliente is None and pago.cliente_id:
        from app.models.models import Cliente
        c = db.get(Cliente, pago.cliente_id)
        cliente = c.nombre if c else None
    d = {
        "number": pago.id, "cliente": cliente or "Sin cliente", "concepto": _concepto_de(pago),
        "monto": pago.monto_total, "metodo": pago.metodo_pago.value.capitalize(),
        "fecha": pago.timestamp.astimezone(fechas.ZONA_HORARIA).strftime("%Y-%m-%d %H:%M"),
        "reportado_por": pago.reportado_por, "anulado": pago.estado == EstadoPago.ANULADO,
    }
    if d["anulado"]:
        ev = (db.query(Evento).filter(Evento.tipo == "PAGO_ANULADO", Evento.ref_pago_id == pago.id)
              .order_by(Evento.timestamp.desc()).first())
        d["anulado_por"] = ev.reportado_por if ev else None
        d["motivo"] = ev.mensaje_original if ev else None
    return d


def obtener_detalle(db: Session, numero: int) -> dict | None:
    from app.services import gym
    if gym.usar_supabase():
        return gym.detalle_pago(db, numero)
    return _detalle_local(db, numero)


def describir_pago(db: Session, numero: int) -> str:
    d = obtener_detalle(db, numero)
    if d is None:
        return f"No encuentro el pago P{numero}."
    fecha = d["fecha"]  # "2026-10-29 09:41" -> "29/10 09:41"
    try:
        dia, hora = fecha.split(" ")
        y, mes, dd = dia.split("-")
        fecha = f"{dd}/{mes} {hora}"
    except ValueError:
        pass
    concepto = str(d["concepto"]).capitalize() if str(d["concepto"]).isupper() else d["concepto"]
    texto = (f"P{d['number']} · {d['cliente']} · {concepto} {pesos(d['monto'])} · "
             f"{str(d['metodo']).capitalize()} · {fecha} · reportado por {d['reportado_por'] or 'panel'}")
    if d.get("anulado"):
        texto += f"\n↩️ ANULADO por {d.get('anulado_por') or '?'}"
        if d.get("motivo"):
            texto += f" ({d['motivo']})"
    return texto
