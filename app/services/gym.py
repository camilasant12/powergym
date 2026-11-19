# app/services/gym.py
"""
Todo lo que el bot hace sobre los datos del gimnasio (clientes, membresías, pagos, deudas,
catálogo) pasa por aquí. Según GYM_BACKEND decide dónde está la información:

  GYM_BACKEND=local     (por defecto) la base propia del bot, con SQLAlchemy.
  GYM_BACKEND=supabase  el Supabase del panel: llama a las funciones bot_* (migración 0055).

Las dos versiones devuelven lo mismo con la misma forma, así que el agente, las confirmaciones
y los comandos no saben cuál están usando. Volver a la base local es cambiar la variable.
"""
import os
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

from app.models.models import EstadoPago, MetodoPago, TipoPago
from app.services import supabase_rest as sb
from app.services.clientes import ids_parecidos as _ids_parecidos


def usar_supabase() -> bool:
    return os.getenv("GYM_BACKEND", "local").strip().lower() == "supabase"


# --- caché corto: el catálogo y la lista de clientes casi no cambian entre mensajes ---------
_cache: dict[str, tuple[float, object]] = {}


def _cacheado(clave: str, segundos: int, obtener):
    import time
    ahora = time.monotonic()
    hit = _cache.get(clave)
    if hit and ahora - hit[0] < segundos:
        return hit[1]
    valor = obtener()
    _cache[clave] = (ahora, valor)
    return valor


def limpiar_cache() -> None:
    _cache.clear()


def _a_fecha(valor) -> date | None:
    return date.fromisoformat(valor[:10]) if isinstance(valor, str) else valor


def _clientes_sb() -> list[dict]:
    return _cacheado("clientes", 10, lambda: sb.rpc("bot_clients"))


def _catalogo_sb() -> dict:
    return _cacheado("catalogo", 60, lambda: sb.rpc("bot_catalog"))


# --- clientes -----------------------------------------------------------------------------
def buscar_cliente(db, nombre_buscado: str, umbral: int = 80) -> list:
    if not usar_supabase():
        from app.services.clientes import buscar_cliente as _local
        return _local(db, nombre_buscado, umbral)

    clientes = _clientes_sb()
    nombres = {c["number"]: c["name"] for c in clientes}
    ids = _ids_parecidos(nombres, nombre_buscado, umbral)
    if not ids:  # el apodo con que el staff llama al cliente ("la de las 6am", "Juancho")
        alias = {c["number"]: c["alias"] for c in clientes if c.get("alias")}
        ids = _ids_parecidos(alias, nombre_buscado, umbral)
    return [SimpleNamespace(id=c["number"], nombre=c["name"], telefono=c.get("phone"))
            for c in clientes if c["number"] in ids]


def crear_cliente(db, nombre: str, telefono: str | None = None, forzar_creacion: bool = False,
                  commit: bool = True, reportado_por: str | None = None, mensaje_original: str | None = None):
    if not usar_supabase():
        from app.services.clientes import crear_cliente as _local
        return _local(db, nombre, telefono, forzar_creacion, commit)

    if not forzar_creacion:
        parecidos = buscar_cliente(db, nombre, umbral=90)
        if parecidos:
            raise ValueError(
                f"Ya existe(n) cliente(s) con nombre similar: {[c.nombre for c in parecidos]}. "
                f"Si de verdad es un cliente nuevo, usa forzar_creacion=True.")
    from app.services.clientes import limpiar_telefono
    # quién lo reportó y el mensaje quedan en el evento "cliente creado" (trazabilidad en el panel)
    r = sb.rpc("bot_create_client", p_name=nombre, p_phone=limpiar_telefono(telefono),
               p_reported_by=reportado_por, p_original_message=mensaje_original)
    limpiar_cache()
    return SimpleNamespace(id=r["number"], nombre=r["name"], telefono=telefono)


