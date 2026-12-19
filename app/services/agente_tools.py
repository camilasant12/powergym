import re
# app/services/agente_tools.py
from datetime import date
from decimal import Decimal
from app.services.formato import pesos
from sqlalchemy.orm import Session
# Todo acceso a datos del gimnasio pasa por gym: según GYM_BACKEND usa la base local o Supabase
from app.services.gym import (
    buscar_cliente, crear_cliente, get_membresia_estado, obtener_membresias_por_vencer,
    get_customer_balance, listar_clientes_con_deudas, registrar_deuda, get_cierre_diario,
    registrar_pago, registrar_pago_parcial, get_pagos_cliente,
    precios_catalogo, nombre_cliente, nombre_membresia, nombre_producto,
    pagar_deuda, deudas_pendientes, total_deuda,
)
from app.models.models import MetodoPago, TipoPago
from app.services.clientes import es_referencia_generica, limpiar_nombre_cliente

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
        "name": "get_pagos_del_dia",
        "description": "Lista TODOS los pagos de un día (quién pagó, concepto, monto y método). Úsala para '¿quién pagó hoy/ayer/el 11?'. Para el total de caja usa get_cierre_diario.",
        "input_schema": {
            "type": "object",
            "properties": {
                "fecha": {"type": "string", "description": "Fecha YYYY-MM-DD. Si se omite, es hoy."}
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
                "telefono": {"type": "string", "description": "Solo si el mensaje trae un número de teléfono del cliente (ej. '3115917894'). Se guarda al crear el cliente nuevo."},
                "fecha_inicio": {"type": "string", "description": "YYYY-MM-DD. SOLO si el mensaje dice desde cuándo empieza la membresía (ej. 'inicio 14 de octubre'): pago tardío de una membresía que arrancó antes. La fecha del pago sigue siendo hoy. Sin esta frase, no lo mandes."},
                "monto_total": {"type": "number", "description": "SOLO si el mensaje dice el total. Si no, no lo mandes: el sistema lo calcula."},
                "metodo_pago": {"type": "string", "enum": ["EFECTIVO", "NEQUI", "QR", "TRANSFERENCIA"]},
                "lineas": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "tipo": {"type": "string", "enum": ["MEMBERSHIP_PAYMENT", "PRODUCT_SALE"]},
                            "monto": {"type": "number", "description": "SOLO si el mensaje dice una cifra para esta línea. Si no la dice, no la mandes ni la calcules: el sistema usa el precio del catálogo."},
                            "cantidad": {"type": "integer", "description": "Unidades de este concepto (3 rutinas → 3; 2 mensualidades de UNA persona → 2, el sistema crea una membresía por cada una). Si no se dice, es 1. El sistema calcula cantidad × precio."},
                            "tipo_membresia_id": {"type": "integer"},
                            "producto_servicio_id": {"type": "integer"},
                        },
                        "required": ["tipo"],
                    },
                },
            },
            "required": ["metodo_pago", "lineas"],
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
                "telefono": {"type": "string", "description": "Solo si el mensaje trae un número de teléfono del cliente (ej. '3115917894'). Se guarda al crear el cliente nuevo."},
                "fecha_inicio": {"type": "string", "description": "YYYY-MM-DD. SOLO si el mensaje dice desde cuándo empieza la membresía (ej. 'inicio 14 de octubre'): pago tardío de una membresía que arrancó antes. La fecha del pago sigue siendo hoy. Sin esta frase, no lo mandes."},
                "monto_pagado": {"type": "number"},
                "monto_esperado": {"type": "number", "description": "No lo mandes salvo que el mensaje lo diga: el sistema usa el precio del catálogo del concepto."},
                "metodo_pago": {"type": "string", "enum": ["EFECTIVO", "NEQUI", "QR", "TRANSFERENCIA"]},
                "tipo_membresia_id": {"type": "integer"},
                "producto_servicio_id": {"type": "integer"},

            },
            "required": ["monto_pagado", "metodo_pago"],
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
                "telefono": {"type": "string", "description": "Solo si el mensaje trae un número de teléfono del cliente (ej. '3115917894'). Se guarda al crear el cliente nuevo."},
                "monto": {"type": "number"},
                "concepto": {"type": "string"},
            },
            "required": ["monto"],
        },
    },


    {
        "name": "pagar_deuda",
        "description": ("Registra el pago de una deuda que la persona YA tenía (ej. 'Galindo pagó 6.900' y buscar_cliente "
                        "muestra que debe 6.900). También sirve para completar el saldo de una membresía que quedó abonada. El sistema salda primero lo más viejo. Solo si el mensaje no "
                        "dice otro concepto (mensualidad, rutina, agua...) y la persona tiene deuda."),
        "input_schema": {
            "type": "object",
            "properties": {
                "cliente_id": {"type": "integer"},
                "monto": {"type": "number", "description": "Lo que pagó. Si dicen que pagó 'la deuda' sin monto, todo lo que debe."},
                "metodo_pago": {"type": "string", "enum": ["EFECTIVO", "NEQUI", "QR", "TRANSFERENCIA"]},
            },
            "required": ["cliente_id", "monto", "metodo_pago"],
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
                "es_consulta": {"type": "boolean", "description": "true si el mensaje es una PREGUNTA o consulta de solo lectura (alguien espera la respuesta ahora, ej. 'lista de pagos'); false o se omite si es un pago, deuda u otra operación a registrar."},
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
                  "listar_clientes_con_deudas", "obtener_membresias_por_vencer", "get_cierre_diario", "get_pagos_del_dia"}

TOOLS_ESCRITURA = {"registrar_pago", "registrar_pago_parcial", "registrar_deuda", "pagar_deuda"}
# lecturas cuya respuesta redacta el programa (consultas.py)
TOOLS_CONSULTA = {"get_membresia_estado", "get_customer_balance", "get_pagos_cliente",
                  "listar_clientes_con_deudas", "obtener_membresias_por_vencer", "get_cierre_diario", "get_pagos_del_dia"}
# TOOLS_CIERRE, junto a TOOLS_LECTURA y TOOLS_ESCRITURA
TOOLS_CIERRE = {"responder_consulta", "pedir_aclaracion", "ignorar"}


def _fecha_inicio(argumentos: dict) -> date | None:
    valor = argumentos.get("fecha_inicio")
    if not valor:
        return None
    try:
        return date.fromisoformat(str(valor)[:10])
    except ValueError:
        raise ValueError(f"fecha_inicio inválida: {valor!r} (usa YYYY-MM-DD)")


def ejecutar_tool(db: Session, nombre_tool: str, argumentos: dict, mensaje_original: str) -> dict:
    """Despacha la ejecución de una tool según su nombre. Inyecta mensaje_original
    donde corresponde, en vez de confiar en que el LLM lo copie."""

    if nombre_tool == "buscar_cliente":
        if es_referencia_generica(argumentos["nombre"]):
            # "ella", "ese chico": no se busca (coincidiría con cualquier cosa); que el modelo pregunte quién es
            return {"clientes": [], "aviso": (
                f"«{argumentos['nombre']}» no es el nombre de un cliente, es una referencia. No registres nada "
                "con eso: usa pedir_aclaracion para preguntar de quién se trata.")}
        resultado = buscar_cliente(db, nombre_buscado=argumentos["nombre"])
        clientes = []
        for c in resultado:
            item = {"id": c.id, "nombre": c.nombre}
            debe = total_deuda(db, c.id)
            if debe > 0:
                item["debe"] = str(debe)      # deudas sueltas y saldo de membresía abonada: "X pagó N" sin concepto es un pago de esto
            clientes.append(item)
        return {"clientes": clientes}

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

    elif nombre_tool == "get_pagos_del_dia":
        from app.services.reportes import texto_pagos_dia
        fecha = argumentos.get("fecha")
        return {"texto": texto_pagos_dia(db, date.fromisoformat(fecha) if fecha else None)}

    elif nombre_tool == "crear_cliente":
        cliente = crear_cliente(db, nombre=argumentos["nombre"], telefono=argumentos.get("telefono"),
                                reportado_por=argumentos.get("reportado_por"), mensaje_original=mensaje_original)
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
            telefono=argumentos.get("telefono"),
            fecha_inicio=_fecha_inicio(argumentos),
            monto_total=Decimal(str(argumentos["monto_total"])),
            metodo_pago=MetodoPago(argumentos["metodo_pago"]),
            lineas=lineas,
            reportado_por=argumentos["reportado_por"],
            mensaje_original=mensaje_original,  # inyectado aquí, no por el LLM
        )
        return {"pago_id": pago.id, "estado": pago.estado.value}

    elif nombre_tool == "registrar_pago_parcial":
        args = {"cliente_id": None, **argumentos}       # cliente nuevo: llega solo cliente_nombre
        args["fecha_inicio"] = _fecha_inicio(args)
        args["monto_pagado"] = Decimal(str(args["monto_pagado"]))
        args["monto_esperado"] = Decimal(str(args["monto_esperado"]))
        if args.get("metodo_pago") is not None:
            args["metodo_pago"] = MetodoPago(args["metodo_pago"])
        resultado = registrar_pago_parcial(db, mensaje_original=mensaje_original, **args)
        return {"pago_id": resultado["pago"].id, "deuda_id": resultado["deuda"].id}

    elif nombre_tool == "registrar_deuda":
        args = {"cliente_id": None, **argumentos}
        args.pop("fecha_inicio", None)
        args["monto"] = Decimal(str(args["monto"]))
        deuda = registrar_deuda(db, mensaje_original=mensaje_original, **args)
        return {"deuda_id": deuda.id}

    elif nombre_tool == "pagar_deuda":
        pago = pagar_deuda(
            db, cliente_id=argumentos["cliente_id"], monto=Decimal(str(argumentos["monto"])),
            metodo_pago=argumentos.get("metodo_pago") or "EFECTIVO",
            reportado_por=argumentos.get("reportado_por"), mensaje_original=mensaje_original,
        )
        return {"pago_id": pago.id, "saldo_restante": str(pago.saldo_restante)}

    raise ValueError(f"Tool desconocida: {nombre_tool}")
 
