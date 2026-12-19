"""
Notificaciones de Bancolombia («Bancolombia: POWER GYM, recibiste un pago de NOMBRE por $5,000.00 en tu cuenta *3560 …
el 04/12/2026 a las 18:49» o «Recibiste una transferencia por $20,000.00 de NOMBRE en tu cuenta **3560, el 06/12/26 …») que llegan por correo: se leen con reglas (sin modelo, sin gasto de tokens) y se convierten
en el aviso que el bot escribe en el grupo. NUNCA registra nada: solo avisa (no pregunta nada). Registrar el pago es cosa del mensaje de quien atiende el gimnasio.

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
            f"({t.momento.strftime('%d/%m')} a las {t.momento.strftime('%H:%M')}).")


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


def candidatas(ahora: datetime | None = None, cita: str | None = None) -> list[dict]:
    """
    Transferencias a las que puede responder un mensaje: la que cita (sin límite de tiempo) o las avisadas dentro de
    la ventana. Cada una: {"nombre", "monto", "cuando"} (cuando = « (avisada hace N min)» o «»).
    """
    ahora = ahora or fechas.ahora()
    m = _AVISO_CITADO.search(cita or "")
    if m:
        return [{"nombre": m.group("nombre"), "monto": int(m.group("monto").replace(".", "")), "cuando": ""}]
    _podar(ahora)
    return [{"nombre": r["nombre"], "monto": r["monto"],
             "cuando": f" (avisada hace {max(0, int((ahora - r['avisada']).total_seconds() // 60))} min)"}
            for r in _RECIENTES]


def contexto_de_transferencias(ahora: datetime | None = None, cita: str | None = None) -> str | None:
    """
    Nota para el modelo (va en SU mensaje, no en el prompt) cuando el mensaje puede ser la respuesta a un aviso de
    transferencia: o cita el aviso en WhatsApp, o llega dentro de la ventana (10 min) tras avisar. None si no aplica.
    """
    items = candidatas(ahora, cita)
    if not items:
        return None
    if len(items) == 1:
        base = f"Transferencia que el bot avisó en el grupo{items[0]['cuando']}: {items[0]['nombre']} por {pesos(items[0]['monto'])}."
        resto = ""
    else:
        base = "Transferencias que el bot avisó en el grupo:\n" + "\n".join(
            f"{i}) {c['nombre']} por {pesos(c['monto'])}{c['cuando']}" for i, c in enumerate(items, 1))
        resto = " Si hay varias y no queda claro cuál es, pregunta cuál."
    return (base + " Si el mensaje responde a ese aviso y NO nombra a quien pagó (por ejemplo «cliente nuevo, "
            "mensualidad»), quien pagó es esa persona: usa su nombre completo tal cual. Si el mensaje trae un nombre, "
            "usa el del mensaje. Si no tiene relación con la transferencia, ignora esta nota." + resto)


# --- si la operación es de quien transfirió, el método es TRANSFERENCIA (no el efectivo por defecto) ---
_DICE_EFECTIVO = re.compile(r"\b(efectivo|cash|billete\w*|plata en mano)\b")


def _mismo_token(a: str, b: str) -> bool:
    return a == b or (min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a)))


def mismo_nombre(a: str, b: str) -> bool:
    """¿Son la misma persona? Basta que coincidan 2 palabras (o la única que tengan), sin tildes ni mayúsculas."""
    ta = [w for w in _sin_tildes(a).split() if len(w) > 2]
    tb = [w for w in _sin_tildes(b).split() if len(w) > 2]
    if not ta or not tb:
        return False
    coinciden = sum(1 for w in ta if any(_mismo_token(w, x) for x in tb))
    return coinciden >= min(2, len(ta), len(tb))


def _total_de(argumentos: dict) -> int | None:
    if argumentos.get("monto_total") is not None:
        return int(argumentos["monto_total"])
    lineas = argumentos.get("lineas") or []
    return int(sum(l.get("monto") or 0 for l in lineas)) if lineas else None


def aplicar_transferencia(contenido: dict, tipo: str, texto: str, cands: list[dict], nombre_de) -> dict | None:
    """
    Recorre las operaciones que el modelo propuso (`contenido` según `tipo`: una acción o un lote). Si una es de la
    persona de una transferencia avisada y el mensaje no dice «efectivo», su método pasa a TRANSFERENCIA (se cambia
    ahí mismo, antes de guardar la propuesta). `nombre_de(argumentos)` da el nombre del cliente de esa operación.
    Devuelve {"monto_transferencia", "total"} de la primera coincidencia, o None.
    """
    acciones = [contenido] if tipo == "accion_pendiente_confirmacion" else (contenido.get("acciones") or [])
    dijo_efectivo = bool(_DICE_EFECTIVO.search(_sin_tildes(texto)))
    for i, accion in enumerate(acciones):
        args = accion.get("argumentos") or {}
        if not args.get("metodo_pago"):
            continue
        nombre = nombre_de(args)
        c = next((c for c in cands if nombre and mismo_nombre(nombre, c["nombre"])), None)
        if c is None:
            continue
        if args["metodo_pago"] == "EFECTIVO" and not dijo_efectivo:
            args["metodo_pago"] = "TRANSFERENCIA"
        return {"monto_transferencia": c["monto"], "total": _total_de(args), "indice": i}
    return None


def nota_de_transferencia(coincidencia: dict, quito_productos: bool) -> str | None:
    """
    Cláusula que se pega a la frase de siempre («Voy a registrar un pago de … por TRANSFERENCIA (…) y los $4.500 de
    productos no se registran. ¿Confirmas? (sí/no)») cuando lo transferido no es lo que se registra.
    """
    t, total = coincidencia["monto_transferencia"], coincidencia["total"]
    if total is None or t == total:
        return None
    if t > total:
        resto = pesos(t - total)
        return (f"y los {resto} de productos no se registran" if quito_productos
                else f"y los {resto} restantes de la transferencia no se registran")
    return f"(ojo: la transferencia fue de {pesos(t)}, menos que este pago)"


def pegar_nota(mensaje: str, nota: str, indice: int, es_lote: bool) -> str:
    """Mete la cláusula en la frase de la operación (una sola, o la línea «N) …» de un lote), sin agregar mensajes."""
    if es_lote:
        lineas = mensaje.split("\n")
        for k, l in enumerate(lineas):
            if l.startswith(f"{indice + 1}) "):
                lineas[k] = f"{l} {nota}"
                return "\n".join(lineas)
        return f"{mensaje}\n{nota}"
    cabeza, sep, cola = mensaje.rpartition(". ¿Confirmas?")
    return f"{cabeza} {nota}{sep}{cola}" if sep else f"{mensaje} {nota}"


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
