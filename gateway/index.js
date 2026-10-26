// Puente WhatsApp (grupo) <-> webhook de FastAPI.
//
// Qué hace:
//   1. Se conecta a WhatsApp como un dispositivo vinculado (como WhatsApp Web).
//   2. Escucha SOLO el grupo GROUP_JID.
//   3. Cada mensaje de texto del grupo se manda a POST API_URL con el mismo formato
//      que usa Meta, así el webhook existente no necesita saber de dónde viene.
//   4. Si la respuesta de la API trae "respuesta", la escribe en el grupo.
//
// Modo descubrimiento: sin GROUP_JID solo imprime los grupos que ve y no reenvía nada.
// Modo DRY_RUN=1: procesa todo pero NO escribe en el grupo (solo imprime lo que diría).

import makeWASocket, {
  useMultiFileAuthState,
  DisconnectReason,
  fetchLatestBaileysVersion,
  extractMessageContent,
  isJidGroup,
  Browsers,
} from '@whiskeysockets/baileys'
import pino from 'pino'
import qrcode from 'qrcode-terminal'
import {
  telefonoDelAutor, extraerTexto, segundos, payloadMeta, textoDeRespuesta,
} from './mensajes.js'

const API_URL = process.env.API_URL ?? 'http://localhost:8000/webhook'
const GROUP_JID = process.env.GROUP_JID ?? ''
const AUTH_DIR = process.env.AUTH_DIR ?? './auth'
const DRY_RUN = process.env.DRY_RUN === '1'
const MAX_EDAD_SEG = Number(process.env.MAX_EDAD_MINUTOS ?? 15) * 60
const logger = pino({ level: process.env.LOG_LEVEL ?? 'warn' })

const vistos = new Set()          // ids ya procesados (WhatsApp a veces re-entrega)
const gruposAvisados = new Set()  // para el modo descubrimiento
let cola = Promise.resolve()      // un mensaje a la vez, en orden

const pausa = (ms) => new Promise((r) => setTimeout(r, ms))
const enCola = (fn) => {
  cola = cola.then(fn).catch((err) => console.error('Error procesando mensaje:', err))
}

function recordar(id) {
  vistos.add(id)
  if (vistos.size > 2000) vistos.delete(vistos.values().next().value)
}

async function llamarApi(payload) {
  const res = await fetch(API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    signal: AbortSignal.timeout(90_000), // el agente puede tardar varios turnos
  })
  if (!res.ok) throw new Error(`La API respondió ${res.status}`)
  return res.json()
}

async function responder(sock, msg, texto) {
  if (DRY_RUN) {
    console.log(`[DRY_RUN] diría en el grupo:\n${texto}\n`)
    return
  }
  // Un poco de "escribiendo..." antes de contestar: se ve natural y no manda ráfagas.
  await sock.sendPresenceUpdate('composing', GROUP_JID)
  await pausa(1500 + Math.min(texto.length * 15, 2500))
  await sock.sendMessage(GROUP_JID, { text: texto }, { quoted: msg })
  await sock.sendPresenceUpdate('paused', GROUP_JID)
}

async function procesar(sock, msg) {
  const texto = extraerTexto(extractMessageContent(msg.message))
  if (!texto) return // imagen, audio, sticker...: Fase 5

  const telefono = telefonoDelAutor(msg.key)
  if (!telefono) {
    console.warn('No pude saber el teléfono del autor, no reenvío:', msg.key)
    return
  }

  const timestamp = segundos(msg.messageTimestamp)
  if (Date.now() / 1000 - timestamp > MAX_EDAD_SEG) {
    console.log(`Mensaje viejo ignorado (${new Date(timestamp * 1000).toISOString()})`)
    return
  }

  console.log(`[${telefono}] ${texto}`)
  const respuestaApi = await llamarApi(
    payloadMeta({ telefono, texto, timestamp, id: msg.key.id }),
  )
  const respuesta = textoDeRespuesta(respuestaApi)
  console.log(`  -> ${respuestaApi?.status ?? '?'}${respuesta ? '' : ' (sin respuesta)'}`)
  if (respuesta) await responder(sock, msg, respuesta)
}

async function manejarMensajes(sock, { messages, type }) {
  if (type !== 'notify') return
  for (const msg of messages) {
    if (!msg.message || msg.key.fromMe) continue
    const jid = msg.key.remoteJid
    if (!isJidGroup(jid)) continue

    if (!GROUP_JID) {
      if (!gruposAvisados.has(jid)) {
        gruposAvisados.add(jid)
        let nombre = '(sin nombre)'
        try { nombre = (await sock.groupMetadata(jid)).subject } catch {}
        console.log(`Grupo detectado: "${nombre}"  ->  GROUP_JID=${jid}`)
      }
      continue
    }
    if (jid !== GROUP_JID) continue
    if (vistos.has(msg.key.id)) continue
    recordar(msg.key.id)
    enCola(() => procesar(sock, msg))
  }
}

async function iniciar() {
  const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR)
  const { version } = await fetchLatestBaileysVersion()
  const sock = makeWASocket({
    version,
    auth: state,
    logger,
    browser: Browsers.ubuntu('Power Gym'),
    markOnlineOnConnect: false, // no aparecer "en línea" todo el día
    syncFullHistory: false,
  })

  sock.ev.on('creds.update', saveCreds)
  sock.ev.on('messages.upsert', (m) => manejarMensajes(sock, m))

  sock.ev.on('connection.update', ({ connection, lastDisconnect, qr }) => {
    if (qr) {
      console.log('\nEscanea este QR desde WhatsApp > Dispositivos vinculados (con el número del bot):\n')
      qrcode.generate(qr, { small: true })
    }
    if (connection === 'open') {
      console.log(GROUP_JID
        ? `Conectado. Escuchando el grupo ${GROUP_JID}${DRY_RUN ? ' (DRY_RUN: no escribe)' : ''}`
        : 'Conectado en modo descubrimiento: escribe algo en el grupo para ver su GROUP_JID')
    }
    if (connection === 'close') {
      const codigo = lastDisconnect?.error?.output?.statusCode
      if (codigo === DisconnectReason.loggedOut) {
        console.error('La sesión se cerró (el número desvinculó el dispositivo o fue bloqueado). ' +
          `Borra la carpeta ${AUTH_DIR} y vuelve a escanear el QR.`)
        process.exit(1)
      }
      console.warn(`Conexión cerrada (${codigo ?? 'sin código'}), reconectando en 3 s...`)
      setTimeout(iniciar, 3000)
    }
  })
}

iniciar()