def _numero(valor: Decimal):
    """Para guardarlo en JSON: entero si no tiene decimales."""
    return int(valor) if valor == valor.to_integral_value() else float(valor)


def completar_montos(db: Session, nombre_tool: str, argumentos: dict) -> dict:
    """
    Lo que se puede calcular se calcula aquí, no en el modelo (menos tokens y cero errores de cuentas):
      - línea sin monto: cantidad (1 si no se dijo) × precio del catálogo;
      - pago sin monto_total: la suma de las líneas (si ninguna línea trajo monto explícito, siempre la suma);
      - abono sin monto_esperado: el precio del concepto.
    Una cifra que sí dijo el mensaje no se toca: la valida validar_montos_contra_catalogo.
    Devuelve una copia; no modifica lo que mandó el modelo.
    """
    args = dict(argumentos)
    if args.get("cliente_nombre"):
        args["cliente_nombre"] = limpiar_nombre_cliente(args["cliente_nombre"])
    precios_membresia, precios_producto = precios_catalogo(db)

    def precio_de(tipo, tipo_membresia_id, producto_id):
        if tipo == "MEMBERSHIP_PAYMENT":
            return precios_membresia.get(tipo_membresia_id)
        if tipo == "PRODUCT_SALE":
            return precios_producto.get(producto_id)
        return None

    if nombre_tool == "registrar_pago" and args.get("lineas"):
        todas_calculadas = True
        lineas = []
        for linea in args["lineas"]:
            linea = dict(linea)
            cantidad = linea.pop("cantidad", None)
            precio = precio_de(linea.get("tipo"), linea.get("tipo_membresia_id"), linea.get("producto_servicio_id"))
            if linea.get("tipo") == "MEMBERSHIP_PAYMENT" and precio is not None and (cantidad or 1) > 1:
                # "pagó dos mensualidades": una membresía por unidad (cada una a su precio), no una sola de 100.000.
                # Si el mensaje dijo el monto, solo se reparte cuando es exactamente cantidad × precio.
                if linea.get("monto") is None or Decimal(str(linea["monto"])) == Decimal(str(cantidad)) * precio:
                    todas_calculadas = todas_calculadas and linea.get("monto") is None
                    lineas.extend({**linea, "monto": _numero(precio)} for _ in range(int(cantidad)))
                    continue
            if linea.get("monto") is None:
                if precio is not None:
                    linea["monto"] = _numero(Decimal(str(cantidad or 1)) * precio)
            else:
                todas_calculadas = False
            lineas.append(linea)
        args["lineas"] = lineas
        if all(l.get("monto") is not None for l in lineas) and (todas_calculadas or args.get("monto_total") is None):
            args["monto_total"] = _numero(sum(Decimal(str(l["monto"])) for l in lineas))

    elif nombre_tool == "registrar_pago_parcial" and args.get("monto_esperado") is None:
        if args.get("tipo_membresia_id"):
            precio = precios_membresia.get(args["tipo_membresia_id"])
        else:
            precio = precios_producto.get(args.get("producto_servicio_id"))
        if precio is not None:
            args["monto_esperado"] = _numero(precio)

    return args


