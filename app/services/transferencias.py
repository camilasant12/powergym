"""
Notificaciones de Bancolombia («Bancolombia: POWER GYM, recibiste un pago de NOMBRE por $5,000.00 en tu cuenta *3560 …
el 04/12/2026 a las 18:49» o «Recibiste una transferencia por $20,000.00 de NOMBRE en tu cuenta **3560, el 06/12/26 …») que llegan por correo: se leen con reglas (sin modelo, sin gasto de tokens) y se convierten
en el aviso que el bot escribe en el grupo. NUNCA registra nada: solo avisa y pregunta a qué corresponde.

Qué se avisa y qué se omite:
  - SOLO «recibiste un pago de …» / «Recibiste una transferencia por … de …» en la cuenta del gimnasio (CUENTA_GIMNASIO = sus 4 últimos dígitos; va como
    secreto en Fly, no en el código). Sin esa variable se acepta cualquier cuenta.
  - Se omiten las alertas de otra cuenta («desde tu cuenta *…») y las de salida («transferiste $…»).
  - Se omiten las notificaciones de hace más de TRANSFERENCIA_MAX_HORAS (12 por defecto): un correo viejo reenviado a
    mano no debe aparecer en el grupo como si fuera nuevo.
  - Nunca se copia la llave ni el número de cuenta al aviso.
"""
import os
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.services import fechas
from app.services.formato import pesos

# Bancolombia manda al menos dos formatos de «recibiste»; los dos traen nombre, monto, cuenta, fecha y hora.
#   1) «…recibiste un pago de NOMBRE por $5,000.00 en tu cuenta *3560 … el 04/12/2026 a las 18:49»  (QR / llave)
#   2) «Recibiste una transferencia por $20,000.00 de NOMBRE en tu cuenta **3560, el 06/12/26 a las 16:01»
#   3) «recibiste una transferencia de NOMBRE por $X en tu cuenta *3560 conectada a la llave»
_FECHA = (r".{0,120}?\bel\s+(?P<dia>\d{1,2})/(?P<mes>\d{1,2})/(?P<anio>\d{2}|\d{4})"
          r"\s+a\s+las\s+(?P<hora>\d{1,2}):(?P<minuto>\d{2})")
_MONTO = r"\$\s*(?P<monto>\d[\d.,]*)"
_CUENTA = r"en\s+tu\s+cuenta\s+\*+(?P<cuenta>\d{3,6})"
_PATRONES = (
    re.compile(rf"recibiste\s+un\s+pago\s+de\s+(?P<nombre>.+?)\s+por\s+{_MONTO}\s+{_CUENTA}{_FECHA}", re.IGNORECASE | re.DOTALL),
    re.compile(rf"recibiste\s+una\s+transferencia\s+por\s+{_MONTO}\s+de\s+(?P<nombre>.+?)\s+{_CUENTA}{_FECHA}", re.IGNORECASE | re.DOTALL),
    re.compile(rf"recibiste\s+una\s+transferencia\s+de\s+(?P<nombre>.+?)\s+por\s+{_MONTO}\s+{_CUENTA}{_FECHA}", re.IGNORECASE | re.DOTALL),)
_SALIDA = re.compile(r"\btransferiste\s+\$|\bdesde\s+tu\s+cuenta\b", re.IGNORECASE)


@dataclass(frozen=True)
class Transferencia:
    nombre: str            # como lo escribe el banco, sin tildes y en mayúsculas
    monto: int             # pesos
    cuenta: str            # últimos dígitos de la cuenta que recibió
    momento: datetime      # hora de Colombia


def _monto(texto: str) -> int:
    """«5,000.00» -> 5000; «1,250,000.50» -> 1250000; «5.000» -> 5000 (miles con punto)."""
    t = texto.strip().rstrip(".,")
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", t):          # 5.000 / 1.250.000: puntos de miles
        return int(t.replace(".", ""))
    entero = t.split(".")[0] if re.search(r"\.\d{1,2}$", t) else t   # quita los centavos
    return int(re.sub(r"[.,]", "", entero))


def cuenta_del_gimnasio() -> str | None:
    c = os.getenv("CUENTA_GIMNASIO", "").strip().lstrip("*")
    return c or None


def maximo_de_horas() -> int:
    try:
        return int(os.getenv("TRANSFERENCIA_MAX_HORAS", "12"))
    except ValueError:
        return 12


def leer_notificacion(texto: str) -> tuple[Transferencia | None, str | None]:
    """
    (transferencia, None) si es un «recibiste un pago» de la cuenta del gimnasio; si no, (None, motivo) con por qué
    se omite: «no es una notificación de pago recibido», «otra cuenta»…
    """
    texto = " ".join((texto or "").split())
    m = next((m for m in (p.search(texto) for p in _PATRONES) if m), None)
    if not m:
        return None, ("salida o de otra cuenta" if _SALIDA.search(texto) else "no es un pago recibido")
    cuenta = m.group("cuenta")
    propia = cuenta_del_gimnasio()
    if propia and cuenta != propia:
        return None, "otra cuenta"
    try:
        anio = int(m.group("anio"))
        momento = datetime(anio + 2000 if anio < 100 else anio, int(m.group("mes")), int(m.group("dia")),
                           int(m.group("hora")), int(m.group("minuto")), tzinfo=fechas.ZONA_HORARIA)
        monto = _monto(m.group("monto"))
    except ValueError:
        return None, "no pude leer la fecha o el monto"
    if monto <= 0:
        return None, "monto en cero"
    return Transferencia(nombre=m.group("nombre").strip(), monto=monto, cuenta=cuenta, momento=momento), None