def asegurar_cliente(db, cliente_id: int | None, cliente_nombre: str | None,
                     telefono: str | None = None, reportado_por: str | None = None,
                     mensaje_original: str | None = None) -> int | None:
    """El id manda. Sin id pero con nombre: busca y, si no existe, crea."""
    if not usar_supabase():
        from app.services.clientes import asegurar_cliente as _local
        return _local(db, cliente_id, cliente_nombre, telefono)

    if cliente_id is not None or not cliente_nombre:
        return cliente_id
    from app.services.clientes import es_referencia_generica, limpiar_nombre_cliente, normalizar_nombre
    if es_referencia_generica(cliente_nombre):
        raise ValueError(f"«{cliente_nombre}» no es el nombre de un cliente")
    cliente_nombre = limpiar_nombre_cliente(cliente_nombre)
    # ver clientes.asegurar_cliente: solo se reutiliza un cliente con exactamente ese nombre
    exactos = [c for c in buscar_cliente(db, cliente_nombre)
               if normalizar_nombre(c.nombre) == normalizar_nombre(cliente_nombre)]
    if len(exactos) == 1:
        return exactos[0].id
    if len(exactos) > 1:
        raise ValueError(f"Hay varios clientes llamados '{cliente_nombre}'. Indica el id.")
    return crear_cliente(db, cliente_nombre, telefono=telefono, forzar_creacion=True,
                         reportado_por=reportado_por, mensaje_original=mensaje_original).id


def nombre_cliente(db, cliente_id: int) -> str | None:
    if not usar_supabase():
        from app.models.models import Cliente
        c = db.get(Cliente, cliente_id)
        return c.nombre if c else None
    return next((c["name"] for c in _clientes_sb() if c["number"] == cliente_id), None)


def nombres_de_clientes(db, ids) -> list[str]:
    return [n for n in (nombre_cliente(db, i) for i in ids) if n]


# --- catálogo -----------------------------------------------------------------------------
_DIAS_POR_UNIDAD = {"day": 1, "week": 7, "month": 30, "year": 365}


def catalogo(db) -> dict:
    """{'membresias': [{id, nombre, dias, precio}], 'productos': [{id, nombre, tipo, precio}]}"""
    if not usar_supabase():
        from app.models.models import ProductoServicio, TipoMembresia
        productos = db.query(ProductoServicio).filter_by(activo=True).order_by(ProductoServicio.id).all()
        tipos = db.query(TipoMembresia).filter_by(activo=True).order_by(TipoMembresia.id).all()
        return {
            "membresias": [{"id": t.id, "nombre": t.nombre.value, "dias": t.dias,
                            "precio": t.precio_referencia} for t in tipos],
            "productos": [{"id": p.id, "nombre": p.nombre, "tipo": p.tipo.value,
                           "precio": p.precio_referencia} for p in productos],
        }
    c = _catalogo_sb()
    return {
        "membresias": [{"id": p["number"], "nombre": p["name"],
                        "dias": p["duration_count"] * _DIAS_POR_UNIDAD[p["duration_unit"]],
                        "precio": p["price"]} for p in c["plans"] if p["price"] is not None],
        "productos": [{"id": p["number"], "nombre": p["name"], "tipo": "SERVICIO" if p["kind"] == "service" else "PRODUCTO",
                       "precio": p["price"]} for p in c["products"]],
    }


def precios_catalogo(db) -> tuple[dict, dict]:
    """(precio por id de membresía, precio por id de producto), incluidos los inactivos en local."""
    if not usar_supabase():
        from app.models.models import ProductoServicio, TipoMembresia
        return ({t.id: t.precio_referencia for t in db.query(TipoMembresia).all()},
                {p.id: p.precio_referencia for p in db.query(ProductoServicio).all()})
    c = catalogo(db)
    return ({m["id"]: m["precio"] for m in c["membresias"]}, {p["id"]: p["precio"] for p in c["productos"]})


def nombre_membresia(db, tipo_membresia_id: int) -> str | None:
    if not usar_supabase():
        from app.models.models import TipoMembresia
        t = db.get(TipoMembresia, tipo_membresia_id)
        return t.nombre.value.lower() if t else None
    return next((m["nombre"].lower() for m in catalogo(db)["membresias"] if m["id"] == tipo_membresia_id), None)


def nombre_producto(db, producto_id: int) -> str | None:
    if not usar_supabase():
        from app.models.models import ProductoServicio
        p = db.get(ProductoServicio, producto_id)
        return p.nombre if p else None
    return next((p["nombre"] for p in catalogo(db)["productos"] if p["id"] == producto_id), None)