def resolver_cliente_exacto(db: Session, entrada: dict) -> dict:
    """
    Si el modelo mandó solo el nombre y ese nombre es EXACTAMENTE el de un único cliente (sin contar mayúsculas ni
    tildes), el programa lo convierte en cliente_id: nunca se crea un duplicado ni queda a la suerte del modelo.
    Si hay varios con ese nombre, o ninguno, no toca nada (eso lo resuelven las preguntas de nombre).
    """
    nombre = entrada.get("cliente_nombre")
    if entrada.get("cliente_id") or not nombre:
        return entrada
    from app.services.clientes import normalizar_nombre
    exactos = [c for c in buscar_cliente(db, nombre_buscado=nombre)
               if normalizar_nombre(c.nombre) == normalizar_nombre(nombre)]
    if len(exactos) != 1:
        return entrada
    resuelta = {k: v for k, v in entrada.items() if k != "cliente_nombre"}
    resuelta["cliente_id"] = exactos[0].id
    return resuelta


def limpiar_cliente_id(entrada: dict) -> dict:
    """
    `cliente_id` solo puede ser un número entero (o vacío). Si el modelo manda otra cosa («UNKNOWN», «», «null»…),
    el valor se descarta y la operación queda como «cliente no identificado»: así nunca llega a la base (que lo
    rechazaría con un error de Supabase) ni a la frase «¿Confirmas?». Un número escrito como texto («12») se acepta.
    """
    if "cliente_id" not in entrada:
        return entrada
    v = entrada["cliente_id"]
    if v is None or (isinstance(v, int) and not isinstance(v, bool)):
        return entrada
    if isinstance(v, float) and v.is_integer():
        return {**entrada, "cliente_id": int(v)}
    if isinstance(v, str) and v.strip().isdigit():
        return {**entrada, "cliente_id": int(v.strip())}
    return {**entrada, "cliente_id": None}


