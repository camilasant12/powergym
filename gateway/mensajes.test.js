import test from 'node:test'
import assert from 'node:assert/strict'
import {
  numeroDeJid, telefonoDelAutor, parseLidTelefonos, extraerTexto, citaDe, segundos, payloadMeta, textoDeRespuesta, textosExtra, reaccionDeRespuesta, esAudio, esImagen, payloadMedia, botEscuchaActivo,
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
  assert.equal(reaccionDeRespuesta({ reaccion: '🎧' }), '🎧')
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

test('esAudio reconoce audios y notas de voz, no texto', () => {
  assert.equal(esAudio({ audioMessage: { ptt: true } }), true)
  assert.equal(esAudio({ conversation: 'hola' }), false)
  assert.equal(esAudio(null), false)
})

test('esImagen reconoce fotos y no texto ni audios', () => {
  assert.equal(esImagen({ imageMessage: { caption: 'comprobante' } }), true)
  assert.equal(esImagen({ audioMessage: {} }), false)
  assert.equal(esImagen(null), false)
})

test('payloadMedia arma un mensaje de audio o imagen sin texto', () => {
  const a = payloadMedia({ telefono: '57300', timestamp: 5, id: 'A1', tipo: 'audio' }).entry[0].changes[0].value.messages[0]
  assert.equal(a.type, 'audio')
  assert.equal(a.text, undefined)
  const i = payloadMedia({ telefono: '57300', timestamp: 6, id: 'I1', tipo: 'image' }).entry[0].changes[0].value.messages[0]
  assert.equal(i.type, 'image')
  assert.deepEqual(i.image, {})
})

test('botEscuchaActivo: escucha por defecto y se apaga con 0/false/no/off', () => {
  assert.equal(botEscuchaActivo(undefined), true)
  assert.equal(botEscuchaActivo(''), true)
  assert.equal(botEscuchaActivo('1'), true)
  assert.equal(botEscuchaActivo('true'), true)
  for (const v of ['0', 'false', 'FALSE', 'no', 'off', ' Off ']) assert.equal(botEscuchaActivo(v), false, v)
})

test('parseLidTelefonos lee los pares id:teléfono y ignora los mal formados', () => {
  assert.deepEqual(parseLidTelefonos('136154775077049:573001112233, 999:573004445566 ,mal,:57,12:'),
    { '136154775077049': '573001112233', '999': '573004445566' })
  assert.deepEqual(parseLidTelefonos(undefined), {})
  assert.deepEqual(parseLidTelefonos(''), {})
})

test('telefonoDelAutor usa la tabla LID_TELEFONOS cuando WhatsApp solo manda el LID', () => {
  const key = { participant: '136154775077049@lid', participantAlt: undefined, participantUsername: 'nataliaag_1' }
  const tabla = { '136154775077049': '573001112233' }
  assert.equal(telefonoDelAutor(key, tabla), '573001112233')
  assert.equal(telefonoDelAutor(key, {}), null)          // sin tabla, sigue sin reenviarse
  assert.equal(telefonoDelAutor({ participant: '555@lid' }, tabla), null)   // otro LID que no está en la tabla
})

test('telefonoDelAutor prefiere el teléfono real de WhatsApp a la tabla', () => {
  const key = { participant: '136154775077049@lid', participantAlt: '573009998877@s.whatsapp.net' }
  assert.equal(telefonoDelAutor(key, { '136154775077049': '573001112233' }), '573009998877')
})
