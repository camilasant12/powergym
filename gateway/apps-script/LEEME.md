# Aviso de transferencias de Bancolombia al grupo (fase 1)

Cómo funciona: Outlook reenvía (o el banco manda directo) las alertas «recibiste un pago de…» al Gmail del gimnasio →
un script de Google las revisa cada minuto y se las manda al gateway → el bot las lee con reglas (sin modelo) →
el gateway escribe en el grupo: «💸 Llegó una transferencia de … por … ¿A qué corresponde?». **No registra nada.**

## 1. Configurar los secrets en Fly (una sola vez)

```
# la cuenta del gimnasio: SOLO sus 4 últimos dígitos (las alertas de otra cuenta se ignoran)
fly secrets set CUENTA_GIMNASIO=3560 -a powergym-bot

# un token largo inventado: lo mismo se pega luego en el script de Google
fly secrets set TRANSFERENCIAS_TOKEN=$(openssl rand -hex 24) -a powergym-gateway
fly secrets list -a powergym-gateway      # solo para ver que quedó; el valor no se muestra
```
Para ver el valor del token necesitas haberlo generado antes: corre `openssl rand -hex 24`, copia el resultado y úsalo
en los dos lados (en el comando de arriba, en vez de `$(...)`, y en el script de Google).

## 2. Desplegar (primero el bot, luego el gateway)

```
fly deploy --config fly.bot.toml --app powergym-bot --ha=false
cd gateway && fly deploy
```
El gateway ahora abre un puerto público solo para esto. Si `fly ips list -a powergym-gateway` sale vacío:
```
fly ips allocate-v6 -a powergym-gateway
fly ips allocate-v4 --shared -a powergym-gateway
```
Prueba (debe responder `{"ok":false}` con 401, eso significa que el servidor está vivo y pide token):
```
curl -i -X POST https://powergym-gateway.fly.dev/transferencia
```

## 3. El script de Google (con la cuenta powergym.ag15@gmail.com)

1. Entra a https://script.google.com con el Gmail del gimnasio → **Nuevo proyecto**.
2. Borra lo que trae y pega todo `transferencias.gs`. Guarda.
3. **Configuración del proyecto (engranaje) → Propiedades del script → Agregar propiedad**, tres veces:
   - `GATEWAY_URL` = `https://powergym-gateway.fly.dev/transferencia`
   - `TOKEN` = el token del paso 1
   - `REMITENTES` = la dirección de Outlook desde la que reenvías y la del banco, separadas por coma
4. En el editor elige la función `probarConexion` → **Ejecutar** (acepta los permisos). En el registro debe salir
   `200 {"ok":true,"enviado":false,"motivo":"no es un pago recibido"}`. Si sale 401, el token no coincide.
5. Elige `instalarDisparador` → **Ejecutar**. Desde ahí revisa el Gmail cada minuto.

## 4. Probar de verdad

Lo más limpio: una transferencia real de $5.000 a la cuenta del gimnasio, con el reenvío ya activo. Debe aparecer el aviso en el
grupo en 1–2 minutos. Los correos de más de 12 horas se ignoran a propósito (para que un reenvío viejo no se publique como nuevo).

## Qué se avisa y qué no

- Se avisa: «recibiste un pago de NOMBRE por $… en tu cuenta *<CUENTA_GIMNASIO>…» de hace menos de 12 horas.
- No se avisa: «transferiste $…», alertas «desde tu cuenta *…», otra cuenta, correos de remitentes no permitidos, y repetidos.
- El aviso nunca incluye la llave ni el número de cuenta.

## Si algo falla

- `fly logs -a powergym-gateway` muestra «Transferencia <id>: avisada al grupo» u «omitida (motivo)».
- 503 en el registro del script: el gateway está sin conexión a WhatsApp; el script reintenta solo cada minuto.
- Para dejar de recibir avisos: en el script, ejecutar de nuevo y borrar el disparador (Disparadores → eliminar) o quitar el secret `TRANSFERENCIAS_TOKEN` del gateway.
