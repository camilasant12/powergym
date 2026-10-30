import test from 'node:test'
import assert from 'node:assert/strict'
import { crearAgrupador, esMensajeDeControl } from './agrupar.js'

function armar(esperaMs = 5000) {
  const enviados = []
  const timers = []
  const agrupador = crearAgrupador({
    esperaMs,
    enviar: (i) => enviados.push(i),
    setTimer: (fn) => { timers.push(fn); return timers.length },
    clearTimer: (id) => { if (id) timers[id - 1] = null },
  })
  const dispara = () => timers.forEach((fn, i) => { if (fn) { timers[i] = null; fn() } })
  return { agrupador, enviados, dispara }
}
const msg = (telefono, texto, id, extra = {}) => ({ telefono, texto, id, timestamp: 100 + Number(id), cita: null, msg: { id }, ...extra })

test('mensajes de control: respuestas cortas, D<n>, anular y pago P', () => {
  for (const t of ['sí', 'No', 'cliente nuevo', 'D12 50 mil mensualidad', 'anular P45', 'pago P85', 'Alguien nuevo']) {
    assert.equal(esMensajeDeControl(t), true, t)
  }
  for (const t of ['Galindo debe $6900 total', 'Diana Núñez efectivo mensualidad', 'Haider Marín abono 20.000', 'Venus Páez rojas']) {
    assert.equal(esMensajeDeControl(t), false, t)
  }
})

test('tres reportes seguidos salen juntos, en un solo envío, al vencer la espera', () => {
  const { agrupador, enviados, dispara } = armar()
  agrupador.agregar(msg('573001', 'Juan David Ortega pagó mensualidad $50,000', '1'))
  agrupador.agregar(msg('573001', 'Haider Marín abono $20.000 efectivo', '2'))
  agrupador.agregar(msg('573001', 'Galindo debe $6900 total', '3'))
  assert.equal(enviados.length, 0)
  dispara()
  assert.equal(enviados.length, 1)
  assert.equal(enviados[0].texto, 'Juan David Ortega pagó mensualidad $50,000\nHaider Marín abono $20.000 efectivo\nGalindo debe $6900 total')
  assert.equal(enviados[0].id, '1')
  assert.equal(enviados[0].msg.id, '3')
  assert.equal(enviados[0].juntados, 3)
})

test('un mensaje solo sale tal cual', () => {
  const { agrupador, enviados, dispara } = armar()
  const m = msg('573001', 'Galindo debe $6900 total', '1')
  agrupador.agregar(m)
  dispara()
  assert.deepEqual(enviados, [m])
})

test('personas distintas no se mezclan', () => {
  const { agrupador, enviados, dispara } = armar()
  agrupador.agregar(msg('573001', 'Galindo debe $6900 total', '1'))
  agrupador.agregar(msg('573002', 'Haider Marín abono $20.000 efectivo', '2'))
  dispara()
  assert.equal(enviados.length, 2)
  assert.deepEqual(enviados.map((e) => e.telefono).sort(), ['573001', '573002'])
})

test('un «sí» suelta lo acumulado y sale de inmediato, en ese orden', () => {
  const { agrupador, enviados } = armar()
  agrupador.agregar(msg('573001', 'Galindo debe $6900 total', '1'))
  agrupador.agregar(msg('573001', 'sí', '2'))
  assert.deepEqual(enviados.map((e) => e.texto), ['Galindo debe $6900 total', 'sí'])
})

test('un mensaje con cita no se junta: suelta lo acumulado y sale solo', () => {
  const { agrupador, enviados } = armar()
  agrupador.agregar(msg('573001', 'Galindo debe $6900 total', '1'))
  agrupador.agregar(msg('573001', 'Haider Marín es nuevo y abonó 20.000', '2', { cita: { id: 'Q', texto: 'D13 ...' } }))
  assert.equal(enviados.length, 2)
  assert.equal(enviados[1].cita.id, 'Q')
})

test('con espera 0 todo sale al instante', () => {
  const { agrupador, enviados } = armar(0)
  agrupador.agregar(msg('573001', 'Galindo debe $6900 total', '1'))
  agrupador.agregar(msg('573001', 'Haider Marín abono $20.000 efectivo', '2'))
  assert.equal(enviados.length, 2)
})

test('vaciarTodo envía lo pendiente', () => {
  const { agrupador, enviados } = armar()
  agrupador.agregar(msg('573001', 'Galindo debe $6900 total', '1'))
  agrupador.vaciarTodo()
  assert.equal(enviados.length, 1)
})
