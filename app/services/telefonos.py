"""
Los teléfonos se copian del mensaje, no los reescribe el modelo.

Pasó (12-dic): Nana escribió 3142223315 y la duda D48 / el reporte decían 314223315 (se perdió un dígito). El modelo
reescribe el texto de las dudas y a veces el campo `telefono`. Aquí, después del modelo y antes de guardar nada, todo
número parecido a un teléfono que el modelo devolvió pero que NO está en el mensaje se compara con los teléfonos que sí
dijo el mensaje; si se parece (a 1-2 dígitos), se reemplaza por el original.
"""
from __future__ import annotations

import re

_NUMERO = re.compile(r"(?<![\d.,])\+?\d[\d\s.-]{5,}\d(?!\d)")
_CAMPOS_INTOCABLES = {"mensaje_original", "reportado_por"}


def _digitos(texto: str) -> str:
    return re.sub(r"\D", "", texto)


def _telefonos_del_mensaje(texto: str) -> list[str]:
    """Dígitos de cada número de 7 a 13 cifras del mensaje (sin montos con puntos tipo 50.000: esos son < 7 cifras)."""
    return [d for d in (_digitos(m.group()) for m in _NUMERO.finditer(texto or "")) if 7 <= len(d) <= 13]


def _distancia(a: str, b: str) -> int:
    previa = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        actual = [i]
        for j, y in enumerate(b, 1):
            actual.append(min(previa[j] + 1, actual[j - 1] + 1, previa[j - 1] + (x != y)))
        previa = actual
    return previa[-1]


def corregir_en_texto(texto: str, originales: list[str]) -> str:
    def _arreglar(m: re.Match) -> str:
        d = _digitos(m.group())
        if len(d) < 7 or d in originales:
            return m.group()
        cerca = [o for o in originales if abs(len(o) - len(d)) <= 1 and _distancia(o, d) <= 2]
        return cerca[0] if len(cerca) == 1 else m.group()      # si hay duda entre varios, no se toca
    return _NUMERO.sub(_arreglar, texto)


def corregir_telefonos(salida, mensaje: str):
    """Recorre lo que devolvió el modelo (textos, argumentos, dudas) y deja los teléfonos como los escribieron."""
    originales = _telefonos_del_mensaje(mensaje)
    if not originales:
        return salida

    def _rec(x):
        if isinstance(x, str):
            return corregir_en_texto(x, originales)
        if isinstance(x, dict):
            return {k: (v if k in _CAMPOS_INTOCABLES else _rec(v)) for k, v in x.items()}
        if isinstance(x, list):
            return [_rec(v) for v in x]
        return x

    return _rec(salida)
