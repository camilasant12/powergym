# app/services/catalogo.py
from sqlalchemy.orm import Session
from app.models.models import ProductoServicio, TipoMembresia


def obtener_catalogo_para_prompt(db: Session) -> dict:
    productos = db.query(ProductoServicio).filter_by(activo=True).all()
    tipos_membresia = db.query(TipoMembresia).filter_by(activo=True).all()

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