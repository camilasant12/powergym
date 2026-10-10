# app/services/catalogo.py
from sqlalchemy.orm import Session
from app.models.models import ProductoServicio, TipoMembresia


def obtener_catalogo_para_prompt(db: Session) -> dict:
    # order_by fijo: el catálogo va en el prefijo cacheado del prompt, y sin
    # orden Postgres puede devolver las filas en otro orden tras un UPDATE,
    # lo que cambia el texto e invalida el caché.
    productos = db.query(ProductoServicio).filter_by(activo=True).order_by(ProductoServicio.id).all()
    tipos_membresia = db.query(TipoMembresia).filter_by(activo=True).order_by(TipoMembresia.id).all()

    productos_texto = "\n".join(
        f"- {p.nombre} (id={p.id}, tipo={p.tipo.value}): ${p.precio_referencia}"
        for p in productos
    )
    membresias_texto = "\n".join(
        f"- {t.nombre.value} (id={t.id}, {t.dias} días): ${t.precio_referencia}"
        for t in tipos_membresia
    )

    return {
        "productos_servicios": productos_texto,
        "tipos_membresia": membresias_texto,
    }