def validar_cliente_presente(nombre_tool: str, argumentos: dict) -> str | None:
    """Si la operación necesita un cliente y no trae ni id ni nombre, la pregunta de quién es; si no, None."""
    if argumentos.get("cliente_id") or (argumentos.get("cliente_nombre") or "").strip():
        return None
    necesita = nombre_tool in ("registrar_pago_parcial", "registrar_deuda", "pagar_deuda") or (
        nombre_tool == "registrar_pago"
        and any(l.get("tipo") == "MEMBERSHIP_PAYMENT" for l in argumentos.get("lineas") or []))
    return "¿De quién es este pago? No logré identificar al cliente." if necesita else None


def validar_cliente_referencia(argumentos: dict) -> str | None:
    """Si la operación trae como cliente_nombre un pronombre ("ella"), el motivo; si no, None."""
    nombre = argumentos.get("cliente_nombre")
    if nombre and not argumentos.get("cliente_id") and es_referencia_generica(nombre):
        return f"¿Quién es «{nombre}»? Necesito el nombre del cliente para registrarlo."
    return None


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

    precios_membresia, precios_producto = precios_catalogo(db)

    if nombre_tool == "registrar_pago":
        for linea in argumentos.get("lineas", []):
            monto = a_decimal(linea.get("monto"))
            if monto is None:
                return "falta el monto de una línea y no se pudo tomar del catálogo"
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


