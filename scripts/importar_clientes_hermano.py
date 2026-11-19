# scripts/importar_clientes_hermano.py
"""
Carga en TU Supabase los clientes, membresías y pagos que bajó scripts/exportar_clientes_hermano.py.

    python -m scripts.importar_clientes_hermano                 # PRUEBA: hace todo dentro de una transacción y la
                                                                #   deshace al final. No guarda nada.
    python -m scripts.importar_clientes_hermano --aplicar       # igual, pero GUARDA.
    python -m scripts.importar_clientes_hermano --sin-base      # no toca ninguna base: solo revisa los archivos
                                                                #   y escribe la lista de nombres repetidos.
    opciones: --carpeta ~/export_hermano   --sin-borrar (no borra los datos de prueba; para una base vacía)
              --fusionar-repetidos [todos|mismo-telefono]   deja un cliente por nombre repetido, conservando la historia

Qué hace, en este orden (todo en UNA transacción: o entra todo o no entra nada):
  1. Borra los datos de prueba: eventos, dudas, acciones pendientes, mensajes, deudas, ventas, pagos, membresías
     y clientes. NO toca usuarios (profiles), planes, productos ni cuentas bancarias. Solo en una base local.
  2. Planes: usa los tuyos (Mensualidad, Quincena, Semana). «Rutina» y «Promoción» se crean INACTIVOS: solo para
     que la historia de membresías tenga su plan. Inactivo = el bot no los ve (bot_catalog solo lista los activos).
  3. Copia clientes, membresías y pagos con sus mismos identificadores.
     - Se quitan los usuarios que los crearon y las cuentas bancarias (no existen en tu base).
     - Cada cliente y membresía queda con un evento «Importación» (origen: sistema).
  4. Muestra el resumen y comprueba que lo que ve el bot (planes activos) no cambió.

Se niega a correr contra una base que no sea local (DATABASE_URL), salvo con --forzar y --sin-borrar.
"""
import argparse
import collections
import json
import os
import sys
import unicodedata
from pathlib import Path

PLANES_PROPIOS = {"mensualidad", "quincena", "semana"}      # se usan los que ya existen en tu base
PLANES_HISTORICOS = {"rutina", "promoción", "promocion"}     # se crean inactivos
TABLAS_DE_PRUEBA = [
    "events", "clarifications", "pending_actions", "whatsapp_messages", "debt_payments", "debts",
    "voided_payments", "product_sales", "payments", "subscriptions", "clients",
]
COLUMNAS_CLIENTE = ["id", "dni_type", "dni_number", "first_name", "last_name", "phone", "alternative_phone",
                    "alias", "is_active", "created_at", "updated_at"]       # search_text es calculada: no se copia
COLUMNAS_MEMBRESIA = ["id", "client_id", "plan_id", "start_date", "end_date", "status", "base_price",
                      "discount_amount", "cancellation_date", "cancellation_reason", "created_at", "updated_at"]
COLUMNAS_PAGO = ["id", "subscription_id", "amount", "payment_method", "payment_date", "notes", "created_at"]


def _norm(t: str) -> str:
    return " ".join("".join(c for c in unicodedata.normalize("NFD", t or "") if unicodedata.category(c) != "Mn").lower().split())


def leer(carpeta: Path) -> dict[str, list[dict]]:
    return {t: json.loads((carpeta / f"{t}.json").read_text(encoding="utf-8"))
            for t in ("clients", "plans", "subscriptions", "payments")}


def revisar(d: dict) -> list[str]:
    """Problemas que harían fallar la carga (referencias rotas). Lista vacía = todo bien."""
    problemas = []
    clientes = {c["id"] for c in d["clients"]}
    planes = {p["id"] for p in d["plans"]}
    subs = {s["id"] for s in d["subscriptions"]}
    problemas += [f"membresía {s['id']}: cliente inexistente" for s in d["subscriptions"] if s["client_id"] not in clientes]
    problemas += [f"membresía {s['id']}: plan inexistente" for s in d["subscriptions"] if s["plan_id"] not in planes]
    problemas += [f"pago {p['id']}: membresía inexistente" for p in d["payments"] if p["subscription_id"] not in subs]
    return problemas


def nombres_repetidos(d: dict) -> list[dict]:
    """Clientes con el mismo nombre y apellido, con datos para decidir si son la misma persona."""
    por_nombre = collections.defaultdict(list)
    for c in d["clients"]:
        por_nombre[(_norm(c["first_name"]), _norm(c["last_name"]))].append(c)
    out = []
    for grupo in por_nombre.values():
        if len(grupo) < 2:
            continue
        for c in grupo:
            mias = [s for s in d["subscriptions"] if s["client_id"] == c["id"]]
            out.append({
                "nombre": f"{c['first_name']} {c['last_name']}".strip(), "telefono": c.get("phone") or "",
                "activo": "sí" if c["is_active"] else "no", "membresias": len(mias),
                "ultima_vencia": max((s["end_date"] for s in mias), default=""),
                "mismo_telefono_que_otro": "sí" if sum(1 for o in grupo if o.get("phone") and o["phone"] == c.get("phone")) > 1 else "no",
            })
    return out


