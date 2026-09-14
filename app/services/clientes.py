# app/services/clientes.py
from rapidfuzz import process, fuzz
from sqlalchemy.orm import Session
from app.models.models import Cliente
from app.services.membresias import get_membresia_estado

#Find a Customer by name with tolerance for typos. Returns a list because there can be 0, 1, or multiple matches (real ambiguity).

def buscar_cliente(db: Session,  
                  nombre_buscado: str, 
                  umbral: int = 80) -> list[Cliente]:
    """
    Busca clientes por nombre con tolerancia a errores de tipeo.
    Devuelve una lista porque puede haber 0, 1, o varios matches (ambigüedad real).
    """
    clientes = db.query(Cliente).all()
    if not clientes:
        return []

    nombres = {c.id: c.nombre for c in clientes}
    resultados = process.extract(
        nombre_buscado,
        nombres,
        scorer=fuzz.WRatio,
        limit=5,
    )
    # resultados: lista de (nombre_encontrado, score, cliente_id)
    matches_id = [cliente_id for _, score, cliente_id in resultados if score >= umbral]

    return [c for c in clientes if c.id in matches_id]

#Create a new customer. If the customer already exists, return the existing one. Otherwise, create a new one and return it.
def crear_cliente(
    db: Session,
    nombre: str,
    telefono: str | None = None,
    forzar_creacion: bool = False,
) -> Cliente:
    """
    Crea un cliente nuevo.
    Por defecto, si ya existe un cliente con nombre muy similar, no crea uno nuevo --
    lanza un error para que quien llama decida (evitar duplicados por typos).
    """
    if not forzar_creacion:
        posibles_duplicados = buscar_cliente(db, nombre, umbral=90)  # umbral más estricto que para búsquedas normales
        if posibles_duplicados:
            nombres_encontrados = [c.nombre for c in posibles_duplicados]
            raise ValueError(
                f"Ya existe(n) cliente(s) con nombre similar: {nombres_encontrados}. "
                f"Si de verdad es un cliente nuevo, usa forzar_creacion=True."
            )

    cliente = Cliente(nombre=nombre, telefono=telefono)
    db.add(cliente)
    db.commit()
    db.refresh(cliente)
    return cliente

def listar_clientes_con_estado(db: Session) -> list[dict]:
    """Todos los clientes con su estado de membresía actual, para la vista de tabla del dashboard."""
    clientes = db.query(Cliente).order_by(Cliente.nombre.asc()).all()
    resultado = []
    for c in clientes:
        estado = get_membresia_estado(db=db, cliente_id=c.id)
        resultado.append({
            "cliente_id": c.id,
            "nombre": c.nombre,
            "telefono": c.telefono,
            "estado_membresia": estado,
        })
    return resultado 