# app/services/agente_tools.py
from datetime import date
from decimal import Decimal
from sqlalchemy.orm import Session
from app.services.clientes import buscar_cliente, crear_cliente
from app.services.membresias import get_membresia_estado, obtener_membresias_por_vencer
from app.services.deudas import get_customer_balance, listar_clientes_con_deudas, registrar_deuda
from app.services.reportes import get_cierre_diario
from app.services.pagos import registrar_pago, registrar_pago_parcial, get_pagos_cliente  # ajusta si el nombre real difiere
from app.models.models import MetodoPago, ProductoServicio, TipoMembresia, TipoPago, Cliente

# La tool usa nombres descriptivos para el modelo; la BD usa TipoPago.
TIPO_LINEA_A_TIPO_PAGO = {
    "MEMBERSHIP_PAYMENT": TipoPago.GYM,
    "PRODUCT_SALE": TipoPago.PRODUCTO,
}

TOOLS = [
    # ---------- LECTURA (consultas, sin riesgo) ----------
    {
        "name": "buscar_cliente",
        "description": (
            "Busca clientes por nombre con tolerancia a errores de tipeo. "
            "Pasa el nombre COMPLETO tal como aparece en el mensaje, sin "
            "acortarlo ni corregirlo (la tolerancia a errores la pone la búsqueda). "
            "Úsala SIEMPRE antes de registrar un pago, deuda o membresía para "
            "un cliente existente. Devuelve una lista -- si hay más de un "
            "resultado, es ambiguo y debes preguntar cuál es."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "nombre": {"type": "string", "description": "Nombre o parte del nombre a buscar"}
            },
            "required": ["nombre"],
        },
    },
    {
        "name": "get_membresia_estado",
        "description": "Consulta el estado actual de membresía de un cliente (activa/vencida, fecha de vencimiento).",
        "input_schema": {
            "type": "object",
            "properties": {
                "cliente_id": {"type": "integer"}
            },
            "required": ["cliente_id"],
        },
    },
    {
        "name": "get_customer_balance",
        "description": "Consulta el saldo total que un cliente debe (deudas pendientes).",
        "input_schema": {
            "type": "object",
            "properties": {
                "cliente_id": {"type": "integer"}
            },
            "required": ["cliente_id"],
        },
    },
    {
        "name": "get_pagos_cliente",
        "description": (
            "Lista los pagos registrados de un cliente (fecha, monto, método y "
            "concepto). Úsala para preguntas tipo '¿Juan pagó?' o '¿pagó el 2 "
            "de junio?'. Si no devuelve pagos, no hay registro de pago."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "cliente_id": {"type": "integer"},
                "fecha": {"type": "string", "description": "Fecha YYYY-MM-DD para ver solo los pagos de ese día. Si se omite, todos los pagos."},
            },
            "required": ["cliente_id"],
        },
    },
    {
        "name": "listar_clientes_con_deudas",
        "description": "Lista todos los clientes con deudas pendientes y el monto de cada una. Úsala para preguntas tipo '¿quién debe?'.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "obtener_membresias_por_vencer",
        "description": "Lista membresías que vencen pronto o ya vencieron. Úsala para preguntas de vencimientos.",
        "input_schema": {
            "type": "object",
            "properties": {
                "days": {"type": "integer", "description": "Cuántos días mirar contando hoy: 3 = hoy, mañana y pasado mañana (por defecto). Las ya vencidas no salen.", "default": 3}
            },
        },
    },
    {
        "name": "get_cierre_diario",
        "description": "Consulta el cierre de caja de un día (por defecto hoy), desglosado por método de pago y categoría.",
        "input_schema": {
            "type": "object",
            "properties": {
                "fecha": {"type": "string", "description": "Fecha en formato YYYY-MM-DD. Si se omite, es hoy."}
            },
        },
    },

    # ---------- ESCRITURA (modifican datos -- requieren confirmación) ----------
    {
        "name": "registrar_pago",
        "description": (
            "Registra un pago, posiblemente compuesto (varias líneas: membresía "
            "+ producto). Cada línea debe tener un tipo (MEMBERSHIP_PAYMENT o "
            "PRODUCT_SALE), un monto, y según el tipo, el id de tipo de "
            "membresía o de producto correspondiente. La suma de las líneas "
            "DEBE coincidir con el monto total, o el sistema lo marcará "
            "automáticamente para aclaración -- eso es normal y esperado si "
            "no hay desglose explícito en el mensaje."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "cliente_id": {"type": ["integer", "null"], "description": "Puede ser null si es una venta sin cliente identificado (ej. rutina a un turista)"},
                "cliente_nombre": {"type": "string", "description": "SOLO cuando buscar_cliente no encontró a la persona (cliente_id null): su nombre completo como aparece en el mensaje. El sistema la registra como cliente nuevo junto con el pago, al confirmar. Nunca lo mandes junto con un cliente_id."},
                "monto_total": {"type": "number"},
                "metodo_pago": {"type": "string", "enum": ["EFECTIVO", "NEQUI", "QR", "TRANSFERENCIA"]},
                "lineas": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "tipo": {"type": "string", "enum": ["MEMBERSHIP_PAYMENT", "PRODUCT_SALE"]},
                            "monto": {"type": "number"},
                            "tipo_membresia_id": {"type": "integer"},
                            "producto_servicio_id": {"type": "integer"},
                        },
                        "required": ["tipo", "monto"],
                    },
                },
            },
            "required": ["monto_total", "metodo_pago", "lineas"],
        },
    },
    {
        "name": "registrar_pago_parcial",
        "description": "Registra un abono cuando el monto pagado es menor al esperado; el resto queda como deuda.",
        "input_schema": {
            "type": "object",
            "properties": {
                "cliente_id": {"type": ["integer", "null"]},
                "cliente_nombre": {"type": "string", "description": "SOLO cuando buscar_cliente no encontró a la persona (cliente_id null): su nombre completo como aparece en el mensaje. El sistema la registra como cliente nuevo junto con el pago, al confirmar. Nunca lo mandes junto con un cliente_id."},
                "monto_pagado": {"type": "number"},
                "monto_esperado": {"type": "number"},
                "metodo_pago": {"type": "string", "enum": ["EFECTIVO", "NEQUI", "QR", "TRANSFERENCIA"]},
                "tipo_membresia_id": {"type": "integer"},
                "producto_servicio_id": {"type": "integer"},

            },
            "required": ["monto_pagado", "monto_esperado", "metodo_pago"],
        },
    },
    {
        "name": "registrar_deuda",
        "description": "Registra una deuda pura, sin pago asociado (ej. 'Juan queda debiendo 20').",
        "input_schema": {
            "type": "object",
            "properties": {
                "cliente_id": {"type": ["integer", "null"]},
                "cliente_nombre": {"type": "string", "description": "SOLO cuando buscar_cliente no encontró a la persona (cliente_id null): su nombre completo como aparece en el mensaje. El sistema la registra como cliente nuevo junto con el pago, al confirmar. Nunca lo mandes junto con un cliente_id."},
                "monto": {"type": "number"},
                "concepto": {"type": "string"},
            },
            "required": ["monto"],
        },
    },


    # TOOLS de Cierre de flujo de conversación (no ejecutan nada, solo guían al LLM)
    {
        "name": "responder_consulta",
        "description": (
            "Úsala para dar la respuesta final a una CONSULTA de solo lectura, una "
            "vez que ya tengas toda la información necesaria (normalmente después "
            "de usar una o más tools de lectura). Nunca la uses para comandos ni "
            "para casos ambiguos -- para eso existe pedir_aclaracion."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "respuesta": {"type": "string", "description": "Respuesta en español, lista para mostrar al usuario."}
            },
            "required": ["respuesta"],
        },
    },
    {
        "name": "pedir_aclaracion",
        "description": (
            "Úsala cuando el mensaje es ambiguo o falta información esencial para "
            "ejecutar un comando o resolver una consulta -- incluso si ya "
            "consultaste algo y sigues sin tener lo necesario. Nunca ejecutes una "
            "tool de escritura si en vez de eso debes usar esta."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pregunta": {"type": "string", "description": "La pregunta específica, en español, tono directo de WhatsApp."},
                "texto_afectado": {"type": "string", "description": "Solo si el mensaje trae varias operaciones: el fragmento exacto del mensaje al que se refiere esta duda."},
            },
            "required": ["pregunta"],
        },
    },
    {
        "name": "ignorar",
        "description": (
            "Úsala cuando el mensaje NO pide ni reporta nada del gimnasio y el asistente "
            "debe quedarse en silencio: saludos, charla social, chistes, coordinación "
            "personal entre el equipo, reacciones sueltas ('ok', 'jaja', 'gracias', emojis) "
            "o temas ajenos al gimnasio. NUNCA la uses si el mensaje tiene algún rastro de "
            "dinero, pagos, deudas, membresías, productos o clientes en relación con eso, "
            "ni si es una pregunta sobre datos del gimnasio. Ante la duda entre esta y "
            "pedir_aclaracion, usa pedir_aclaracion."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "motivo": {"type": "string", "description": "Una frase corta (queda en el log) sobre por qué no requiere acción."},
            },
            "required": ["motivo"],
        },
    },
]


