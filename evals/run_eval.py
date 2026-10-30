# evals/run_eval.py
"""
Corre el set de evaluación contra el agente.

    python -m evals.run_eval                          # todos los casos (para validar antes de dar algo por bueno)
    python -m evals.run_eval --set generalizacion     # solo el set held-out
    python -m evals.run_eval --set principal          # solo el set principal
    python -m evals.run_eval --set clientes           # solo clientes nuevos y lotes
    python -m evals.run_eval --set ignorar            # charla de grupo (debe callar) + casos trampa
    python -m evals.run_eval --fallidos               # solo los que fallaron en la última corrida
                                                      # (se combina con --set)

Cada corrida guarda el resultado de cada caso en evals/ultimo_resultado.json.
Una corrida --fallidos solo actualiza los casos que corrió; el resto conserva
su último resultado, así el archivo siempre refleja el estado de todos los casos.
Al final se compara contra lo que había en el archivo antes de correr.
"""
import argparse
import json
from datetime import datetime
from pathlib import Path

from app.database import SessionLocal
from app.services.agente import CAMPOS_USO, procesar_mensaje_con_agente
from evals.casos_evaluacion import CASOS
from evals.casos_generalizacion import CASOS_GENERALIZACION
from evals.casos_clientes_lotes import CASOS_CLIENTES_LOTES
from evals.casos_ignorar import CASOS_IGNORAR
from app.services import gym
from app.services.clientes import normalizar_nombre

ARCHIVO_RESULTADO = Path(__file__).parent / "ultimo_resultado.json"

SETS = {
    "principal": CASOS,
    "generalizacion": CASOS_GENERALIZACION,
    "clientes": CASOS_CLIENTES_LOTES,
    "ignorar": CASOS_IGNORAR,
}
TODOS_LOS_CASOS = CASOS + CASOS_GENERALIZACION + CASOS_CLIENTES_LOTES + CASOS_IGNORAR

# USD por millón de tokens, claude-haiku-4-5. El caché se cobra aparte:
# escribirlo cuesta 1.25x el input normal y leerlo 0.1x.
PRECIO_MTOK = {
    "input_tokens": 1.00,
    "output_tokens": 5.00,
    "cache_creation_input_tokens": 1.25,
    "cache_read_input_tokens": 0.10,
}


def costo_usd(uso: dict) -> float:
    return sum(uso.get(campo, 0) * precio for campo, precio in PRECIO_MTOK.items()) / 1_000_000


def verificar_clientes(db, caso, resultado: dict) -> str | None:
    """
    Para los casos con clientes_existentes / clientes_nuevos / dudas_sobre:
    revisa a quién se le asignó cada operación. Devuelve el motivo del fallo,
    o None si está bien.
    """
    if not (caso.clientes_existentes or caso.clientes_nuevos or caso.dudas_sobre):
        return None
    contenido = resultado["contenido"]
    if resultado["tipo"] == "accion_pendiente_confirmacion":
        acciones, dudas = [contenido], []
    elif resultado["tipo"] == "lote_pendiente_confirmacion":
        acciones, dudas = contenido["acciones"], contenido["dudas"]
    else:
        return None  # el tipo ya falló o no aplica

    mismo = lambda a, b: normalizar_nombre(a) == normalizar_nombre(b)
    asignados = []  # (nombre, es_nuevo) de cada operación
    for a in acciones:
        args = a["argumentos"]
        if args.get("cliente_id"):
            nombre = gym.nombre_cliente(db, args["cliente_id"])      # local o Supabase, según GYM_BACKEND
            asignados.append((nombre or f"id {args['cliente_id']}", False))
        elif args.get("cliente_nombre"):
            asignados.append((args["cliente_nombre"], True))

    for nombre in caso.clientes_existentes:
        if not any(mismo(n, nombre) and not nuevo for n, nuevo in asignados):
            return f"{nombre} no se usó por su cliente_id (asignados: {asignados})"
    for nombre in caso.clientes_nuevos:
        if not any(mismo(n, nombre) and nuevo for n, nuevo in asignados):
            return f"{nombre} no va como cliente nuevo (asignados: {asignados})"
    if caso.clientes_existentes or caso.clientes_nuevos:
        esperados = caso.clientes_existentes + caso.clientes_nuevos
        sobrantes = [n for n, _ in asignados if not any(mismo(n, e) for e in esperados)]
        if sobrantes:
            return f"operación para alguien que no debía tenerla: {sobrantes}"

    texto_dudas = normalizar_nombre(" ".join(f"{d['pregunta']} {d.get('texto_afectado') or ''}" for d in dudas))
    for nombre in caso.dudas_sobre:
        if normalizar_nombre(nombre) not in texto_dudas:
            return f"{nombre} no quedó como duda (dudas: {[d['pregunta'] for d in dudas]})"
    return None


