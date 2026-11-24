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
| `AGRUPAR_SEGUNDOS` | Segundos que espera antes de mandar a la API para juntar los mensajes seguidos de una misma persona en uno solo (una sola llamada a la IA). Por defecto `5`; `0` lo apaga. «sí», «no», `D12 …`, `anular P45`, respuestas de 1-2 palabras y las respuestas con cita no esperan ni se juntan |
| `RECORDATORIO_MANANA_HORA` | Horario del mensaje «Por favor, envía el reporte de la mañana.» (jornada 5-9 am). Por defecto `lun-vie=11:00,sab=12:00` (domingo no abre, no se envía). Formato: `días=hora` separados por coma, días `lun mar mie jue vie sab dom` o rangos `lun-vie`; `dom=off` o dejar el día fuera lo apaga; una hora sola (`11:00`) vale para todos los días |
| `RECORDATORIO_NOCHE_HORA` | Igual para «…de la noche.» (jornada 5-9 pm). Por defecto `lun-sab=21:00` |
| `VENCIMIENTOS_HORA` | Horario del aviso de membresías que vencen HOY (mensaje aparte del reporte). Por defecto `lun-vie=05:00,sab=08:00`. Si no vence ninguna, el mensaje dice «Hoy no se le vence a nadie». `off` lo apaga |
| `REPORTE_HORA` | Horario del reporte general del día. Por defecto `lun-vie=23:00,sab=14:00`. Si ese día no se registró nada, NO se envía. `off` lo apaga |
| `VENTANA_RECORDATORIO_MINUTOS` | Si el gateway estaba apagado, un recordatorio solo sale hasta estos minutos después de su hora (por defecto 60) |
| `REPORTE_URL` | De dónde pide el reporte (por defecto, la misma API: `/reportes/mensaje-del-dia`). La fecha del último envío de cada mensaje queda en `AUTH_DIR/ultimos_envios.json` |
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