_MONTO_EN_TEXTO = re.compile(
    r"\$\s*(\d{1,3}(?:[.,]\d{3})+|\d+)"                      # $35.000, $35000
    r"|(\d+(?:[.,]\d+)?)\s*(?:mil|k)\b"                       # 35 mil, 35k, 35,5 mil
    r"|\b(\d{1,3}(?:[.,]\d{3})+)\b"                           # 35.000
    r"|\b(\d{4,})\b"                                          # 35000
    r"|\b(\d{1,3})\s+de\s+(?:mensualidad|quincena|semana)\b",  # "35 de mensualidad" = 35 mil
    re.IGNORECASE)


# Un celular colombiano (10 dígitos que empiezan por 3, con o sin +57, espacios, puntos o guiones) o un número largo
# detrás de «teléfono/cel/whatsapp…». El equipo manda el teléfono del cliente nuevo junto al pago: no es un monto.
_TELEFONO = re.compile(
    r"(?<![\d.,])(?:\+?57[\s-]?)?3\d{2}[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)"
    r"|\b(?:tel[eé]fono|tel|celular|cel|whatsapp|wpp|contacto)\b\D{0,20}?\d[\d\s+().-]{5,}\d",
    re.IGNORECASE)


def sin_telefonos(texto: str) -> str:
    """El texto sin los números de teléfono, para que no se lean como montos ni como líneas de pago."""
    return _TELEFONO.sub(" ", texto or "")


def montos_en_texto(texto: str) -> list[int]:
    """Los montos en pesos que el mensaje dice explícitamente (35 mil, $35.000, 35000, «35 de mensualidad»). Sin fechas
    ni teléfonos."""
    montos = []
    for m in _MONTO_EN_TEXTO.finditer(sin_telefonos(texto)):
        con_signo, mil, con_puntos, entero, corto = m.groups()
        if mil:
            valor = float(mil.replace(",", ".")) * 1000
        elif corto:
            valor = int(corto) * 1000
        else:
            valor = float(re.sub(r"[.,]", "", con_signo or con_puntos or entero))
        if valor >= 500:
            montos.append(int(valor))
    return montos


def restaurar_monto(nombre_tool: str, argumentos: dict, texto: str) -> dict:
    """
    El modelo a veces pierde la cifra al reprocesar una respuesta ("35 mil" se vuelve el precio completo de la membresía).
    Si el mensaje dice UN solo monto y el pago es de UNA membresía sin monto, ese monto es el del pago: lo pone el programa.
    """
    if nombre_tool != "registrar_pago":
        return argumentos
    lineas = argumentos.get("lineas") or []
    if len(lineas) != 1 or lineas[0].get("tipo") != "MEMBERSHIP_PAYMENT" or lineas[0].get("monto") is not None:
        return argumentos
    montos = set(montos_en_texto(_sin_pregunta(texto)))
    if len(montos) != 1:
        return argumentos
    nuevo = dict(argumentos)
    nuevo["lineas"] = [{**lineas[0], "monto": montos.pop()}]
    nuevo.pop("monto_total", None)
    return nuevo


