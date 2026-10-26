# Gateway de WhatsApp (grupo)

Conecta el grupo de WhatsApp de Power Gym con el webhook de FastAPI.

```
grupo de WhatsApp  <->  gateway (este servicio, Node)  <->  POST /webhook (FastAPI)
```

El gateway entra al grupo como un dispositivo vinculado (como WhatsApp Web) con un
**número exclusivo del bot**. Reenvía cada mensaje de texto al webhook con el mismo formato
que usa Meta, y si la API responde con `respuesta`, la escribe en el grupo.

> Usa una librería no oficial (Baileys). Va contra los términos de WhatsApp y el número
> puede bloquearse. Por eso: número exclusivo (nunca uno personal), poco volumen, y todo
> el estado vive en la base de datos, no en el gateway.

## Primera vez

Requiere Node 20 o más nuevo.

```bash
cd gateway
npm install
npm test                  # prueba las funciones puras

# 1) Modo descubrimiento (GROUP_JID vacío): vincula el número y descubre el grupo
npm start
#   - escanea el QR: WhatsApp del número del bot > Dispositivos vinculados > Vincular
#   - agrega ese número al grupo, escribe algo en el grupo
#   - el gateway imprime:  Grupo detectado: "Power Gym"  ->  GROUP_JID=1203...@g.us

# 2) Prueba sin riesgo: procesa todo pero NO escribe en el grupo
GROUP_JID=1203...@g.us DRY_RUN=1 npm start

# 3) En real
GROUP_JID=1203...@g.us npm start
```

La sesión queda en `gateway/auth/` (está en `.gitignore`; son credenciales, no la subas).
Si la sesión se cierra, borra esa carpeta y vuelve a escanear el QR.

## Variables

| Variable | Qué hace |
|---|---|
| `API_URL` | Webhook de FastAPI (por defecto `http://localhost:8000/webhook`) |
| `GROUP_JID` | Grupo a escuchar. Vacío = modo descubrimiento |
| `DRY_RUN` | `1` = no escribe en el grupo |
| `MAX_EDAD_MINUTOS` | Ignora mensajes más viejos que esto (por defecto 15) |
| `AUTH_DIR` | Carpeta de la sesión (por defecto `./auth`) |
| `LOG_LEVEL` | Nivel de logs de Baileys (por defecto `warn`) |

## Del lado de FastAPI

Define en el `.env` del backend los números del equipo, o el gateway reenviará mensajes de
cualquiera que esté en el grupo:

```
WHATSAPP_ALLOWED_NUMBERS=57300...,57301...,57302...
WHATSAPP_EQUIPO=57300...:Guillén,57301...:Betty,57302...:Nana
```

## Limitaciones actuales

- Solo texto. Imágenes y audio llegan en la Fase 5.
- La confirmación "sí/no" la da quien hizo el reporte (la acción pendiente va atada a su teléfono).
- Si WhatsApp entrega al autor solo como LID y no trae su teléfono, el mensaje no se reenvía
  (se avisa en consola).
