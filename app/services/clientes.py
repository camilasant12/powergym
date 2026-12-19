# app/services/clientes.py
import unicodedata
from rapidfuzz import process, fuzz, utils
from sqlalchemy.orm import Session
from app.models.models import Cliente
from app.services.membresias import get_membresia_estado

def normalizar_nombre(nombre: str) -> str:
    """Minúsculas, sin tildes ni signos: 'Sánchez' y 'sanchez' comparan igual."""
    sin_tildes = unicodedata.normalize("NFKD", nombre).encode("ascii", "ignore").decode()
    return utils.default_process(sin_tildes)


# Palabras que, solas, no nombran a nadie: "ella", "ese chico", "una señora"...
_PALABRAS_GENERICAS = {
    "ella", "el", "ellos", "ellas", "ese", "esa", "esos", "esas", "este", "esta", "aquel", "aquella",
    "un", "una", "la", "lo", "los", "las", "alguien", "persona", "chico", "chica", "senor", "senora",
    "muchacho", "muchacha", "joven", "tipo", "hombre", "mujer", "nino", "nina", "pelado", "pelada",
    "man", "vieja", "viejo", "mismo", "misma", "otro", "otra", "nuevo", "nueva",
}


# Parentescos que el equipo pone junto al nombre ("Diana Martinez hija"): son contexto, no parte del nombre.
_PARENTESCOS = {"hija", "hijo", "mama", "papa", "esposa", "esposo", "hermana", "hermano", "novia", "novio",
                "tia", "tio", "abuela", "abuelo", "prima", "primo", "sobrina", "sobrino", "amiga", "amigo"}


def limpiar_nombre_cliente(nombre: str | None) -> str | None:
    """Quita un parentesco al final del nombre ("Nohelis Sierra Ramírez mamá" → "Nohelis Sierra Ramírez").
    Solo si quedan al menos dos palabras de nombre."""
    if not nombre:
        return nombre
    palabras = nombre.split()
    if len(palabras) >= 3 and normalizar_nombre(palabras[-1]) in _PARENTESCOS:
        return " ".join(palabras[:-1])
    return nombre


def es_referencia_generica(nombre: str | None) -> bool:
    """True si «nombre» es un pronombre o una referencia ("ella", "ese chico"), no el nombre de un cliente."""
    if not nombre or not nombre.strip():
        return False
    palabras = normalizar_nombre(nombre).split()
    return bool(palabras) and all(p in _PALABRAS_GENERICAS for p in palabras)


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
    ids = ids_parecidos({c.id: c.nombre for c in clientes}, nombre_buscado, umbral)
    return [c for c in clientes if c.id in ids]


def ids_parecidos(nombres: dict, nombre_buscado: str, umbral: int = 80) -> set:
    """Parte pura de la búsqueda (sin base de datos): {id: nombre} -> ids que coinciden.
    La comparten la base local y Supabase, así el bot busca igual en las dos."""
    if not nombres:
        return set()
    resultados = process.extract(
        nombre_buscado,
        nombres,
        scorer=fuzz.WRatio,
        # sin esto la comparación distingue mayúsculas: "camilo prueba" no
        # alcanzaba el umbral contra "Camilo Prueba", y en WhatsApp casi todo
        # llega en minúsculas
        processor=normalizar_nombre,
        limit=5,
    )
    # resultados: lista de (nombre_encontrado, score, cliente_id)
    matches_id = [cid for _, score, cid in resultados if score >= umbral]

    # Si el nombre coincide exacto con alguien, ese es: "Iván David" no debe
    # traer también a "Juan David Ortega" (85 por compartir "David").
    # Con dos clientes de nombre idéntico vuelven los dos y sigue siendo ambiguo.
    buscado = normalizar_nombre(nombre_buscado)
    exactos = [cid for cid in matches_id if normalizar_nombre(nombres[cid]) == buscado]
    if exactos:
        return set(exactos)
    # Si TODAS las palabras escritas están en el nombre de un único cliente («Santiago Díaz» dentro de
    # «Santiago Díaz Tobarias»), es ese: los demás «Santiago» que la comparación aproximada también trae no
    # son candidatos. Con dos o más que lo contengan sigue siendo ambiguo.
    palabras = set(buscado.split())
    if palabras:
        contenidos = [cid for cid in matches_id if palabras <= set(normalizar_nombre(nombres[cid]).split())]
        if len(contenidos) == 1:
            return set(contenidos)
    return set(matches_id)


#Create a new customer. If the customer already exists, return the existing one. Otherwise, create a new one and return it.
def crear_cliente(
    db: Session,
    nombre: str,
    telefono: str | None = None,
    forzar_creacion: bool = False,
    commit: bool = True,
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

    cliente = Cliente(nombre=nombre, telefono=limpiar_telefono(telefono) if telefono else None)
    db.add(cliente)
    if commit:
        db.commit()
        db.refresh(cliente)
    else:
        db.flush()          # obtiene el id, pero no confirma: lo cierra quien llama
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


## Se utilza para que si se pasa un cliente que no existe, lo cree. Si se pasa un id, lo respeta. Si se pasa un nombre, 
#busca y si no existe lo crea. Devuelve el id del cliente final para que siga con el proceso de registrar pago.

def limpiar_telefono(telefono) -> str | None:
    """Deja solo dígitos; si quedan menos de 7 no es un teléfono y se descarta."""
    if telefono is None:
        return None
    digitos = "".join(c for c in str(telefono) if c.isdigit())
    return digitos if len(digitos) >= 7 else None


def asegurar_cliente(db: Session, cliente_id: int | None, cliente_nombre: str | None,
                     telefono: str | None = None) -> int | None:
    """El id manda. Solo si no hay id pero sí nombre: busca y, si no existe, crea (sin commit)."""
    if cliente_id is not None or not cliente_nombre:
        return cliente_id
    if es_referencia_generica(cliente_nombre):
        raise ValueError(f"«{cliente_nombre}» no es el nombre de un cliente")
    cliente_nombre = limpiar_nombre_cliente(cliente_nombre)
    # Que sea un cliente NUEVO ya lo decidió el agente (buscó, preguntó) y lo confirmó quien reportó.
    # Aquí solo se reutiliza uno con EXACTAMENTE ese nombre (p. ej. un ítem anterior del mismo lote ya
    # lo creó); los «parecidos» no cuentan: "Diana Martinez" no es "Diana Núñez".
    exactos = [c for c in buscar_cliente(db, cliente_nombre)
               if normalizar_nombre(c.nombre) == normalizar_nombre(cliente_nombre)]
    if len(exactos) == 1:
        return exactos[0].id
    if len(exactos) > 1:
        raise ValueError(f"Hay varios clientes llamados '{cliente_nombre}'. Indica el id.")
    return crear_cliente(db, cliente_nombre, telefono=limpiar_telefono(telefono),
                         forzar_creacion=True, commit=False).id