def _sin_pregunta(texto: str) -> str:
    return "\n".join(l for l in (texto or "").splitlines() if not l.startswith("Pregunta que se hizo"))


def _persona_de(entrada: dict):
    return entrada.get("cliente_id") or (entrada.get("cliente_nombre") or "").strip().lower() or None


def repartir_pagos_de_varias_personas(db: Session, pagos: list[dict], texto: str) -> dict:
    """
    "Ana y Luis pagaron mensualidad" / "Ana y Luis pagaron 100 mil": cada persona paga SU precio del catálogo y el
    programa (no el modelo) lo reparte y lo comprueba. Se aplica cuando el mensaje trae pagos de 2 o más personas
    distintas y el modelo no puso montos por línea.
      - sin monto en el mensaje: cada una paga el precio de su concepto;
      - un solo monto: tiene que ser exactamente la suma de esos precios; si no ("70 mil" para dos mensualidades),
        no se registra nada y se pregunta cómo se reparte;
      - varios montos en el mensaje (distintos, o uno por persona aunque se repitan): no se toca (cada persona dijo el suyo).
    Devuelve {"aplica": bool, "pregunta": str | None}.
    """
    from app.services.formato import pesos
    no = {"aplica": False, "pregunta": None}
    if len(pagos) < 2 or len({_persona_de(p) for p in pagos}) < 2:
        return no
    total = Decimal("0")
    for p in pagos:
        lineas = p.get("lineas") or []
        if not lineas or any(l.get("monto") is not None for l in lineas):
            return no
        calculado = completar_montos(db, "registrar_pago", p)
        if calculado.get("monto_total") is None:
            return no
        total += Decimal(str(calculado["monto_total"]))
    montos_dichos = montos_en_texto(_sin_pregunta(texto))
    dichos = set(montos_dichos)
    # varios montos distintos, o al menos uno por persona aunque sean iguales («Ana rutina 5000» / «Luis rutina 5000»):
    # cada persona dijo el suyo, no hay nada que repartir
    if len(dichos) > 1 or len(montos_dichos) >= len(pagos):
        return no
    if not dichos or Decimal(next(iter(dichos))) == total:
        return {"aplica": True, "pregunta": None}
    dicho = next(iter(dichos))
    return {"aplica": True, "pregunta": (
        f"Dijiste {pesos(dicho)} para {len(pagos)} personas, pero lo que pagarían según el catálogo suma {pesos(total)}. "
        f"¿Cómo se reparte? Dime cuánto pagó cada una y por qué concepto.")}


def como_abono(db: Session, nombre_tool: str, entrada: dict) -> tuple[str, dict] | None:
    """
    "X pagó 35 mil de mensualidad" (precio 50.000): un pago de UNA membresía por menos de su precio es un abono.
    Lo decide el programa, no el modelo: devuelve ("registrar_pago_parcial", argumentos) para proponerlo con sí/no
    ("abono de $35.000, queda debiendo $15.000"), o None si no aplica.
    """
    if nombre_tool != "registrar_pago":
        return None
    lineas = entrada.get("lineas") or []
    if len(lineas) != 1 or lineas[0].get("tipo") != "MEMBERSHIP_PAYMENT" or lineas[0].get("monto") is None:
        return None
    precios_membresia, _ = precios_catalogo(db)
    precio = precios_membresia.get(lineas[0].get("tipo_membresia_id"))
    monto = Decimal(str(lineas[0]["monto"]))
    if precio is None or not (0 < monto < precio):
        return None
    args = {k: entrada[k] for k in ("cliente_id", "cliente_nombre", "telefono", "fecha_inicio", "metodo_pago") if k in entrada}
    args.update(monto_pagado=_numero(monto), monto_esperado=_numero(precio),
                tipo_membresia_id=lineas[0]["tipo_membresia_id"])
    return "registrar_pago_parcial", args


