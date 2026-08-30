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