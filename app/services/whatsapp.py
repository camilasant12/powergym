import os

def obtener_numeros_autorizados() -> set[str]:
    numeros = os.getenv("WHATSAPP_ALLOWED_NUMBERS", "")

    return {
        numero.strip()
        for numero in numeros.split(",")
        if numero.strip()
    }

def numero_autorizado(numero: str) -> bool:
    return numero in obtener_numeros_autorizados()


def obtener_equipo() -> dict[str, str]:
    """
    Número -> nombre de quien reporta, desde WHATSAPP_EQUIPO en el .env:
        WHATSAPP_EQUIPO=573001111111:Guillén,573002222222:Betty,573003333333:Nana
    """
    equipo = {}
    for par in os.getenv("WHATSAPP_EQUIPO", "").split(","):
        if ":" in par:
            numero, nombre = par.split(":", 1)
            equipo[numero.strip()] = nombre.strip()
    return equipo


def nombre_del_equipo(telefono: str) -> str:
    """El nombre de quien envió el mensaje; si el número no está configurado, el número."""
    return obtener_equipo().get(telefono, telefono)