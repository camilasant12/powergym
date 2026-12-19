// Funciones puras (sin red ni WhatsApp) para poder probarlas con `npm test`.

/** Deja solo los dígitos del usuario de un JID: "573001112233@s.whatsapp.net" -> "573001112233". */
export function numeroDeJid(jid) {
  if (!jid) return null
  const usuario = String(jid).split('@')[0].split(':')[0]
  const digitos = usuario.replace(/\D/g, '')
  return digitos || null
}

/**
 * LID_TELEFONOS="136154775077049:573001112233,..." -> { '136154775077049': '573001112233' }.
 * Para quien tiene nombre de usuario en WhatsApp: en los grupos WhatsApp oculta su teléfono y solo manda un ID
 * interno ("...@lid"), así que el teléfono de esa persona se declara aquí. Pares mal formados se ignoran.
 */
export function parseLidTelefonos(valor) {
  const mapa = {}
  for (const par of String(valor ?? '').split(',')) {
    const [lid, telefono] = par.split(':').map((x) => (x ?? '').replace(/\D/g, ''))
    if (lid && telefono) mapa[lid] = telefono
  }
  return mapa
}

/**
 * Teléfono de quien escribió en un grupo.
 * En grupos, key.participant trae al autor. Si WhatsApp lo manda como LID
 * (identificador anónimo, "...@lid"), el teléfono real viene en key.participantAlt; si tampoco viene (la persona
 * tiene nombre de usuario y oculta su número), se busca el LID en `lidATelefono` (variable LID_TELEFONOS).
 * Devuelve null si no se puede saber el teléfono: en ese caso NO se reenvía.
 */
export function telefonoDelAutor(key, lidATelefono = {}) {
  const candidatos = [key?.participant, key?.participantAlt]
  for (const jid of candidatos) {
    if (jid && String(jid).endsWith('@s.whatsapp.net')) return numeroDeJid(jid)
  }
  for (const jid of candidatos) {
    if (jid && String(jid).endsWith('@lid')) {
      const telefono = lidATelefono[numeroDeJid(jid)]
      if (telefono) return telefono
    }
  }
  return null
}

/** Texto de un mensaje, o null si no es texto (imagen sin pie, audio, sticker, etc.). */
export function extraerTexto(contenido) {
  if (!contenido) return null
  const texto =
    contenido.conversation ??
    contenido.extendedTextMessage?.text ??
    null
  return texto && texto.trim() ? texto.trim() : null
}

/**
 * El mensaje que se está respondiendo (deslizar un mensaje en WhatsApp para contestarle):
 * { id, texto } o null. Si el citado no es de texto (imagen, etc.), texto queda null.
 */
export function citaDe(contenido) {
  const ctx = contenido?.extendedTextMessage?.contextInfo
  if (!ctx?.stanzaId) return null
  const q = ctx.quotedMessage
  const texto = q ? (q.conversation ?? q.extendedTextMessage?.text ?? null) : null
  return { id: ctx.stanzaId, texto: texto && texto.trim() ? texto.trim() : null }
}

/** Segundos desde epoch, venga como número, string o Long de protobuf. */
export function segundos(ts) {
  if (ts == null) return Math.floor(Date.now() / 1000)
  if (typeof ts === 'object' && typeof ts.toNumber === 'function') return ts.toNumber()
  return Number(ts)
}

/** Mismo formato que manda Meta, para no tocar el parser del webhook. */
export function payloadMeta({ telefono, texto, timestamp, id, cita = null }) {
  return {
    entry: [{
      changes: [{
        value: {
          messages: [{
            id,
            from: telefono,
            type: 'text',
            timestamp: String(timestamp),
            text: { body: texto },
            ...(cita ? { context: { id: cita.id, text: cita.texto } } : {}),
          }],
        },
      }],
    }],
  }
}

/** ¿Es un audio o nota de voz? (no se entiende todavía: solo se avisa) */
export function esAudio(contenido) {
  return Boolean(contenido?.audioMessage)
}

/** ¿Es una imagen (foto, captura, comprobante)? Tampoco se entiende todavía: se guarda y se avisa. */
export function esImagen(contenido) {
  return Boolean(contenido?.imageMessage)
}

/** Lo que se manda a la API cuando llega un audio o una imagen: sin texto, solo para que quede registrado. */
export function payloadMedia({ telefono, timestamp, id, tipo }) {
  return {
    entry: [{ changes: [{ value: { messages: [{
      id, from: telefono, type: tipo, timestamp: String(timestamp), [tipo]: {},
    }] } }] }],
  }
}

/** Texto que debe escribir el bot en el grupo, o null si no debe decir nada. */
export function textoDeRespuesta(respuestaApi) {
  const r = respuestaApi?.respuesta
  return typeof r === 'string' && r.trim() ? r.trim() : null
}

/** Mensajes que van DESPUÉS de la respuesta principal (p. ej. las dudas, aparte de la propuesta). */
export function textosExtra(respuestaApi) {
  const r = respuestaApi?.respuesta_extra
  return Array.isArray(r) ? r.filter((t) => typeof t === 'string' && t.trim()).map((t) => t.trim()) : []
}

// Reacción que la API pide poner al mensaje cuando no hay texto que escribir. Solo las conocidas.
const REACCIONES_VALIDAS = new Set(['✅', '❓', '🎧'])
export function reaccionDeRespuesta(respuestaApi) {
  const r = respuestaApi?.reaccion
  return typeof r === 'string' && REACCIONES_VALIDAS.has(r) ? r : null
}

/** BOT_ESCUCHA: ¿el gateway manda al bot los mensajes del grupo? Por defecto sí. "0", "false", "no" u "off" lo apagan
 *  (queda solo con los envíos automáticos: recordatorios y reporte del día). */
export function botEscuchaActivo(valor) {
  if (valor === undefined || valor === null) return true
  return !['0', 'false', 'no', 'off'].includes(String(valor).trim().toLowerCase())
}