TOOLS_LECTURA = {"buscar_cliente", "get_membresia_estado", "get_customer_balance", "get_pagos_cliente",
                  "listar_clientes_con_deudas", "obtener_membresias_por_vencer", "get_cierre_diario"}

TOOLS_ESCRITURA = {"registrar_pago", "registrar_pago_parcial", "registrar_deuda"}
# TOOLS_CIERRE, junto a TOOLS_LECTURA y TOOLS_ESCRITURA
TOOLS_CIERRE = {"responder_consulta", "pedir_aclaracion", "ignorar"}


def ejecutar_tool(db: Session, nombre_tool: str, argumentos: dict, mensaje_original: str) -> dict:
    """Despacha la ejecución de una tool según su nombre. Inyecta mensaje_original
    donde corresponde, en vez de confiar en que el LLM lo copie."""

    if nombre_tool == "buscar_cliente":
        resultado = buscar_cliente(db, nombre_buscado=argumentos["nombre"])
        return {"clientes": [{"id": c.id, "nombre": c.nombre} for c in resultado]}

    elif nombre_tool == "get_membresia_estado":
        return get_membresia_estado(db, cliente_id=argumentos["cliente_id"])

    elif nombre_tool == "get_customer_balance":
        saldo = get_customer_balance(db, cliente_id=argumentos["cliente_id"])
        return {"saldo": str(saldo)}

    elif nombre_tool == "get_pagos_cliente":
        fecha = argumentos.get("fecha")
        return {"pagos": get_pagos_cliente(
            db, cliente_id=argumentos["cliente_id"],
            fecha=date.fromisoformat(fecha) if fecha else None,
        )}

    elif nombre_tool == "listar_clientes_con_deudas":
        return {"deudores": listar_clientes_con_deudas(db)}

    elif nombre_tool == "obtener_membresias_por_vencer":
        return {"membresias": obtener_membresias_por_vencer(db, days=argumentos.get("days", 3))}

    elif nombre_tool == "get_cierre_diario":
        # el modelo manda la fecha como texto "YYYY-MM-DD"; el servicio espera un date
        fecha = argumentos.get("fecha")
        return get_cierre_diario(db, fecha=date.fromisoformat(fecha) if fecha else None)

    elif nombre_tool == "crear_cliente":
        cliente = crear_cliente(db, nombre=argumentos["nombre"], telefono=argumentos.get("telefono"))
        return {"cliente_id": cliente.id, "nombre": cliente.nombre}

    elif nombre_tool == "registrar_pago":
        # convertimos al formato del servicio: TipoPago en vez de los nombres
        # de la tool, y Decimal en vez de los int/float que manda el modelo
        lineas = [
            {
                **linea,
                "tipo": TIPO_LINEA_A_TIPO_PAGO[linea["tipo"]],
                "monto": Decimal(str(linea["monto"])),
            }
            for linea in argumentos["lineas"]
        ]
        pago = registrar_pago(
            db,
            cliente_id=argumentos.get("cliente_id"),
            cliente_nombre=argumentos.get("cliente_nombre"),
            monto_total=Decimal(str(argumentos["monto_total"])),
            metodo_pago=MetodoPago(argumentos["metodo_pago"]),
            lineas=lineas,
            reportado_por=argumentos["reportado_por"],
            mensaje_original=mensaje_original,  # inyectado aquí, no por el LLM
        )
        return {"pago_id": pago.id, "estado": pago.estado.value}

    elif nombre_tool == "registrar_pago_parcial":
        resultado = registrar_pago_parcial(db, mensaje_original=mensaje_original, **argumentos)
        return {"pago_id": resultado["pago"].id, "deuda_id": resultado["deuda"].id}

    elif nombre_tool == "registrar_deuda":
        deuda = registrar_deuda(db, mensaje_original=mensaje_original, **argumentos)
        return {"deuda_id": deuda.id}

    raise ValueError(f"Tool desconocida: {nombre_tool}")
 