def cargar_anterior() -> dict:
    if not ARCHIVO_RESULTADO.exists():
        return {}
    return json.loads(ARCHIVO_RESULTADO.read_text(encoding="utf-8"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--set", choices=["todos", *SETS], default="todos",
                        help="qué set de casos correr (por defecto, todos)")
    parser.add_argument("--fallidos", action="store_true",
                        help="correr solo los casos que fallaron en la última corrida "
                             "(o cuya etiqueta cambió desde entonces)")
    args = parser.parse_args()

    anterior = cargar_anterior()
    casos_anteriores = anterior.get("casos", {})

    casos_del_set = TODOS_LOS_CASOS if args.set == "todos" else SETS[args.set]
    casos = casos_del_set
    if args.fallidos:
        if not casos_anteriores:
            print("No hay corrida anterior guardada -- corriendo el set completo.")
        else:
            # también los casos cuya etiqueta cambió desde la última corrida:
            # su "ok" guardado se calculó contra la etiqueta vieja
            casos = [
                c for c in casos_del_set
                if not casos_anteriores.get(c.mensaje, {}).get("ok", False)
                or casos_anteriores[c.mensaje]["esperado"] != c.tipo_esperado.value
            ]
            if not casos:
                print("No hay casos fallidos en la última corrida. Nada que correr.")
                return

    db = SessionLocal()
    uso_total = {campo: 0 for campo in CAMPOS_USO}
    uso_total["llamadas"] = 0
    resultados = {}

    for caso in casos:
        resultado = procesar_mensaje_con_agente(db, caso.mensaje, reportado_por=caso.reportado_por)
        tipo_obtenido = resultado["tipo"]

        acierto_tipo = tipo_obtenido == caso.tipo_esperado.value
        if caso.tipo_esperado == "accion_pendiente_confirmacion" and acierto_tipo:
            acierto_tool = resultado["contenido"]["tool"] == caso.tool_esperada
        else:
            acierto_tool = True  # no aplica
        motivo_clientes = verificar_clientes(db, caso, resultado) if acierto_tipo else None

        uso = resultado.get("uso", {})
        for campo in uso_total:
            uso_total[campo] += uso.get(campo, 0)

        resultados[caso.mensaje] = {
            "ok": acierto_tipo and acierto_tool and motivo_clientes is None,
            "esperado": caso.tipo_esperado.value,
            "obtenido": tipo_obtenido,
            "detalle": resultado["contenido"],
            "motivo": motivo_clientes,
            "uso": uso,
        }

    db.close()

    # --- resultado de esta corrida ---
    aciertos = sum(r["ok"] for r in resultados.values())
    total = len(resultados)
    completa = args.set == "todos" and casos is casos_del_set
    modo = f"set {args.set}" + (", solo fallidos" if casos is not casos_del_set else "")
    print(f"\n=== RESULTADO ({modo}): {aciertos}/{total} ({aciertos/total*100:.1f}%) ===\n")

    fallos = {m: r for m, r in resultados.items() if not r["ok"]}
    if fallos:
        print("--- CASOS FALLIDOS ---")
        for mensaje, r in fallos.items():
            print(f"\nMensaje: \"{mensaje}\"")
            print(f"Esperado: {r['esperado']} | Obtenido: {r['obtenido']}")
            if r.get("motivo"):
                print(f"Motivo: {r['motivo']}")
            print(f"Detalle: {r['detalle']}")

    # --- tokens ---
    print("\n--- TOKENS DE ESTA CORRIDA ---")
    print(f"Llamadas al modelo:       {uso_total['llamadas']}")
    print(f"Input sin caché:          {uso_total['input_tokens']:>8,}")
    print(f"Escritura de caché:       {uso_total['cache_creation_input_tokens']:>8,}")
    print(f"Lectura de caché:         {uso_total['cache_read_input_tokens']:>8,}")
    print(f"Output:                   {uso_total['output_tokens']:>8,}")
    print(f"Costo estimado:           ${costo_usd(uso_total):.4f} USD")
    if anterior.get("uso_ultima_corrida"):
        previo = anterior["uso_ultima_corrida"]
        print(f"Corrida anterior ({previo.get('modo', '?')}, {previo.get('casos', '?')} casos): "
              f"${costo_usd(previo):.4f} USD")

    # --- comparación contra lo guardado ---
    if casos_anteriores:
        cambios = []
        for mensaje, r in resultados.items():
            antes = casos_anteriores.get(mensaje)
            if antes is not None and antes["ok"] != r["ok"]:
                cambios.append(f"  {'ARREGLADO' if r['ok'] else 'ROTO     '}  \"{mensaje}\"")
            elif antes is None:
                cambios.append(f"  NUEVO      \"{mensaje}\" ({'ok' if r['ok'] else 'falla'})")
        print("\n--- CAMBIOS VS. ÚLTIMA CORRIDA GUARDADA ---")
        print("\n".join(cambios) if cambios else "  Ninguno.")

    # --- guardar: los casos no corridos conservan su último resultado ---
    casos_guardados = {**casos_anteriores, **resultados}
    casos_guardados = {c.mensaje: casos_guardados[c.mensaje] for c in TODOS_LOS_CASOS if c.mensaje in casos_guardados}

    def estado(lista):
        con_resultado = [casos_guardados[c.mensaje] for c in lista if c.mensaje in casos_guardados]
        return f"{sum(r['ok'] for r in con_resultado)}/{len(lista)}" + (
            f" ({len(lista) - len(con_resultado)} sin correr)" if len(con_resultado) < len(lista) else "")

    ARCHIVO_RESULTADO.write_text(json.dumps({
        "fecha": datetime.now().isoformat(timespec="seconds"),
        "estado": {nombre: estado(lista) for nombre, lista in SETS.items()},
        "ultima_corrida_completa": (
            datetime.now().isoformat(timespec="seconds") if completa
            else anterior.get("ultima_corrida_completa")
        ),
        "uso_ultima_corrida": {**uso_total, "modo": modo, "casos": total},
        "casos": casos_guardados,
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    print(f"\nEstado guardado en evals/{ARCHIVO_RESULTADO.name}:")
    for nombre, lista in SETS.items():
        print(f"  {nombre:<15} {estado(lista)}")
    if not completa:
        print("(Corrida parcial -- haz una corrida completa antes de dar el cambio por bueno.)")


if __name__ == "__main__":
    main()
