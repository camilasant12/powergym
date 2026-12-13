import test from 'node:test'
import assert from 'node:assert/strict'
import { crearReceptor, tokenValido } from './transferencias.js'

const silencioso = { log() {}, error() {} }

function armar({ conectado = true, lectura = { respuesta: '💸 aviso', motivo: null }, falla = {} } = {}) {
  const enviados = []
  const procesados = new Set()
  const manejar = crearReceptor({
    token: 'secreto',
    leer: async () => { if (falla.leer) throw new Error('caído'); return lectura },
    enviar: async (t) => { if (falla.enviar) throw new Error('sin socket'); enviados.push(t) },
    estaConectado: () => conectado,
    yaProcesado: (id) => procesados.has(id),
    marcarProcesado: (id) => procesados.add(id),
    log: silencioso,
  })
  const pedir = (extra = {}) => manejar({
    metodo: 'POST', ruta: '/transferencia', token: 'secreto',
    cuerpo: JSON.stringify({ id: 'm1', texto: 'correo' }), ...extra,
  })
  return { pedir, enviados, procesados }
}

test('el token se compara completo y no acepta vacíos', () => {
  assert.equal(tokenValido('secreto', 'secreto'), true)
  assert.equal(tokenValido('secret', 'secreto'), false)
  assert.equal(tokenValido('secretoo', 'secreto'), false)
  assert.equal(tokenValido(undefined, 'secreto'), false)
  assert.equal(tokenValido('', ''), false)
})

test('sin token o con otro token: 401 y no se envía nada', async () => {
  const { pedir, enviados } = armar()
  assert.equal((await pedir({ token: undefined })).status, 401)
  assert.equal((await pedir({ token: 'otro' })).status, 401)
  assert.deepEqual(enviados, [])
})

test('otras rutas y métodos no hacen nada', async () => {
  const { pedir } = armar()
  assert.equal((await pedir({ ruta: '/' })).status, 404)
  assert.equal((await pedir({ metodo: 'GET' })).status, 405)
})

test('un cuerpo sin id o sin texto es 400', async () => {
  const { pedir, enviados } = armar()
  assert.equal((await pedir({ cuerpo: '{}' })).status, 400)
  assert.equal((await pedir({ cuerpo: 'no es json' })).status, 400)
  assert.equal((await pedir({ cuerpo: JSON.stringify({ id: 'x', texto: '  ' }) })).status, 400)
  assert.deepEqual(enviados, [])
})

test('un pago recibido se avisa al grupo una sola vez aunque el correo se repita', async () => {
  const { pedir, enviados } = armar()
  const r = await pedir()
  assert.deepEqual([r.status, r.body.enviado], [200, true])
  assert.deepEqual(enviados, ['💸 aviso'])
  const otra = await pedir()
  assert.deepEqual([otra.status, otra.body.enviado, otra.body.motivo], [200, false, 'ya procesado'])
  assert.equal(enviados.length, 1)
})

test('lo que el bot omite (otra cuenta, salida) responde 200 sin escribir y no se repite', async () => {
  const { pedir, enviados, procesados } = armar({ lectura: { respuesta: null, motivo: 'otra cuenta' } })
  const r = await pedir()
  assert.deepEqual([r.status, r.body.enviado, r.body.motivo], [200, false, 'otra cuenta'])
  assert.deepEqual(enviados, [])
  assert.equal(procesados.has('m1'), true)
})

test('sin conexión a WhatsApp: 503 para que el script reintente, sin marcar el correo', async () => {
  const { pedir, enviados, procesados } = armar({ conectado: false })
  assert.equal((await pedir()).status, 503)
  assert.deepEqual(enviados, [])
  assert.equal(procesados.has('m1'), false)
})

test('si el bot o el envío fallan: 502 y el correo queda para reintentar', async () => {
  for (const falla of [{ leer: true }, { enviar: true }]) {
    const { pedir, procesados } = armar({ falla })
    assert.equal((await pedir()).status, 502)
    assert.equal(procesados.has('m1'), false)
  }
})
