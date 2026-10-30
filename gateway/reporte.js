// Cuándo toca enviar el reporte de fin de día. Funciones puras (se prueban en reporte.test.js).
// La hora se interpreta en hora de Colombia, no en la del servidor.

const ZONA = 'America/Bogota'

/** Fecha de hoy en Colombia: "2026-10-30". */
export function fechaBogota(ahora = new Date()) {
  return new Intl.DateTimeFormat('en-CA', { timeZone: ZONA }).format(ahora)
}

/** Minutos desde la medianoche en Colombia. */
export function minutosBogota(ahora = new Date()) {
  const partes = new Intl.DateTimeFormat('en-GB', {
    timeZone: ZONA, hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  }).formatToParts(ahora)
  const h = Number(partes.find((p) => p.type === 'hour').value)
  const m = Number(partes.find((p) => p.type === 'minute').value)
  return h * 60 + m
}

const DIAS = ['dom', 'lun', 'mar', 'mie', 'jue', 'vie', 'sab']

/** Día de la semana en Colombia: 0 = domingo ... 6 = sábado. */
export function diaSemanaBogota(ahora = new Date()) {
  const corto = new Intl.DateTimeFormat('en-US', { timeZone: ZONA, weekday: 'short' }).format(ahora)
  return ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'].indexOf(corto)
}

function expandirDias(spec) {
  const [desde, hasta] = spec.split('-').map((d) => DIAS.indexOf(d.trim()))
  if (spec.includes('-')) {
    if (desde < 0 || hasta < 0) return []
    const dias = []
    for (let i = desde; ; i = (i + 1) % 7) { dias.push(i); if (i === hasta) break }
    return dias
  }
  return desde >= 0 ? [desde] : []
}

/**
 * Hora de envío que corresponde a hoy según un horario como "lun-vie=11:00,sab=12:00,dom=off".
 * Una hora sola ("11:00") vale para todos los días. Un día que no aparece no tiene envío.
 * Si un día aparece dos veces, gana lo último.
 */
export function horaDeHoy(horario, ahora = new Date()) {
  const porDia = Array(7).fill(null)
  for (const parte of String(horario ?? '').split(',')) {
    const t = parte.trim().toLowerCase()
    if (!t) continue
    if (t.includes('=')) {
      const [dias, hora] = t.split('=')
      for (const i of expandirDias(dias.trim())) porDia[i] = hora.trim()
    } else {
      porDia.fill(t)
    }
  }
  return porDia[diaSemanaBogota(ahora)]
}

/** "21:30" -> 1290. Devuelve null si está vacío, "off" o no es una hora válida (reporte apagado). */
export function parseHora(texto) {
  const m = /^\s*(\d{1,2}):(\d{2})\s*$/.exec(texto ?? '')
  if (!m) return null
  const h = Number(m[1]), min = Number(m[2])
  return h < 24 && min < 60 ? h * 60 + min : null
}

/**
 * La fecha del envío a hacer ahora, o null si no toca.
 * Toca cuando ya pasó la hora de hoy y todavía no se hizo el de hoy. Con ventanaMin, solo hasta esos
 * minutos después de la hora (un recordatorio de las 11 no debe llegar a las 3 de la tarde si el
 * gateway estuvo apagado); sin ventana, hasta que termine el día.
 */
export function fechaDelReporte(ahora, horaTexto, ultimaFecha, ventanaMin = null) {
  const hora = parseHora(horaTexto)
  if (hora === null) return null
  const hoy = fechaBogota(ahora)
  if (ultimaFecha === hoy) return null
  const min = minutosBogota(ahora)
  if (min < hora) return null
  if (ventanaMin !== null && ventanaMin !== undefined && min > hora + ventanaMin) return null
  return hoy
}