# --- consultas ----------------------------------------------------------------------------
def get_membresia_estado(db, cliente_id: int) -> dict:
    if not usar_supabase():
        from app.services.membresias import get_membresia_estado as _local
        return _local(db, cliente_id)
    r = sb.rpc("bot_membership_state", p_client_number=cliente_id)
    r["fecha_inicio"] = _a_fecha(r.get("fecha_inicio"))
    r["fecha_fin"] = _a_fecha(r.get("fecha_fin"))
    if "dias_restantes" in r:
        r["dias_restantes"] = int(r["dias_restantes"])
    return r


def obtener_membresias_por_vencer(db, days: int = 3, as_of: date | None = None) -> list[dict]:
    if not usar_supabase():
        from app.services.membresias import obtener_membresias_por_vencer as _local
        return _local(db, days=days, as_of=as_of)
    if days < 1:
        raise ValueError("days debe ser al menos 1 (1 = solo hoy)")
    filas = sb.rpc("bot_expiring", p_days=days, p_as_of=as_of)
    for f in filas:
        f["fecha_fin"] = _a_fecha(f["fecha_fin"])
        f["dias_restantes"] = int(f["dias_restantes"])
    return filas


def get_customer_balance(db, cliente_id: int) -> Decimal:
    if not usar_supabase():
        from app.services.deudas import get_customer_balance as _local
        return _local(db, cliente_id)
    return Decimal(str(sb.rpc("bot_client_balance", p_client_number=cliente_id)))


def listar_clientes_con_deudas(db) -> list[dict]:
    if not usar_supabase():
        from app.services.deudas import listar_clientes_con_deudas as _local
        return _local(db)
    return sb.rpc("bot_debtors")


def get_pagos_cliente(db, cliente_id: int, fecha: date | None = None) -> list[dict]:
    if not usar_supabase():
        from app.services.pagos import get_pagos_cliente as _local
        return _local(db, cliente_id, fecha)
    return sb.rpc("bot_client_payments", p_client_number=cliente_id, p_date=fecha)


def pagos_pendientes_aclaracion(db) -> list:
    """
    Pagos locales cuyo monto no cuadró con sus líneas. Con Supabase no existe ese estado (un pago por
    menos de lo esperado queda como abono con saldo), así que no hay nada que revisar: la tabla local
    `pagos` ni siquiera existe ahí y consultarla daba error 500 al escribir «dudas».
    """
    if not usar_supabase():
        from app.services.pagos import get_pagos_pendientes_aclaracion
        return get_pagos_pendientes_aclaracion(db=db)
    return []


def deudas_pendientes(db, cliente_id: int | None) -> list[dict]:
    """Deudas sueltas pendientes de un cliente, de la más vieja a la más nueva: [{concepto, monto, saldo}]."""
    if not cliente_id or not usar_supabase():
        return []
    return [{"concepto": d["concepto"], "monto": Decimal(str(d["monto"])), "saldo": Decimal(str(d["saldo"]))}
            for d in sb.rpc("bot_client_debts", p_client_number=cliente_id)]


def total_deuda(db, cliente_id: int | None) -> Decimal:
    return sum((d["saldo"] for d in deudas_pendientes(db, cliente_id)), Decimal("0"))


def get_cierre_diario(db, fecha: date | None = None) -> dict:
    if not usar_supabase():
        from app.services.reportes import get_cierre_diario as _local
        return _local(db, fecha)
    r = sb.rpc("bot_daily_close", p_date=fecha)
    r["fecha"] = _a_fecha(r["fecha"])
    r["cantidad_pagos"] = int(r["cantidad_pagos"])
    return r


# --- registrar ----------------------------------------------------------------------------
def _metodo(metodo) -> str:
    return metodo.value if isinstance(metodo, MetodoPago) else str(metodo)


def registrar_pago(db, cliente_id, monto_total, metodo_pago, lineas, reportado_por, mensaje_original,
                   comprobante_url=None, cliente_nombre=None, commit=True, telefono=None, fecha_inicio=None):
    if not usar_supabase():
        from app.services.pagos import registrar_pago as _local
        return _local(db, cliente_id=cliente_id, monto_total=monto_total, metodo_pago=metodo_pago,
                      lineas=lineas, reportado_por=reportado_por, mensaje_original=mensaje_original,
                      comprobante_url=comprobante_url, cliente_nombre=cliente_nombre, commit=commit,
                      telefono=telefono, fecha_inicio=fecha_inicio)

    cliente = asegurar_cliente(db, cliente_id, cliente_nombre, telefono, reportado_por, mensaje_original)
    suma = sum(l["monto"] for l in lineas)
    if suma != monto_total:
        # en la base local esto quedaba "pendiente de aclaración"; aquí no se registra nada a medias
        raise ValueError(f"Las líneas suman ${suma} pero el pago es de ${monto_total}")
    return _pagar(cliente, metodo_pago, lineas, reportado_por, mensaje_original, fecha_inicio=fecha_inicio)