def validar_montos_contra_catalogo(db: Session, nombre_tool: str, argumentos: dict) -> str | None:
    """
    Regla de negocio: un monto que no cuadra con el catálogo es ambiguo. El
    prompt ya lo dice, pero el modelo a veces registra igual (ej. 45.000 como
    mensualidad), así que lo verificamos en código antes de pedir confirmación.
    Devuelve el motivo si los montos no cuadran, o None si están bien.
    """
    def a_decimal(valor):
        # el modelo manda los montos como int o float (ej. 28000.0)
        return Decimal(str(valor)) if valor is not None else None

    precios_membresia = {t.id: t.precio_referencia for t in db.query(TipoMembresia).all()}
    precios_producto = {p.id: p.precio_referencia for p in db.query(ProductoServicio).all()}

    if nombre_tool == "registrar_pago":
        for linea in argumentos.get("lineas", []):
            monto = a_decimal(linea.get("monto"))
            if linea.get("tipo") == "MEMBERSHIP_PAYMENT":
                precio = precios_membresia.get(linea.get("tipo_membresia_id"))
                # un pago completo de membresía es exactamente su precio; si es
                # menos, es un abono y va por registrar_pago_parcial
                if precio is None or monto != precio:
                    return f"{monto} no coincide con el precio de ninguna membresía"
            elif linea.get("tipo") == "PRODUCT_SALE":
                precio = precios_producto.get(linea.get("producto_servicio_id"))
                # varias unidades del mismo producto: múltiplo del precio
                if precio is None or monto is None or monto <= 0 or monto % precio != 0:
                    return f"{monto} no coincide con el precio del producto"

    elif nombre_tool == "registrar_pago_parcial":
        if argumentos.get("tipo_membresia_id"):
            precio = precios_membresia.get(argumentos["tipo_membresia_id"])
        else:
            precio = precios_producto.get(argumentos.get("producto_servicio_id"))
        if precio is None or a_decimal(argumentos.get("monto_esperado")) != precio:
            return f"el monto esperado {argumentos.get('monto_esperado')} no es el precio del concepto"

    return None


