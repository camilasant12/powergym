"""
Copia SOLO LECTURA de los clientes y membresías del Supabase de tu hermano, para importarlos después.

La llave NO va en el código ni en el chat: se pasa por variables de entorno al correrlo.

    export HERMANO_SUPABASE_URL="https://xxxx.supabase.co"
    export HERMANO_SUPABASE_KEY="..."            # la llave que él te dio
    python -m scripts.exportar_clientes_hermano                      # deja los archivos en ~/export_hermano
    python -m scripts.exportar_clientes_hermano --salida /otra/ruta

Solo hace GET (leer). No escribe nada en su base. Quita el correo, la fecha de nacimiento, la dirección, el
género y el campo metadata: el bot no los usa. Deja los archivos FUERA del repositorio (son datos reales).
"""
import argparse
import json
import os
import ssl
import sys
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

TABLAS = ["clients", "plans", "subscriptions", "payments"]
QUITAR = {
    "clients": {"email", "birth_date", "address", "gender", "metadata"},
}
PAGINA = 1000


def leer_tabla(url: str, llave: str, tabla: str, pedir=None) -> list[dict]:
    """Todas las filas de una tabla (paginando). `pedir` existe para poder probarlo sin red."""
    pedir = pedir or _pedir
    filas, desde = [], 0
    while True:
        lote = pedir(f"{url.rstrip('/')}/rest/v1/{tabla}?select=*", llave, desde, desde + PAGINA - 1)
        filas += lote
        if len(lote) < PAGINA:
            return filas
        desde += PAGINA


def _contexto_ssl() -> ssl.SSLContext:
    """
    El Python instalado desde python.org en Mac no trae certificados y falla con CERTIFICATE_VERIFY_FAILED.
    `certifi` (ya instalado con anthropic/requests) trae los certificados de confianza. La verificación
    NUNCA se apaga: solo se le dice a Python dónde están los certificados.
    """
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _pedir(endpoint: str, llave: str, desde: int, hasta: int) -> list[dict]:
    req = urllib.request.Request(endpoint, method="GET", headers={
        "apikey": llave, "Authorization": f"Bearer {llave}", "Range-Unit": "items", "Range": f"{desde}-{hasta}",
    })
    try:
        with urllib.request.urlopen(req, timeout=60, context=_contexto_ssl()) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        cuerpo = e.read().decode("utf-8", "replace")[:300]
        raise SystemExit(f"Error {e.code} leyendo la tabla: {cuerpo}")


def limpiar(tabla: str, filas: list[dict]) -> list[dict]:
    quitar = QUITAR.get(tabla, set())
    return [{k: v for k, v in f.items() if k not in quitar} for f in filas]


def resumen(datos: dict[str, list[dict]]) -> str:
    out = [f"{t}: {len(datos[t])} filas" for t in TABLAS if t in datos]
    if "subscriptions" in datos:
        por_estado = Counter(s.get("status") for s in datos["subscriptions"])
        out.append("membresías por estado: " + ", ".join(f"{k}={v}" for k, v in sorted(por_estado.items(), key=str)))
    if "clients" in datos:
        sin_tel = sum(1 for c in datos["clients"] if not c.get("phone"))
        out.append(f"clientes sin teléfono: {sin_tel}")
    return "\n".join(out)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--salida", default=str(Path.home() / "export_hermano"))
    a = p.parse_args()
    url, llave = os.getenv("HERMANO_SUPABASE_URL"), os.getenv("HERMANO_SUPABASE_KEY")
    if not url or not llave:
        sys.exit("Faltan HERMANO_SUPABASE_URL y HERMANO_SUPABASE_KEY (ver el comienzo de este archivo).")
    if not url.startswith("https://"):
        sys.exit("La URL debe empezar con https://")
    salida = Path(a.salida).expanduser()
    if (Path.cwd() / "app").exists() and Path.cwd() in salida.resolve().parents:
        sys.exit("No guardes el export dentro del repositorio: son datos reales. Usa otra carpeta (--salida).")
    salida.mkdir(parents=True, exist_ok=True)

    datos = {}
    for tabla in TABLAS:
        datos[tabla] = limpiar(tabla, leer_tabla(url, llave, tabla))
        (salida / f"{tabla}.json").write_text(json.dumps(datos[tabla], ensure_ascii=False, indent=1), encoding="utf-8")
    print(resumen(datos))
    print(f"\nListo. Archivos en {salida}")


if __name__ == "__main__":
    main()