def pregunta_monto_no_cuadra(db: Session, nombre_tool: str, argumentos: dict, motivo: str) -> str:
    """
    La pregunta del grupo cuando un monto no cuadra. Si es un pago de membresía por MENOS que su precio, lo más
    probable es un abono: se pregunta eso directamente, con lo que quedaría debiendo, en vez de un "¿qué pagó?" genérico.
    """
    from app.services.formato import pesos
    if nombre_tool == "registrar_pago":
        lineas = argumentos.get("lineas", [])
        if len(lineas) == 1 and lineas[0].get("tipo") == "MEMBERSHIP_PAYMENT":
            precios_membresia, _ = precios_catalogo(db)
            precio = precios_membresia.get(lineas[0].get("tipo_membresia_id"))
            monto = Decimal(str(lineas[0].get("monto") or 0))
            if precio is not None and 0 < monto < precio:
                plan = (nombre_membresia(db, lineas[0]["tipo_membresia_id"]) or "la membresía").lower()
                return (f"¿Los {pesos(monto)} son un abono a la {plan} ({pesos(precio)}), quedando debiendo "
                        f"{pesos(precio - monto)}? Responde «abono» para registrarlo así, o dime qué pagó exactamente.")
    return f"El monto no cuadra con el catálogo ({motivo}). ¿Qué pagó exactamente?"


def validar_pago_deuda(db: Session, nombre_tool: str, argumentos: dict) -> str | None:
    """Un pago de deuda necesita deuda y no puede ser más de lo que se debe. Devuelve la pregunta, o None si está bien."""
    if nombre_tool != "pagar_deuda":
        return None
    cliente_id = argumentos.get("cliente_id")
    nombre = nombre_cliente(db, cliente_id) if cliente_id else None
    nombre = nombre or "Esa persona"
    debe = total_deuda(db, cliente_id)
    monto = Decimal(str(argumentos.get("monto") or 0))
    if debe <= 0:
        return f"{nombre} no tiene deudas registradas. ¿Qué pagó exactamente (mensualidad, rutina, otro)?"
    if monto > debe:
        return (f"{nombre} debe {pesos(debe)} y el pago es de {pesos(monto)}, más de lo que debe. "
                "¿Qué pagó exactamente?")
    return None


def _de(db: Session | None, cliente_id) -> str:
    """' de Nombre' si hay cliente; vacío si no."""
    if not cliente_id:
        return ""
    nombre = nombre_cliente(db, cliente_id) if db is not None else None
    return f" de {nombre}" if nombre else f" de cliente #{cliente_id}"

def _nombre_concepto(db: Session | None, linea: dict) -> str | None:
    if db is None:
        return None
    if linea["tipo"] == "MEMBERSHIP_PAYMENT" and linea.get("tipo_membresia_id"):
        return nombre_membresia(db, linea["tipo_membresia_id"])
    if linea["tipo"] == "PRODUCT_SALE" and linea.get("producto_servicio_id"):
        return nombre_producto(db, linea["producto_servicio_id"])
    return None

def _desde(argumentos: dict) -> str:
    f = argumentos.get("fecha_inicio")
    if not f:
        return ""
    try:
        d = date.fromisoformat(str(f)[:10])
        return f", con inicio de la membresía el {d.strftime('%d/%m')}"
    except ValueError:
        return ""