def _pagar(cliente, metodo_pago, lineas, reportado_por, mensaje_original, esperado: Decimal | None = None,
           fecha_inicio=None):
    r = sb.rpc("bot_register_payment", p_client_number=cliente, p_client_name=None,
               p_method=_metodo(metodo_pago), p_lines=_lineas_rpc(lineas, esperado, fecha_inicio),
               p_reported_by=reportado_por, p_original_message=mensaje_original)
    return SimpleNamespace(id=r["entries"][0]["number"], estado=EstadoPago.CONFIRMADO,
                           numeros=[e["number"] for e in r["entries"]])


def _lineas_rpc(lineas: list[dict], esperado: Decimal | None = None, fecha_inicio=None) -> list[dict]:
    salida = []
    for l in lineas:
        if l["tipo"] == TipoPago.GYM:
            if l.get("tipo_membresia_id") is None:
                raise ValueError("Una línea GYM debe indicar tipo_membresia_id")
            linea = {"kind": "membership", "amount": l["monto"], "plan_number": l["tipo_membresia_id"]}
            if esperado is not None:
                linea["expected"] = esperado
            if fecha_inicio is not None:
                linea["start_date"] = fecha_inicio.isoformat()
        else:
            if l.get("producto_servicio_id") is None:
                raise ValueError("Una línea de producto debe indicar producto_servicio_id")
            linea = {"kind": "product", "amount": l["monto"], "product_number": l["producto_servicio_id"]}
        salida.append(linea)
    return salida


def registrar_pago_parcial(db, cliente_id, monto_pagado, monto_esperado, metodo_pago, reportado_por,
                           mensaje_original, tipo_membresia_id=None, producto_servicio_id=None,
                           cliente_nombre=None, telefono=None, fecha_inicio=None):
    if not usar_supabase():
        from app.services.pagos import registrar_pago_parcial as _local
        return _local(db, cliente_id=cliente_id, monto_pagado=monto_pagado, monto_esperado=monto_esperado,
                      metodo_pago=metodo_pago, reportado_por=reportado_por, mensaje_original=mensaje_original,
                      tipo_membresia_id=tipo_membresia_id, producto_servicio_id=producto_servicio_id,
                      cliente_nombre=cliente_nombre, telefono=telefono, fecha_inicio=fecha_inicio)

    if monto_pagado >= monto_esperado:
        raise ValueError("monto_pagado debe ser menor que monto_esperado; usa register_payment para pagos completos")
    if not tipo_membresia_id and not producto_servicio_id:
        raise ValueError("Debe especificar tipo_membresia_id o producto_servicio_id")
    cliente = asegurar_cliente(db, cliente_id, cliente_nombre, telefono, reportado_por, mensaje_original)
    if cliente is None:
        raise ValueError("Un pago parcial necesita un cliente")

    if tipo_membresia_id:
        # el saldo queda en la propia suscripción (pendiente de pago): no hay deuda aparte
        pago = _pagar(cliente, metodo_pago,
                      [{"tipo": TipoPago.GYM, "monto": monto_pagado, "tipo_membresia_id": tipo_membresia_id}],
                      reportado_por, mensaje_original, esperado=monto_esperado, fecha_inicio=fecha_inicio)
        return {"pago": pago, "deuda": SimpleNamespace(id=None)}

    pago = registrar_pago(db, cliente, monto_pagado, metodo_pago,
                          [{"tipo": TipoPago.PRODUCTO, "monto": monto_pagado, "producto_servicio_id": producto_servicio_id}],
                          reportado_por, mensaje_original)
    nombre = nombre_producto(db, producto_servicio_id) or "producto"
    deuda = registrar_deuda(db, cliente, monto_esperado - monto_pagado, reportado_por, mensaje_original,
                            concepto=f"Saldo de {nombre}")
    return {"pago": pago, "deuda": deuda}


