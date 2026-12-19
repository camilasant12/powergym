/**
 * Power Gym: avisa al grupo de WhatsApp cuando llega una transferencia a la cuenta del gimnasio.
 *
 * Este script va en el Gmail del gimnasio (script.google.com, con esa cuenta). Cada minuto revisa los correos
 * recibidos en las últimas 24 horas que dicen «recibiste un pago de» o «recibiste una transferencia», y cada uno nuevo se lo manda al gateway
 * (POST /transferencia). El gateway le pide al bot que lo lea y escribe el aviso en el grupo.
 *
 * Propiedades del script (Configuración del proyecto → Propiedades del script). NO se escriben en el código:
 *   GATEWAY_URL = https://powergym-gateway.fly.dev/transferencia
 *   TOKEN       = el mismo valor del secret TRANSFERENCIAS_TOKEN del gateway
 *   REMITENTES  = direcciones que pueden mandar estos correos, separadas por coma: la de Outlook desde la que se
 *                 reenvía y/o la del banco (alertasynotificaciones@ayn.notificacionesbancolombia.com).
 *                 Cualquier otro remitente se ignora: así nadie puede inventar una transferencia escribiendo al Gmail.
 *
 * Pasos de instalación: ver LEEME.md en esta misma carpeta.
 */
const MAX_POR_VUELTA = 30;
const HORAS_ATRAS = 24;
const MAX_IDS_GUARDADOS = 200;

function revisarTransferencias() {
  const props = PropertiesService.getScriptProperties();
  const url = props.getProperty('GATEWAY_URL');
  const token = props.getProperty('TOKEN');
  const permitidos = (props.getProperty('REMITENTES') || '').toLowerCase().split(',').map(function (s) { return s.trim(); }).filter(Boolean);
  if (!url || !token || permitidos.length === 0) {
    throw new Error('Faltan propiedades del script: GATEWAY_URL, TOKEN y REMITENTES.');
  }

  let procesados = [];
  try { procesados = JSON.parse(props.getProperty('PROCESADOS') || '[]'); } catch (e) { procesados = []; }
  const desde = new Date(Date.now() - HORAS_ATRAS * 3600 * 1000);

  const hilos = GmailApp.search('in:inbox newer_than:2d ("recibiste un pago de" OR "recibiste una transferencia")', 0, MAX_POR_VUELTA);
  hilos.forEach(function (hilo) {
    hilo.getMessages().forEach(function (mensaje) {
      const id = mensaje.getId();
      if (procesados.indexOf(id) !== -1) return;
      if (mensaje.isInTrash() || mensaje.getDate() < desde) return;
      if (permitidos.indexOf(direccionDe(mensaje.getFrom())) === -1) return;   // remitente no permitido: se ignora

      const respuesta = UrlFetchApp.fetch(url, {
        method: 'post',
        contentType: 'application/json',
        headers: { 'X-Token': token },
        payload: JSON.stringify({ id: id, texto: mensaje.getPlainBody().substring(0, 20000) }),
        muteHttpExceptions: true,
      });
      if (respuesta.getResponseCode() === 200) {
        procesados.push(id);
      } else {
        // 503 (el gateway sin conexión), 502 (el bot no respondió)…: se deja sin marcar y se reintenta al minuto
        console.warn('Transferencia ' + id + ': el gateway respondió ' + respuesta.getResponseCode() + ' ' + respuesta.getContentText());
      }
    });
  });
  props.setProperty('PROCESADOS', JSON.stringify(procesados.slice(-MAX_IDS_GUARDADOS)));
}

/** «Nombre <correo@dominio>» -> «correo@dominio» en minúsculas. */
function direccionDe(de) {
  const m = /<([^>]+)>/.exec(de || '');
  return (m ? m[1] : (de || '')).trim().toLowerCase();
}

/** Ejecútala UNA vez, a mano, para comprobar el token y la dirección: manda «hola» y no escribe nada en el grupo. */
function probarConexion() {
  const props = PropertiesService.getScriptProperties();
  const respuesta = UrlFetchApp.fetch(props.getProperty('GATEWAY_URL'), {
    method: 'post',
    contentType: 'application/json',
    headers: { 'X-Token': props.getProperty('TOKEN') },
    payload: JSON.stringify({ id: 'prueba-' + Date.now(), texto: 'hola' }),
    muteHttpExceptions: true,
  });
  // 200 {"ok":true,"enviado":false,"motivo":"no es un pago recibido"} = todo bien. 401 = token distinto. 503 = gateway sin WhatsApp.
  console.log(respuesta.getResponseCode() + ' ' + respuesta.getContentText());
}

/** Ejecútala UNA vez para que revisarTransferencias corra sola cada minuto. */
function instalarDisparador() {
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === 'revisarTransferencias') ScriptApp.deleteTrigger(t);
  });
  ScriptApp.newTrigger('revisarTransferencias').timeBased().everyMinutes(1).create();
}