def nombre_legible(nombre: str) -> str:
    """«SEBASTIAN CUMBE TORRES» -> «Sebastian Cumbe Torres» (el banco manda todo en mayúsculas y sin tildes)."""
    return " ".join(p.capitalize() for p in nombre.split())


def aviso_de_transferencia(t: Transferencia) -> str:
    return (f"💸 Llegó una transferencia de {nombre_legible(t.nombre)} por {pesos(t.monto)} "
            f"({t.momento.strftime('%d/%m')} a las {t.momento.strftime('%H:%M')}). ¿A qué corresponde?")


def aviso_si_corresponde(texto: str, ahora: datetime | None = None) -> tuple[str | None, str | None]:
    """(aviso, None) para escribir en el grupo, o (None, motivo) si no hay nada que avisar."""
    t, motivo = leer_notificacion(texto)
    if t is None:
        return None, motivo
    ahora = ahora or fechas.ahora()
    if ahora - t.momento > timedelta(hours=maximo_de_horas()):
        return None, "notificación vieja"
    if t.momento - ahora > timedelta(hours=1):
        return None, "fecha en el futuro"
    return aviso_de_transferencia(t), None


# --- Avisos recientes: la respuesta «cliente nuevo, mensualidad» sin nombre toma el de la transferencia ---
# Se guardan en memoria (el bot corre en una sola máquina); si se reinicia, se pierden y todo sigue como antes.
_RECIENTES: list[dict] = []
_AVISO_CITADO = re.compile(r"Llegó una transferencia de (?P<nombre>.+?) por \$(?P<monto>[\d.]+)")


def ventana_minutos() -> int:
    try:
        return int(os.getenv("TRANSFERENCIA_VENTANA_MIN", "10"))
    except ValueError:
        return 10


def _sin_tildes(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", (texto or "").casefold()) if unicodedata.category(c) != "Mn")


def _podar(ahora: datetime) -> None:
    limite = timedelta(minutes=ventana_minutos())
    _RECIENTES[:] = [r for r in _RECIENTES if ahora - r["avisada"] <= limite]


def recordar(t: Transferencia, ahora: datetime | None = None) -> None:
    """Guarda una transferencia recién avisada en el grupo (las últimas 5, durante la ventana)."""
    ahora = ahora or fechas.ahora()
    _podar(ahora)
    _RECIENTES.append({"nombre": nombre_legible(t.nombre), "monto": t.monto, "avisada": ahora})
    del _RECIENTES[:-5]


def contexto_de_transferencias(ahora: datetime | None = None, cita: str | None = None) -> str | None:
    """
    Nota para el modelo (va en SU mensaje, no en el prompt) cuando el mensaje puede ser la respuesta a un aviso de
    transferencia: o cita el aviso en WhatsApp, o llega dentro de la ventana (10 min) tras avisar. None si no aplica.
    """
    ahora = ahora or fechas.ahora()
    items: list[tuple[str, int, str]] = []
    m = _AVISO_CITADO.search(cita or "")
    if m:
        items.append((m.group("nombre"), int(m.group("monto").replace(".", "")), ""))
    else:
        _podar(ahora)
        for r in _RECIENTES:
            minutos = max(0, int((ahora - r["avisada"]).total_seconds() // 60))
            items.append((r["nombre"], r["monto"], f" (avisada hace {minutos} min)"))
    if not items:
        return None
    if len(items) == 1:
        nombre, monto, cuando = items[0]
        base = f"Transferencia que el bot avisó en el grupo{cuando}: {nombre} por {pesos(monto)}."
        resto = ""
    else:
        base = "Transferencias que el bot avisó en el grupo:\n" + "\n".join(
            f"{i}) {n} por {pesos(mt)}{c}" for i, (n, mt, c) in enumerate(items, 1))
        resto = " Si hay varias y no queda claro cuál es, pregunta cuál."
    return (base + " Si el mensaje responde a ese aviso y NO nombra a quien pagó (por ejemplo «cliente nuevo, "
            "mensualidad»), quien pagó es esa persona: usa su nombre completo tal cual. Si el mensaje trae un nombre, "
            "usa el del mensaje. Si no tiene relación con la transferencia, ignora esta nota." + resto)


def consumir_las_nombradas(texto: str, ahora: datetime | None = None) -> None:
    """Olvida las transferencias cuyo nombre aparece en `texto` (la propuesta del bot): ya fueron atendidas."""
    ahora = ahora or fechas.ahora()
    _podar(ahora)
    normal = _sin_tildes(texto)
    quedan = []
    for r in _RECIENTES:
        palabras = [w for w in _sin_tildes(r["nombre"]).split() if len(w) > 2]
        hallados = sum(1 for w in palabras if re.search(rf"\b{re.escape(w)}\b", normal))
        if palabras and hallados >= min(2, len(palabras)):
            continue
        quedan.append(r)
    _RECIENTES[:] = quedan