def registrar_deuda(db, cliente_id, monto, reportado_por, mensaje_original, concepto=None,
                    cliente_nombre=None, commit=True, pago_id=None, telefono=None):
    if not usar_supabase():
        from app.services.deudas import registrar_deuda as _local
        return _local(db, cliente_id=cliente_id, monto=monto, reportado_por=reportado_por,
                      mensaje_original=mensaje_original, concepto=concepto, cliente_nombre=cliente_nombre,
                      commit=commit, pago_id=pago_id, telefono=telefono)
    cliente = asegurar_cliente(db, cliente_id, cliente_nombre, telefono, reportado_por, mensaje_original)
    if cliente is None:
        raise ValueError("Una deuda necesita un cliente")
    r = sb.rpc("bot_register_debt", p_client_number=cliente, p_client_name=None, p_amount=monto,
               p_concept=concepto, p_reported_by=reportado_por, p_original_message=mensaje_original)
    return SimpleNamespace(id=r["debt_number"])


def pagar_deuda(db, cliente_id, monto, metodo_pago, reportado_por, mensaje_original):
    """Alguien con deudas sueltas paga: se aplica a las más viejas primero. Solo con Supabase."""
    if not usar_supabase():
        raise ValueError("Pagar una deuda solo funciona con GYM_BACKEND=supabase")
    r = sb.rpc("bot_pay_debt", p_client_number=cliente_id, p_amount=monto, p_method=_metodo(metodo_pago),
               p_reported_by=reportado_por, p_original_message=mensaje_original)
    return SimpleNamespace(id=r["number"], saldo_restante=Decimal(str(r["saldo_restante"])))


# --- reporte del día y anulaciones ----------------------------------------------------------
def datos_dia(db, fecha: date) -> dict:
    """Pagos, anulados, deudas y cierre de un día, con la misma forma en los dos backends."""
    if not usar_supabase():
        from app.services.reportes import datos_dia_local
        return datos_dia_local(db, fecha)
    r = sb.rpc("bot_day_report", p_date=fecha)
    cierre = r["close"]
    cierre["fecha"] = _a_fecha(cierre["fecha"])
    cierre["cantidad_pagos"] = int(cierre["cantidad_pagos"])
    return {
        "cierre": cierre,
        "pagos": [{
            "numero": p["number"], "hora": p["hora"], "cliente": p["cliente"],
            "concepto": str(p["concepto"]).capitalize(), "monto": p["monto"],
            "metodo": str(p["metodo"]).capitalize(), "reportado_por": p["reportado_por"] or "panel",
            "por_aclarar": False,
        } for p in r["pagos"]],
        "anulados": [{
            "numero": a["number"], "cliente": a.get("cliente"),
            "monto": Decimal(str(a["monto"])) if a.get("monto") else None,
            "anulado_por": a["anulado_por"],
        } for a in r["anulados"]],
        "deudas": r["deudas_nuevas"],
    }


def info_pago(db, numero: int) -> dict | None:
    """{reportado_por, monto, cliente} del pago o venta P<numero>, o None si no existe (solo Supabase)."""
    r = sb.rpc("bot_entry_info", p_number=numero)
    if not r:
        return None
    return {"reportado_por": r["reported_by"], "monto": Decimal(str(r["amount"])),
            "cliente": r.get("client_name"), "anulado": bool(r.get("voided"))}


def anular(db, numero: int, anulado_por: str, motivo: str) -> dict:
    """Anula P<numero> en Supabase. Mismo resultado que anulaciones.anular_pago."""
    r = sb.rpc("bot_void", p_number=numero, p_voided_by=anulado_por, p_reason=motivo)
    return {"cliente": r.get("client_name"),
            "membresias_canceladas": 1 if r.get("subscription_canceled") else 0,
            "deudas_anuladas": 0,
            "deuda_reabierta": Decimal(str(r.get("debt_reopened") or 0)),
            "fechas_recalculadas": int(r.get("dates_recalculated") or 0),
            "membresias_posteriores": 1 if r.get("later_subscriptions") else 0}


def detalle_pago(db, numero: int) -> dict | None:
    """Detalle de P<numero> (pago de membresía o venta, vigente o anulada); None si no existe."""
    r = sb.rpc("bot_payment_detail", p_number=numero)
    if r:
        r["monto"] = Decimal(str(r["monto"]))
    return r
