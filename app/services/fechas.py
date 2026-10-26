# app/services/fechas.py
"""
Fechas y horas siempre en hora de Colombia, sin importar dónde corra el
servidor. date.today() y datetime.now() usan el reloj del servidor: en un
servidor en UTC, desde las 7 p.m. "hoy" ya sería mañana. Todo lo que dependa
del día (vencimientos, renovaciones, cierre de caja) debe usar estas funciones.
"""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

ZONA_HORARIA = ZoneInfo("America/Bogota")


def ahora() -> datetime:
    return datetime.now(ZONA_HORARIA)


def hoy() -> date:
    return ahora().date()


def limites_del_dia(fecha: date) -> tuple[datetime, datetime]:
    """Inicio del día y del día siguiente, en hora de Colombia, para filtrar
    con  inicio <= timestamp < fin."""
    inicio = datetime.combine(fecha, time.min, tzinfo=ZONA_HORARIA)
    return inicio, inicio + timedelta(days=1)