def describir_accion(tool: str, argumentos: dict, db: Session | None = None) -> str:
    """Una operación en una frase, sin la pregunta de confirmación."""
    nuevo = argumentos.get("cliente_nombre")
    quien = (f" de {nuevo} (cliente nuevo, se crea)" if nuevo and not argumentos.get("cliente_id")
             else _de(db, argumentos.get("cliente_id")))
    
    if tool == "registrar_pago":
        lineas_texto = []
        for linea in argumentos.get("lineas", []):
            nombre = _nombre_concepto(db, linea) or ("membresía" if linea["tipo"] == "MEMBERSHIP_PAYMENT" else "producto")
            lineas_texto.append(f"{nombre}: {pesos(linea['monto'])}")
        
        return (f"registrar un pago de {pesos(argumentos['monto_total'])}{quien} "
                f"por {argumentos['metodo_pago']} ({', '.join(lineas_texto)}){_desde(argumentos)}")
    elif tool == "registrar_deuda":
        texto = f"registrar una deuda de {pesos(argumentos['monto'])}{quien}"
        ya_debe = total_deuda(db, argumentos.get("cliente_id")) if db is not None else Decimal("0")
        if ya_debe > 0:
            nueva = ya_debe + Decimal(str(argumentos["monto"]))
            texto += (f". ⚠️ Esa persona ya debe {pesos(ya_debe)}: esta deuda se SUMA y quedaría debiendo "
                      f"{pesos(nueva)}. Si es la misma deuda que ya está registrada, responde no")
        return texto
    elif tool == "pagar_deuda":
        monto = Decimal(str(argumentos["monto"]))
        texto = f"registrar un pago de {pesos(monto)}{quien} a su deuda por {argumentos.get('metodo_pago') or 'EFECTIVO'}"
        debe = total_deuda(db, argumentos.get("cliente_id")) if db is not None else Decimal("0")
        if debe > 0:
            resto = debe - monto
            texto += (" (con eso queda saldada)" if resto <= 0
                      else f" (debe {pesos(debe)}, le quedaría debiendo {pesos(resto)})")
        return texto
    elif tool == "registrar_pago_parcial":
        faltante = argumentos["monto_esperado"] - argumentos["monto_pagado"]
        return (f"registrar un abono de {pesos(argumentos['monto_pagado'])}{quien} por {argumentos['metodo_pago']} "
                f"(de {pesos(argumentos['monto_esperado'])} esperados, quedaría debiendo {pesos(faltante)}){_desde(argumentos)}")
    elif tool == "crear_cliente":
        return f"crear un cliente nuevo: {argumentos['nombre']}"
    return "ejecutar una operación"


def formatear_confirmacion(tool: str, argumentos: dict, db: Session | None = None) -> str:
    return f"Voy a {describir_accion(tool, argumentos, db)}. ¿Confirmas? (sí/no)"


def formatear_confirmacion_lote(db: Session, acciones: list[dict], dudas: list[dict],
                                ids_dudas: list[int] | None = None) -> str:
    """
    `ids_dudas`: las dudas ya quedaron guardadas con su número (D12) y se preguntan en OTRO mensaje (ver
    manejar_resultado_agente); este texto es solo las operaciones y su sí/no.
    """
    n = len(acciones)
    lineas = [f"{i}) {describir_accion(a['tool'], a['argumentos'], db)}" for i, a in enumerate(acciones, 1)]
    texto = f"Entendí {n} {'operación' if n == 1 else 'operaciones'}:\n" + "\n".join(lineas)
    if dudas and ids_dudas:
        pass   # las dudas ya quedaron guardadas y se preguntan en un mensaje aparte, para no confundir el sí/no
    elif dudas:
        from app.services.aclaraciones import preguntar_dudas
        texto += ("\n\nTambién tengo dudas (las pregunto después de confirmar):\n" if preguntar_dudas()
                  else "\n\nQuedan como dudas para el reporte de la noche:\n")
        texto += "\n".join(f"- {d['pregunta']}" for d in dudas)
    return texto + f"\n\n¿Confirmas {'esta' if n == 1 else 'las ' + str(n)}? (sí/no)"
