// Receptor de las notificaciones de transferencias de Bancolombia.
//
// Un script de Google (gateway/apps-script/transferencias.gs) revisa cada minuto el Gmail del gimnasio y manda cada
// correo nuevo a POST /transferencia. Aquí se comprueba el token, se le pide al bot que lo lea (el bot decide si es
// un pago recibido en la cuenta del gimnasio y redacta el aviso) y se escribe en el grupo. No registra nada.
//
// Si algo falla (sin conexión a WhatsApp, el bot no responde, el envío falla) se responde con un error y el script
// de Google lo reintenta al minuto siguiente: el correo no se marca como procesado hasta recibir un 200.
import crypto from 'node:crypto'
import http from 'node:http'

export function tokenValido(recibido, esperado) {
  if (!esperado || typeof recibido !== 'string') return false
  const a = Buffer.from(recibido)
  const b = Buffer.from(esperado)
  return a.length === b.length && crypto.timingSafeEqual(a, b)
}

/**
 * Devuelve manejar({ metodo, ruta, token, cuerpo }) -> { status, body }. Todo lo de fuera (el bot, WhatsApp, el
 * archivo de ids ya procesados) llega por parámetros, para poder probarlo sin red.
 */
export function crearReceptor({ token, leer, enviar, estaConectado, yaProcesado, marcarProcesado, log = console }) {
  return async function manejar({ metodo, ruta, token: recibido, cuerpo }) {
    if (ruta !== '/transferencia') return { status: 404, body: { ok: false } }
    if (metodo !== 'POST') return { status: 405, body: { ok: false } }
    if (!tokenValido(recibido, token)) return { status: 401, body: { ok: false } }

    let datos
    try { datos = typeof cuerpo === 'string' ? JSON.parse(cuerpo) : cuerpo } catch { datos = null }
    const id = datos?.id
    const texto = datos?.texto
    if (typeof id !== 'string' || !id || typeof texto !== 'string' || !texto.trim()) {
      return { status: 400, body: { ok: false, motivo: 'faltan id o texto' } }
    }

    if (yaProcesado(id)) return { status: 200, body: { ok: true, enviado: false, motivo: 'ya procesado' } }
    if (!estaConectado()) return { status: 503, body: { ok: false, motivo: 'el gateway no está conectado a WhatsApp' } }

    let lectura
    try {
      lectura = await leer(texto)
    } catch (err) {
      log.error(`Transferencia ${id}: el bot no respondió (${err.message})`)
      return { status: 502, body: { ok: false, motivo: 'el bot no respondió' } }
    }
    if (!lectura?.respuesta) {
      log.log(`Transferencia ${id}: omitida (${lectura?.motivo ?? 'sin motivo'})`)
      marcarProcesado(id)
      return { status: 200, body: { ok: true, enviado: false, motivo: lectura?.motivo ?? null } }
    }
    try {
      await enviar(lectura.respuesta)
    } catch (err) {
      log.error(`Transferencia ${id}: no pude escribir en el grupo (${err.message})`)
      return { status: 502, body: { ok: false, motivo: 'no pude escribir en el grupo' } }
    }
    marcarProcesado(id)
    log.log(`Transferencia ${id}: avisada al grupo`)
    return { status: 200, body: { ok: true, enviado: true } }
  }
}

const MAX_CUERPO = 64 * 1024

export function iniciarServidor({ manejar, puerto, log = console }) {
  const servidor = http.createServer((req, res) => {
    const partes = []
    let tamano = 0
    req.on('data', (c) => {
      tamano += c.length
      if (tamano > MAX_CUERPO) { res.writeHead(413).end(); req.destroy(); return }
      partes.push(c)
    })
    req.on('end', async () => {
      if (res.writableEnded) return
      let resultado
      try {
        resultado = await manejar({
          metodo: req.method, ruta: (req.url ?? '').split('?')[0],
          token: req.headers['x-token'], cuerpo: Buffer.concat(partes).toString('utf8'),
        })
      } catch (err) {
        log.error('Error en /transferencia:', err.message)
        resultado = { status: 500, body: { ok: false } }
      }
      res.writeHead(resultado.status, { 'content-type': 'application/json' })
      res.end(JSON.stringify(resultado.body))
    })
  })
  servidor.listen(puerto, '0.0.0.0', () => log.log(`Receptor de transferencias escuchando en el puerto ${puerto}`))
  return servidor
}
