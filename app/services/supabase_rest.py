# app/services/supabase_rest.py
"""
Cliente mínimo para llamar a las funciones bot_* de Supabase (PostgREST).

Se usa la service key (variable SUPABASE_SECRET_KEY): salta los permisos por fila, así que
SOLO vive en el servidor del bot, nunca en el navegador. Los errores que lanzan las funciones
SQL ya vienen en español pensados para el staff ("El monto supera el saldo pendiente..."),
así que se devuelven tal cual como ValueError, igual que las validaciones del bot.
"""
import json
import os
from decimal import Decimal
from typing import Any

import httpx


class SupabaseError(RuntimeError):
    """Falla de conexión o respuesta inesperada (no un error de negocio)."""


_cliente: httpx.Client | None = None


def _config() -> tuple[str, str]:
    url = os.getenv("SUPABASE_URL", "").rstrip("/")
    clave = os.getenv("SUPABASE_SECRET_KEY", "")
    if not url or not clave:
        raise SupabaseError("Faltan SUPABASE_URL o SUPABASE_SECRET_KEY en el .env")
    return url, clave


def usar_transporte(transport: httpx.BaseTransport | None) -> None:
    """Para las pruebas: reemplaza la conexión real por una simulada (None = volver a la real)."""
    global _cliente
    _cliente = httpx.Client(transport=transport, timeout=15) if transport else None


def _http() -> httpx.Client:
    global _cliente
    if _cliente is None:
        _cliente = httpx.Client(timeout=15)
    return _cliente


def _json_seguro(valor: Any) -> Any:
    """Decimal y fechas no son JSON: los montos viajan como texto ('50000.00'), SQL los convierte."""
    if isinstance(valor, Decimal):
        return str(valor)
    if isinstance(valor, dict):
        return {k: _json_seguro(v) for k, v in valor.items()}
    if isinstance(valor, (list, tuple)):
        return [_json_seguro(v) for v in valor]
    if hasattr(valor, "isoformat"):
        return valor.isoformat()
    return valor


def rpc(nombre: str, **parametros: Any) -> Any:
    """Llama a public.<nombre>(...). Los números vuelven como Decimal (sin perder centavos)."""
    url, clave = _config()
    cuerpo = {k: _json_seguro(v) for k, v in parametros.items()}
    try:
        r = _http().post(
            f"{url}/rest/v1/rpc/{nombre}",
            headers={"apikey": clave, "Authorization": f"Bearer {clave}", "Content-Type": "application/json"},
            content=json.dumps(cuerpo),
        )
    except httpx.HTTPError as e:
        raise SupabaseError(f"No pude conectar con Supabase: {e}") from e

    if r.status_code >= 400:
        try:
            error = r.json()
        except ValueError:
            raise SupabaseError(f"Supabase respondió {r.status_code}: {r.text[:200]}")
        mensaje = error.get("message") or str(error)
        # P0001 = RAISE EXCEPTION de nuestras funciones: es un mensaje de negocio, no una falla
        if error.get("code") == "P0001":
            raise ValueError(mensaje)
        raise SupabaseError(f"Supabase respondió {r.status_code}: {mensaje}")

    if not r.content:
        return None
    return json.loads(r.text, parse_float=Decimal)
