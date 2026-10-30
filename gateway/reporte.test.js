import test from 'node:test'
import assert from 'node:assert/strict'
import { fechaBogota, minutosBogota, parseHora, fechaDelReporte } from './reporte.js'

// Colombia es UTC-5 todo el año
const utc = (iso) => new Date(iso)

test('fechaBogota y minutosBogota usan la hora de Colombia', () => {
  const t = utc('2026-10-31T02:30:00Z')           // 21:30 del 30 en Colombia
  assert.equal(fechaBogota(t), '2026-10-30')
  assert.equal(minutosBogota(t), 21 * 60 + 30)
})

test('parseHora', () => {
  assert.equal(parseHora('21:00'), 1260)
  assert.equal(parseHora(' 9:05 '), 545)
  for (const malo of ['', 'off', undefined, '25:00', '21:60', '21']) assert.equal(parseHora(malo), null)
})

test('antes de la hora no toca', () => {
  assert.equal(fechaDelReporte(utc('2026-10-31T01:59:00Z'), '21:00', null), null)   // 20:59
})

test('pasada la hora toca, con la fecha de hoy en Colombia', () => {
  assert.equal(fechaDelReporte(utc('2026-10-31T02:00:00Z'), '21:00', null), '2026-10-30')
  assert.equal(fechaDelReporte(utc('2026-10-31T03:30:00Z'), '21:00', '2026-10-29'), '2026-10-30')
})

test('si ya se envió hoy no se repite', () => {
  assert.equal(fechaDelReporte(utc('2026-10-31T03:00:00Z'), '21:00', '2026-10-30'), null)
})

test('al día siguiente, antes de la hora, no toca aunque el servidor esté ya en otro día UTC', () => {
  assert.equal(fechaDelReporte(utc('2026-10-31T12:00:00Z'), '21:00', '2026-10-30'), null)   // 07:00 del 31
})

test('apagado', () => {
  assert.equal(fechaDelReporte(utc('2026-10-31T05:00:00Z'), 'off', null), null)
})

test('con ventana, un recordatorio atrasado ya no se manda', () => {
  assert.equal(fechaDelReporte(utc('2026-10-30T16:30:00Z'), '11:00', null, 60), '2026-10-30')   // 11:30
  assert.equal(fechaDelReporte(utc('2026-10-30T20:00:00Z'), '11:00', null, 60), null)           // 15:00
})

test('sin ventana el reporte del día sale hasta el final del día', () => {
  assert.equal(fechaDelReporte(utc('2026-10-31T04:30:00Z'), '22:00', null), '2026-10-30')       // 23:30
})

import { horaDeHoy, diaSemanaBogota } from './reporte.js'

const HORARIO = 'lun-vie=11:00,sab=12:00'
test('diaSemanaBogota', () => {
  assert.equal(diaSemanaBogota(utc('2026-10-31T02:00:00Z')), 5)   // viernes 30 a las 21:00 en Colombia
  assert.equal(diaSemanaBogota(utc('2026-11-01T15:00:00Z')), 0)   // domingo 1
})

test('horario por día: entre semana 11:00, sábado 12:00, domingo nada', () => {
  assert.equal(horaDeHoy(HORARIO, utc('2026-10-28T16:00:00Z')), '11:00')   // miércoles
  assert.equal(horaDeHoy(HORARIO, utc('2026-10-31T16:00:00Z')), '12:00')   // sábado
  assert.equal(horaDeHoy(HORARIO, utc('2026-11-01T16:00:00Z')), null)      // domingo
})

test('una hora sola vale para todos los días; off apaga; lo último gana', () => {
  assert.equal(horaDeHoy('11:00', utc('2026-11-01T16:00:00Z')), '11:00')
  assert.equal(horaDeHoy('lun-sab=22:00,dom=off', utc('2026-11-01T16:00:00Z')), 'off')
  assert.equal(horaDeHoy('lun-vie=11:00,mar=12:00', utc('2026-10-27T16:00:00Z')), '12:00')
  assert.equal(horaDeHoy(undefined, utc('2026-10-28T16:00:00Z')), null)
})

test('el domingo no toca ningún envío aunque ya pasara la hora', () => {
  const domingo = utc('2026-11-01T23:00:00Z')   // 18:00 del domingo
  assert.equal(fechaDelReporte(domingo, horaDeHoy(HORARIO, domingo), null), null)
})

test('el sábado a las 11:30 aún no toca; a las 12:05 sí', () => {
  assert.equal(fechaDelReporte(utc('2026-10-31T16:30:00Z'), horaDeHoy(HORARIO, utc('2026-10-31T16:30:00Z')), null, 60), null)
  const t = utc('2026-10-31T17:05:00Z')
  assert.equal(fechaDelReporte(t, horaDeHoy(HORARIO, t), null, 60), '2026-10-31')
})
