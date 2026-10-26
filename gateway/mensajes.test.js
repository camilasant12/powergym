import test from 'node:test'
import assert from 'node:assert/strict'
import {
  numeroDeJid, telefonoDelAutor, extraerTexto, segundos, payloadMeta, textoDeRespuesta,
} from './mensajes.js'

test('numeroDeJid limpia dispositivo y dominio', () => {
  assert.equal(numeroDeJid('573001112233@s.whatsapp.net'), '573001112233')
  assert.equal(numeroDeJid('573001112233:12@s.whatsapp.net'), '573001112233')
  assert.equal(numeroDeJid(undefined), null)
})

test('telefonoDelAutor usa participant si es un número', () => {
  assert.equal(telefonoDelAutor({ participant: '573001112233@s.whatsapp.net' }), '573001112233')
})

test('telefonoDelAutor cae a participantAlt cuando participant es LID', () => {
  const key = { participant: '99887766@lid', participantAlt: '573001112233@s.whatsapp.net' }
  assert.equal(telefonoDelAutor(key), '573001112233')
})

test('telefonoDelAutor devuelve null si solo hay LID (no se reenvía)', () => {
  assert.equal(telefonoDelAutor({ participant: '99887766@lid' }), null)
  assert.equal(telefonoDelAutor({}), null)
})

test('extraerTexto', () => {
  assert.equal(extraerTexto({ conversation: ' hola ' }), 'hola')
  assert.equal(extraerTexto({ extendedTextMessage: { text: 'Juan pagó 50' } }), 'Juan pagó 50')
  assert.equal(extraerTexto({ imageMessage: {} }), null)
  assert.equal(extraerTexto({ conversation: '   ' }), null)
})

test('segundos acepta número, string y Long', () => {
  assert.equal(segundos(1700000000), 1700000000)
  assert.equal(segundos('1700000000'), 1700000000)
  assert.equal(segundos({ toNumber: () => 1700000000 }), 1700000000)
})

test('payloadMeta tiene la forma que lee el webhook', () => {
  const p = payloadMeta({ telefono: '573001112233', texto: 'hola', timestamp: 1700000000, id: 'ABC' })
  const m = p.entry[0].changes[0].value.messages[0]
  assert.equal(m.from, '573001112233')
  assert.equal(m.type, 'text')
  assert.equal(m.timestamp, '1700000000')
  assert.equal(m.text.body, 'hola')
})

test('textoDeRespuesta solo habla si hay respuesta', () => {
  assert.equal(textoDeRespuesta({ respuesta: ' ok ' }), 'ok')
  assert.equal(textoDeRespuesta({ respuesta: '' }), null)
  assert.equal(textoDeRespuesta({ status: 'ignorado' }), null)
  assert.equal(textoDeRespuesta(null), null)
})