def _de(db: Session | None, cliente_id) -> str:
    """' de Nombre' si hay cliente; vacío si no."""
    if not cliente_id:
        return ""
    cliente = db.get(Cliente, cliente_id) if db is not None else None
    return f" de {cliente.nombre}" if cliente else f" de cliente #{cliente_id}"

def _nombre_concepto(db: Session | None, linea: dict) -> str | None:
    if db is None:
        return None
    if linea["tipo"] == "MEMBERSHIP_PAYMENT" and linea.get("tipo_membresia_id"):
        t = db.get(TipoMembresia, linea["tipo_membresia_id"])
        return t.nombre.value.lower() if t else None
    if linea["tipo"] == "PRODUCT_SALE" and linea.get("producto_servicio_id"):
        p = db.get(ProductoServicio, linea["producto_servicio_id"])
        return p.nombre if p else None
    return None

def describir_accion(tool: str, argumentos: dict, db: Session | None = None) -> str:
    """Una operación en una frase, sin la pregunta de confirmación."""
    nuevo = argumentos.get("cliente_nombre")
    quien = (f" de {nuevo} (cliente nuevo, se crea)" if nuevo and not argumentos.get("cliente_id")
             else _de(db, argumentos.get("cliente_id")))
    
    if tool == "registrar_pago":
        lineas_texto = []
        for linea in argumentos.get("lineas", []):
            nombre = _nombre_concepto(db, linea) or ("membresía" if linea["tipo"] == "MEMBERSHIP_PAYMENT" else "producto")
            lineas_texto.append(f"{nombre}: ${linea['monto']}")
        
        return (f"registrar un pago de ${argumentos['monto_total']}{quien} "
                f"por {argumentos['metodo_pago']} ({', '.join(lineas_texto)})")
    elif tool == "registrar_deuda":
        return f"registrar una deuda de ${argumentos['monto']}{quien}"
    elif tool == "registrar_pago_parcial":
        faltante = argumentos["monto_esperado"] - argumentos["monto_pagado"]
        return (f"registrar un abono de ${argumentos['monto_pagado']}{quien} por {argumentos['metodo_pago']} "
                f"(de ${argumentos['monto_esperado']} esperados, quedaría debiendo ${faltante})")
    elif tool == "crear_cliente":
        return f"crear un cliente nuevo: {argumentos['nombre']}"
    return "ejecutar una operación"


def formatear_confirmacion(tool: str, argumentos: dict, db: Session | None = None) -> str:
    return f"Voy a {describir_accion(tool, argumentos, db)}. ¿Confirmas? (sí/no)"


def formatear_confirmacion_lote(db: Session, acciones: list[dict], dudas: list[dict]) -> str:
    n = len(acciones)
    lineas = [f"{i}) {describir_accion(a['tool'], a['argumentos'], db)}" for i, a in enumerate(acciones, 1)]
    texto = f"Entendí {n} {'operación' if n == 1 else 'operaciones'}:\n" + "\n".join(lineas)
    if dudas:
        texto += "\n\nQuedan por aclarar (te pregunto después de confirmar):\n"
        texto += "\n".join(f"- {d['pregunta']}" for d in dudas)
    return texto + f"\n\n¿Confirmas {'esta' if n == 1 else 'las ' + str(n)}? (sí/no)"