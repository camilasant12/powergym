# app/services/catalogo.py
from sqlalchemy.orm import Session
from app.services import gym


def obtener_catalogo_para_prompt(db: Session) -> dict:
    # orden fijo: el catálogo va en el prefijo cacheado del prompt, y si cambiara de orden
    # cambiaría el texto e invalidaría el caché. Viene de gym (base local o Supabase).
    cat = gym.catalogo(db)
    productos, membresias = cat["productos"], cat["membresias"]

    productos_texto = "\n".join(
        f"- {p['nombre']} (id={p['id']}, tipo={p['tipo']}): ${p['precio']}" for p in productos)
    membresias_texto = "\n".join(
        f"- {m['nombre']} (id={m['id']}, {m['dias']} días): ${m['precio']}" for m in membresias)

    # Regla E del prompt ya hecha: qué montos identifican un solo concepto.
    # Comparar un monto contra todo el catálogo el modelo no lo hacía bien
    # ("pagó 50 mil" -> preguntaba el concepto aunque solo la mensualidad vale eso).
    conceptos_por_precio: dict = {}
    for m in membresias:
        conceptos_por_precio.setdefault(m["precio"], []).append(m["nombre"].lower())
    for p in productos:
        conceptos_por_precio.setdefault(p["precio"], []).append(p["nombre"])
    montos_unicos_texto = "\n".join(
        f"- ${precio:,.0f}".replace(",", ".") + f" -> {conceptos[0]}"
        for precio, conceptos in sorted(conceptos_por_precio.items(), reverse=True)
        if len(conceptos) == 1
    )

    return {
        "productos_servicios": productos_texto,
        "tipos_membresia": membresias_texto,
        "montos_unicos": montos_unicos_texto,
    }
