from datetime import date
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.database import get_db
from app.services.reportes import generar_reporte_dia, get_cierre_diario, mensaje_de_vencimientos


router = APIRouter(
    prefix="/reportes",
    tags=["Reportes"],
)

@router.get("/cierre-diario")
def cierre_diario(fecha: date | None = None, db: Session = Depends(get_db)):
    return get_cierre_diario(db=db, fecha=fecha)




@router.get("/mensaje-del-dia")
def mensaje_del_dia(fecha: date | None = None, solo_si_hay_actividad: bool = False,
                    db: Session = Depends(get_db)):
    """
    El reporte de fin de día ya redactado; el gateway lo pide a la hora configurada y lo escribe en el grupo.
    Con solo_si_hay_actividad=true, si ese día no se registró ningún pago, anulación ni deuda,
    "respuesta" es null y no hay nada que enviar.
    """
    from app.services import fechas, gym
    dia = fecha or fechas.hoy()
    if solo_si_hay_actividad:
        d = gym.datos_dia(db, dia)
        if not (d["pagos"] or d["anulados"] or d["deudas"]):
            return {"fecha": dia.isoformat(), "respuesta": None}
    return {"fecha": dia.isoformat(), "respuesta": generar_reporte_dia(db, dia)}


@router.get("/vencimientos")
def vencimientos_del_dia(fecha: date | None = None, solo_si_hay_actividad: bool = True,
                         db: Session = Depends(get_db)):
    """
    El aviso de vencimientos ya redactado (solo las que vencen hoy); el gateway lo pide por la mañana.
    Si no vence ninguna, "respuesta" dice «Hoy no se le vence a nadie»: se envía igual.
    """
    from app.services import fechas
    dia = fecha or fechas.hoy()
    return {"fecha": dia.isoformat(), "respuesta": mensaje_de_vencimientos(db)}