def fusionar_repetidos(d: dict, solo_mismo_telefono: bool = False) -> tuple[dict, list[str]]:
    """
    Deja UN cliente por cada nombre repetido, sin perder historia: las membresías (y con ellas los pagos) del
    registro que sobra pasan al que se queda.
    - Se queda el registro con la membresía MÁS RECIENTE (la que vence más tarde); su nombre y su teléfono
      son los que valen. Si no tenía teléfono, se toma el del otro; si los dos tenían y son distintos, el otro
      queda como teléfono alterno (si estaba libre).
    - La cédula del cliente fusionado queda en BLANCO (las dos cédulas originales quedan solo en el informe).
    - «Activo» si alguno de los dos lo estaba.
    Con solo_mismo_telefono=True solo se fusionan los grupos donde todos comparten el mismo teléfono.
    Si dos registros tienen una membresía «activa» cada uno no se fusionan (la base no permite dos activas).
    """
    por_nombre = collections.defaultdict(list)
    for c in d["clients"]:
        por_nombre[(_norm(c["first_name"]), _norm(c["last_name"]))].append(c)
    subs_de = collections.defaultdict(list)
    for sub in d["subscriptions"]:
        subs_de[sub["client_id"]].append(sub)

    def clave(c):
        mias = subs_de[c["id"]]
        vigente = sum(1 for x in mias if x["status"] in ("active", "scheduled", "pending_payment"))
        return (max((x["end_date"] for x in mias), default=""), vigente, len(mias), c["is_active"])

    sobran, informe = {}, []
    clientes = {c["id"]: dict(c) for c in d["clients"]}
    nuevas_subs = [dict(x) for x in d["subscriptions"]]
    for grupo in por_nombre.values():
        if len(grupo) < 2:
            continue
        nombre = f"{grupo[0]['first_name']} {grupo[0]['last_name']}".strip()
        if solo_mismo_telefono and (len({c.get("phone") for c in grupo}) != 1 or not grupo[0].get("phone")):
            informe.append(f"{nombre}: NO se fusionó (teléfonos distintos; se pidió fusionar solo los del mismo teléfono)")
            continue
        activas = sum(1 for c in grupo if any(x["status"] == "active" for x in subs_de[c["id"]]))
        if activas > 1:
            informe.append(f"{nombre}: NO se fusionó (los dos tienen una membresía activa)")
            continue
        ordenados = sorted(grupo, key=clave, reverse=True)
        queda, otros = clientes[ordenados[0]["id"]], ordenados[1:]
        for o in otros:
            for sub in nuevas_subs:
                if sub["client_id"] == o["id"]:
                    sub["client_id"] = queda["id"]
            if o.get("phone") and not queda.get("phone"):
                queda["phone"] = o["phone"]
            elif o.get("phone") and o["phone"] != queda.get("phone") and not queda.get("alternative_phone"):
                queda["alternative_phone"] = o["phone"]
            queda["is_active"] = queda["is_active"] or o["is_active"]
            sobran[o["id"]] = True
            informe.append(
                f"{nombre}: se dejó el registro con cédula {queda['dni_number']} ({len(subs_de[queda['id']])} membresías) y se "
                f"fusionó el de cédula {o['dni_number']} ({len(subs_de[o['id']])} membresías) dentro de él; "
                f"el cliente quedó con la cédula en blanco")
        queda["dni_type"], queda["dni_number"] = None, None
    d2 = dict(d)
    d2["clients"] = [clientes[c["id"]] for c in d["clients"] if c["id"] not in sobran]
    d2["subscriptions"] = nuevas_subs
    return d2, informe


def nombres_parecidos(d: dict, umbral: float = 0.92) -> list[tuple[str, str]]:
    """Pares de nombres casi iguales pero no idénticos (posibles errores de escritura: Karen/Karmen). Solo se informan."""
    from difflib import SequenceMatcher
    nombres = sorted({_norm(f"{c['first_name']} {c['last_name']}") for c in d["clients"]})
    return [(a, b) for i, a in enumerate(nombres) for b in nombres[i + 1:] if SequenceMatcher(None, a, b).ratio() >= umbral]


