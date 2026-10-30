import test from 'node:test'
import assert from 'node:assert/strict'
import {
  numeroDeJid, telefonoDelAutor, extraerTexto, citaDe, segundos, payloadMeta, textoDeRespuesta, textosExtra, reaccionDeRespuesta,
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

test('reaccionDeRespuesta solo acepta las reacciones conocidas', () => {
  assert.equal(reaccionDeRespuesta({ reaccion: '✅' }), '✅')
  assert.equal(reaccionDeRespuesta({ reaccion: '❓' }), '❓')
  assert.equal(reaccionDeRespuesta({ reaccion: '💥' }), null)
  assert.equal(reaccionDeRespuesta({ reaccion: null }), null)
  assert.equal(reaccionDeRespuesta(undefined), null)
})

test('citaDe devuelve el mensaje que se está respondiendo', () => {
  const contenido = { extendedTextMessage: { text: 'Son clientes nuevas', contextInfo: {
    stanzaId: 'XYZ', quotedMessage: { conversation: '13 de octubre\n- Jessica' } } } }
  assert.deepEqual(citaDe(contenido), { id: 'XYZ', texto: '13 de octubre\n- Jessica' })
})

test('citaDe: sin cita es null y una cita que no es texto trae texto null', () => {
  assert.equal(citaDe({ conversation: 'hola' }), null)
  assert.equal(citaDe(null), null)
  const imagen = { extendedTextMessage: { text: 'x', contextInfo: { stanzaId: 'I', quotedMessage: { imageMessage: {} } } } }
  assert.deepEqual(citaDe(imagen), { id: 'I', texto: null })
})

test('payloadMeta agrega context solo si hay cita', () => {
  const base = { telefono: '57300', texto: 'hola', timestamp: 1, id: 'A' }
  assert.equal(payloadMeta(base).entry[0].changes[0].value.messages[0].context, undefined)
  const m = payloadMeta({ ...base, cita: { id: 'Q', texto: 'citado' } }).entry[0].changes[0].value.messages[0]
  assert.deepEqual(m.context, { id: 'Q', text: 'citado' })
})

test('textosExtra devuelve los mensajes que van después de la respuesta', () => {
  assert.deepEqual(textosExtra({ respuesta_extra: ['❓ D14: ¿...?', '  ', 5] }), ['❓ D14: ¿...?'])
  assert.deepEqual(textosExtra({}), [])
  assert.deepEqual(textosExtra(null), [])
})
