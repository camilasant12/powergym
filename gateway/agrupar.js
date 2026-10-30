// Junta los mensajes que una misma persona manda seguidos (3 reportes en 5 segundos) en UNO solo,
// para que el backend haga una sola llamada a la IA y proponga todo de una vez.
// Funciones puras + un temporizador inyectable, para probarlas con `npm test` sin esperar.

/**
 * Mensajes que NO se juntan ni se esperan: palabras sueltas de control o respuestas muy cortas
 * ("sí", "no", "cliente nuevo"), "D12 ...", "anular P45", "pago P85". Juntar un «sí» con un
 * reporte lo dañaría, así que estos salen al instante (y antes sueltan lo que haya acumulado).
 */
export function esMensajeDeControl(texto) {
  const t = String(texto ?? '').trim()
  if (/^d\d+\b/i.test(t)) return true
  if (/^(anular|pago)\s+p\d+/i.test(t)) return true
  const palabras = t.split(/\s+/).filter(Boolean)
  return palabras.length <= 2 && !/\d/.test(t)
}

function juntar(items) {
  if (items.length === 1) return items[0]
  const primero = items[0]
  const ultimo = items[items.length - 1]
  return {
    ...ultimo,                               // se responde al último mensaje
    id: primero.id,                          // el backend deduplica por este id
    timestamp: primero.timestamp,
    texto: items.map((i) => i.texto).join('\n'),
    cita: null,
    juntados: items.length,
  }
}

/**
 * item = { telefono, texto, cita, id, timestamp, msg }
 * esperaMs <= 0 apaga el agrupado. Un mensaje con cita (respuesta a otro mensaje) tampoco se junta.
 */
export function crearAgrupador({ esperaMs, enviar, setTimer = setTimeout, clearTimer = clearTimeout }) {
  const buffers = new Map() // telefono -> { items, timer }

  function vaciar(telefono) {
    const b = buffers.get(telefono)
    if (!b) return
    clearTimer(b.timer)
    buffers.delete(telefono)
    enviar(juntar(b.items))
  }

  function agregar(item) {
    if (esperaMs <= 0 || item.cita || esMensajeDeControl(item.texto)) {
      vaciar(item.telefono)
      enviar(item)
      return
    }
    const b = buffers.get(item.telefono) ?? { items: [], timer: null }
    clearTimer(b.timer)
    b.items.push(item)
    b.timer = setTimer(() => vaciar(item.telefono), esperaMs)
    buffers.set(item.telefono, b)
  }

  function vaciarTodo() {
    for (const telefono of [...buffers.keys()]) vaciar(telefono)
  }

  return { agregar, vaciarTodo }
}