def escribir_repetidos(filas: list[dict], carpeta: Path) -> Path:
    ruta = carpeta / "nombres_repetidos.txt"
    lineas = ["Nombres que aparecen más de una vez (¿misma persona o dos personas?)", ""]
    for f in filas:
        lineas.append(f"{f['nombre']:<34} tel {f['telefono']:<16} activo: {f['activo']:<3} membresías: {f['membresias']:<2} "
                      f"última vence: {f['ultima_vencia'] or '-':<10} mismo teléfono que el otro: {f['mismo_telefono_que_otro']}")
    ruta.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    return ruta


def resumen_archivos(d: dict) -> str:
    estados = collections.Counter(s["status"] for s in d["subscriptions"])
    return (f"Archivos: {len(d['clients'])} clientes, {len(d['subscriptions'])} membresías "
            f"({', '.join(f'{k}={v}' for k, v in sorted(estados.items()))}), {len(d['payments'])} pagos.")


def _fila(origen: dict, columnas: list[str]) -> dict:
    return {c: origen.get(c) for c in columnas}


def importar(conn, d: dict, borrar: bool) -> dict:
    from sqlalchemy import text
    resultado = {}
    catalogo_antes = sorted(p["name"] for p in conn.execute(text("select public.bot_catalog()")).scalar()["plans"])

    if borrar:
        conn.execute(text("truncate table " + ", ".join(f"public.{t}" for t in TABLAS_DE_PRUEBA) + " restart identity cascade"))
        conn.execute(text("alter sequence public.entry_number_seq restart"))

    # planes: los del hermano se traducen a los tuyos por nombre
    plan_de = {}
    for p in d["plans"]:
        nombre = _norm(p["name"])
        propio = conn.execute(
            text("select id from public.plans where lower(name) = :n or slug = :s or slug = :n limit 1"),
            {"n": nombre, "s": p.get("slug")}).first()
        if propio is None and (nombre in PLANES_HISTORICOS):
            conn.execute(text(
                "insert into public.plans (id, name, slug, description, duration_unit, duration_count, is_active, currency) "
                "values (:id, :name, :slug, :d, cast(:u as duration_type_enum), :c, false, :cur)"),
                {"id": p["id"], "name": p["name"], "slug": p["slug"], "d": p.get("description"),
                 "u": p["duration_unit"], "c": p["duration_count"], "cur": p.get("currency") or "COP"})
            plan_de[p["id"]] = p["id"]
            resultado.setdefault("planes_creados", []).append(p["name"])
        elif propio is not None:
            plan_de[p["id"]] = propio.id
        else:
            tuyos = conn.execute(text("select number, name, slug, is_active from public.plans order by number")).all()
            raise SystemExit(
                f"El plan «{p['name']}» (slug «{p.get('slug')}») del hermano no existe en tu base y no sé qué hacer con él.\n"
                "Planes que hay en tu base:\n" + "\n".join(f"  #{t.number} {t.name!r} slug={t.slug!r} activo={t.is_active}" for t in tuyos)
                or "  (ninguno)")

    conn.execute(text("select public.set_origin('sistema', 'Importación', 'Importado del sistema anterior')"))
    conn.execute(text(
        "insert into public.clients (id, dni_type, dni_number, first_name, last_name, phone, alternative_phone, alias, "
        "is_active, created_at, updated_at) values (:id, :dni_type, :dni_number, :first_name, "
        ":last_name, :phone, :alternative_phone, :alias, :is_active, :created_at, :updated_at)"),
        [_fila(c, COLUMNAS_CLIENTE) for c in sorted(d["clients"], key=lambda c: c["created_at"])])

    subs = []
    for s in sorted(d["subscriptions"], key=lambda s: s["created_at"]):
        f = _fila(s, COLUMNAS_MEMBRESIA)
        f["plan_id"] = plan_de[s["plan_id"]]
        subs.append(f)
    conn.execute(text(
        "insert into public.subscriptions (id, client_id, plan_id, start_date, end_date, status, base_price, discount_amount, "
        "cancellation_date, cancellation_reason, created_at, updated_at) values (:id, :client_id, :plan_id, :start_date, "
        ":end_date, :status, :base_price, :discount_amount, :cancellation_date, "
        ":cancellation_reason, :created_at, :updated_at)"), subs)

    # por fecha: así los números de pago (P1, P2…) quedan en orden cronológico
    conn.execute(text(
        "insert into public.payments (id, subscription_id, amount, payment_method, payment_date, notes, created_at) "
        "values (:id, :subscription_id, :amount, :payment_method, :payment_date, :notes, :created_at)"),
        [_fila(p, COLUMNAS_PAGO) for p in sorted(d["payments"], key=lambda p: p["payment_date"])])

    for t in ("clients", "subscriptions", "payments"):
        resultado[t] = conn.execute(text(f"select count(*) from public.{t}")).scalar()
    resultado["bot_ve_clientes"] = len(conn.execute(text("select public.bot_clients()")).scalar())
    catalogo_despues = sorted(p["name"] for p in conn.execute(text("select public.bot_catalog()")).scalar()["plans"])
    resultado["catalogo_bot_antes"], resultado["catalogo_bot_despues"] = catalogo_antes, catalogo_despues
    return resultado


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--carpeta", default=str(Path.home() / "export_hermano"))
    ap.add_argument("--aplicar", action="store_true", help="guarda de verdad (sin esto es solo una prueba)")
    ap.add_argument("--sin-base", action="store_true", help="solo revisa los archivos, no se conecta a ninguna base")
    ap.add_argument("--fusionar-repetidos", nargs="?", const="todos", choices=["todos", "mismo-telefono"],
                    help="deja un cliente por nombre repetido (todos) o solo cuando comparten teléfono (mismo-telefono)")
    ap.add_argument("--sin-borrar", action="store_true", help="no borra los datos de prueba")
    ap.add_argument("--forzar", action="store_true", help="permite una base que no es local (solo con --sin-borrar)")
    a = ap.parse_args()
    carpeta = Path(a.carpeta).expanduser()

    d = leer(carpeta)
    print(resumen_archivos(d))
    problemas = revisar(d)
    if problemas:
        print("Referencias rotas en los archivos (no se importa nada):", *problemas[:10], sep="\n  ")
        return 1
    repetidos = nombres_repetidos(d)
    print(f"Nombres repetidos: {len({_norm(r['nombre']) for r in repetidos})} → {escribir_repetidos(repetidos, carpeta)}")
    parecidos = nombres_parecidos(d)
    if parecidos:
        ruta_p = carpeta / "nombres_parecidos.txt"
        ruta_p.write_text("Nombres casi iguales (¿error de escritura? NO se fusionan solos)\n\n"
                          + "\n".join(f"{x}  ~  {y}" for x, y in parecidos) + "\n", encoding="utf-8")
        print(f"Nombres casi iguales (no se tocan): {len(parecidos)} pares → {ruta_p}")
    if a.fusionar_repetidos:
        d, informe = fusionar_repetidos(d, solo_mismo_telefono=a.fusionar_repetidos == "mismo-telefono")
        ruta = carpeta / "fusion_repetidos.txt"
        ruta.write_text("\n".join(informe) + "\n", encoding="utf-8")
        hechas = sum(1 for l in informe if "se fusionó el de" in l or "se dejó el registro" in l)
        print(f"Fusión de repetidos ({a.fusionar_repetidos}): {hechas} fusionados, quedan {len(d['clients'])} clientes → {ruta}")
    if a.sin_base:
        return 0

    from dotenv import load_dotenv
    from sqlalchemy import create_engine
    from sqlalchemy.engine import make_url
    load_dotenv()
    url = os.getenv("DATABASE_URL")
    if not url:
        print("Falta DATABASE_URL en el .env")
        return 1
    host = make_url(url).host or ""
    es_local = host in ("127.0.0.1", "localhost", "::1", "")
    if not es_local and not (a.forzar and a.sin_borrar):
        print(f"DATABASE_URL apunta a '{host}', que no es una base local. Para una base remota: --forzar --sin-borrar "
              "(nunca se borran datos de una base remota desde este script).")
        return 1

    engine = create_engine(url)
    with engine.connect() as conn:
        trans = conn.begin()
        try:
            r = importar(conn, d, borrar=not a.sin_borrar)
            print(f"\nEn la base quedaron: {r['clients']} clientes, {r['subscriptions']} membresías, {r['payments']} pagos.")
            print(f"Planes nuevos (inactivos): {', '.join(r.get('planes_creados', [])) or 'ninguno'}")
            print(f"Clientes que ve el bot: {r['bot_ve_clientes']}")
            igual = r["catalogo_bot_antes"] == r["catalogo_bot_despues"]
            print(f"Planes que ve el bot: {', '.join(r['catalogo_bot_despues'])}  → {'sin cambios ✅' if igual else '⚠️ CAMBIARON'}")
            if not igual:
                raise RuntimeError(f"El catálogo del bot cambió: antes {r['catalogo_bot_antes']}, después {r['catalogo_bot_despues']}")
            if a.aplicar:
                trans.commit()
                print("\nGUARDADO.")
            else:
                trans.rollback()
                print("\nPRUEBA terminada: todo funcionó y NO se guardó nada. Para guardar: --aplicar")
        except Exception:
            trans.rollback()
            raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
