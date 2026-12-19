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
  fetchLatestWaWebVersion,
  extractMessageContent,
  isJidGroup,
  Browsers,
} from '@whiskeysockets/baileys'
import fs from 'node:fs'
import path from 'node:path'
import pino from 'pino'
import qrcode from 'qrcode-terminal'
import {
  telefonoDelAutor, parseLidTelefonos, extraerTexto, citaDe, segundos, payloadMeta, textoDeRespuesta, textosExtra, reaccionDeRespuesta, esAudio, esImagen, payloadMedia, botEscuchaActivo,
} from './mensajes.js'
import { fechaDelReporte, horaDeHoy } from './reporte.js'
import { crearAgrupador } from './agrupar.js'
import { crearReceptor, iniciarServidor } from './transferencias.js'

const API_URL = process.env.API_URL ?? 'http://localhost:8000/webhook'
const GROUP_JID = process.env.GROUP_JID ?? ''
const AUTH_DIR = process.env.AUTH_DIR ?? './auth'
const DRY_RUN = process.env.DRY_RUN === '1'
// BOT_ESCUCHA=0: solo envíos automáticos; los mensajes del grupo NO se leen ni se mandan al bot (ver botEscuchaActivo).
const BOT_ESCUCHA = botEscuchaActivo(process.env.BOT_ESCUCHA)
// Quien tiene nombre de usuario en WhatsApp llega sin teléfono (solo un ID "@lid"): LID_TELEFONOS=<id>:<teléfono>,...
const LID_TELEFONOS = parseLidTelefonos(process.env.LID_TELEFONOS)
// Mensajes seguidos de una misma persona (3 reportes en pocos segundos) se juntan y se mandan como uno:
// una sola llamada a la IA. AGRUPAR_SEGUNDOS=0 lo apaga. «sí», «no», D<n> y las respuestas con cita no esperan.
const AGRUPAR_MS = Number(process.env.AGRUPAR_SEGUNDOS ?? 5) * 1000
const MAX_EDAD_SEG = Number(process.env.MAX_EDAD_MINUTOS ?? 15) * 60
// Envíos automáticos al grupo (hora de Colombia; poner la hora en "off" apaga ese envío):
//   - recordatorio de la mañana: pide el reporte de la jornada 5-9 am
//   - recordatorio de la noche:  pide el reporte de la jornada 5-9 pm
//   - vencimientos: aviso aparte con las membresías que vencen HOY; si no vence ninguna, dice que nadie vence hoy
//   - reporte del día: la API lo redacta; si no se registró nada, NO se manda (quedan los recordatorios)
// Transferencias: con TRANSFERENCIAS_TOKEN definido, el gateway recibe en POST /transferencia (puerto PORT, 8080) los
// correos de Bancolombia que le manda el script de Google (apps-script/transferencias.gs). El bot los lee y el gateway
// escribe en el grupo «Llegó una transferencia de … por … (fecha y hora)». Sin el token no se abre ningún puerto.
// Cada hora es un horario por día: "lun-vie=11:00,sab=12:00,dom=off" (o solo "11:00" para todos los días).
// Los días que no aparecen no tienen envío: el domingo el gimnasio no abre.
const REPORTE_URL = process.env.REPORTE_URL ?? API_URL.replace(/\/webhook\/?$/, '') + '/reportes/mensaje-del-dia'
const VENCIMIENTOS_URL = process.env.VENCIMIENTOS_URL ?? API_URL.replace(/\/webhook\/?$/, '') + '/reportes/vencimientos'
const VENTANA_RECORDATORIO_MIN = Number(process.env.VENTANA_RECORDATORIO_MINUTOS ?? 60)
const ENVIOS = [
  {
    id: 'manana', horario: process.env.RECORDATORIO_MANANA_HORA ?? 'lun-vie=11:00,sab=12:00', ventanaMin: VENTANA_RECORDATORIO_MIN,
    texto: 'Por favor, envía el reporte de la mañana.',
  },
  {
    id: 'noche', horario: process.env.RECORDATORIO_NOCHE_HORA ?? 'lun-sab=21:00', ventanaMin: VENTANA_RECORDATORIO_MIN,
    texto: 'Por favor, envía el reporte de la noche.',
  },
  // Aviso de vencimientos de hoy, aparte del reporte: se envía siempre (sin vencimientos: «Hoy no se le vence a nadie»).
  { id: 'vencimientos', horario: process.env.VENCIMIENTOS_HORA ?? 'lun-vie=05:00,sab=08:00', ventanaMin: VENTANA_RECORDATORIO_MIN, url: VENCIMIENTOS_URL },
  { id: 'reporte', horario: process.env.REPORTE_HORA ?? 'lun-vie=23:00,sab=14:00', ventanaMin: null, url: REPORTE_URL },
]
const ARCHIVO_ENVIOS = path.join(AUTH_DIR, 'ultimos_envios.json')
const logger = pino({ level: process.env.LOG_LEVEL ?? 'warn' })

const vistos = new Set()          // ids ya procesados (WhatsApp a veces re-entrega)
const gruposAvisados = new Set()  // para el modo descubrimiento
let cola = Promise.resolve()      // un mensaje a la vez, en orden

let sockActual = null
let conectado = false
let enviandoAutomatico = false
const ARCHIVO_TRANSFERENCIAS = path.join(AUTH_DIR, 'transferencias_procesadas.json')
let transferenciasProcesadas = []   // ids de correo ya avisados (los últimos 500); sobrevive reinicios
try { transferenciasProcesadas = JSON.parse(fs.readFileSync(ARCHIVO_TRANSFERENCIAS, 'utf8')) } catch {}
let ultimosEnvios = {}            // id -> fecha (YYYY-MM-DD) del último envío; sobrevive reinicios
try { ultimosEnvios = JSON.parse(fs.readFileSync(ARCHIVO_ENVIOS, 'utf8')) } catch {}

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

async function reaccionar(sock, msg, emoji) {
  if (DRY_RUN) {
    console.log(`[DRY_RUN] reaccionaría con ${emoji}\n`)
    return
  }
  await sock.sendMessage(GROUP_JID, { react: { text: emoji, key: msg.key } })
}

/** Lo mínimo de un mensaje de WhatsApp para procesarlo, o null si no es texto del grupo con autor conocido. */
function prepararItem(msg) {
  const contenido = extractMessageContent(msg.message)
  const texto = extraerTexto(contenido)
  if (!texto) return null // imagen, audio, sticker...: Fase 5

  const telefono = telefonoDelAutor(msg.key, LID_TELEFONOS)
  if (!telefono) {
    console.warn('No pude saber el teléfono del autor, no reenvío (si es del equipo, agrega su ID a LID_TELEFONOS=<id>:<teléfono>):', msg.key)
    return null
  }
  return { telefono, texto, cita: citaDe(contenido), id: msg.key.id, timestamp: segundos(msg.messageTimestamp), msg }
}

async function procesar(sock, item) {
  const { telefono, texto, cita, id, timestamp, msg } = item
  if (Date.now() / 1000 - timestamp > MAX_EDAD_SEG) {
    console.log(`Mensaje viejo ignorado (${new Date(timestamp * 1000).toISOString()})`)
    return
  }

  console.log(`[${telefono}] ${texto}${item.juntados ? `\n  (${item.juntados} mensajes juntos)` : ''}`)
  const respuestaApi = await llamarApi(
    payloadMeta({ telefono, texto, timestamp, id, cita }),
  )
  const respuesta = textoDeRespuesta(respuestaApi)
  console.log(`  -> ${respuestaApi?.status ?? '?'}${respuesta ? '' : ' (sin respuesta)'}`)
  if (respuesta) {
    await responder(sock, msg, respuesta)
    for (const extra of textosExtra(respuestaApi)) await responder(sock, msg, extra)
  } else {
    const emoji = reaccionDeRespuesta(respuestaApi)
    if (emoji) await reaccionar(sock, msg, emoji)
  }
}

/** Audios e imágenes no se entienden todavía: la API los registra y el bot avisa en el grupo que lo escriban. */
async function procesarMedia(sock, { telefono, tipo, id, timestamp, msg }) {
  if (Date.now() / 1000 - timestamp > MAX_EDAD_SEG) return
  console.log(`[${telefono}] (${tipo})`)
  const respuestaApi = await llamarApi(payloadMedia({ telefono, timestamp, id, tipo }))
  const respuesta = textoDeRespuesta(respuestaApi)
  if (respuesta) await responder(sock, msg, respuesta)
}

async function textoAutomatico(envio, fecha) {
  if (!envio.url) return envio.texto
  const url = new URL(envio.url)
  url.searchParams.set('fecha', fecha)
  url.searchParams.set('solo_si_hay_actividad', 'true')
  const res = await fetch(url, { signal: AbortSignal.timeout(60_000) })
  if (!res.ok) throw new Error(`La API respondió ${res.status}`)
  return (await res.json()).respuesta   // null si no hay nada que enviar (sin actividad)
}

function recordarEnvio(id, fecha) {
  ultimosEnvios[id] = fecha
  if (DRY_RUN) return
  try { fs.writeFileSync(ARCHIVO_ENVIOS, JSON.stringify(ultimosEnvios)) }
  catch (e) { console.warn('No pude guardar la fecha del envío:', e.message) }
}

async function enviarAutomaticosSiToca() {
  if (!conectado || !GROUP_JID || enviandoAutomatico) return
  const ahora = new Date()
  const toca = (e) => fechaDelReporte(ahora, horaDeHoy(e.horario, ahora), ultimosEnvios[e.id], e.ventanaMin)
  const envio = ENVIOS.find(toca)
  if (!envio) return
  const fecha = toca(envio)
  enviandoAutomatico = true
  enCola(async () => {
    try {
      const texto = await textoAutomatico(envio, fecha)
      if (!texto) {
        console.log(`Envío "${envio.id}" del ${fecha}: no hay nada que enviar (sin actividad)`)
      } else if (DRY_RUN) {
        console.log(`[DRY_RUN] mandaría al grupo (${envio.id}):\n${texto}\n`)
      } else {
        await sockActual.sendMessage(GROUP_JID, { text: texto })
        console.log(`Envío "${envio.id}" del ${fecha} enviado`)
      }
      recordarEnvio(envio.id, fecha)
    } catch (err) {
      console.error(`No pude hacer el envío "${envio.id}" (reintento en 1 min):`, err.message)
    } finally {
      enviandoAutomatico = false
    }
  })
}

let agrupador = null
async function manejarMensajes(sock, { messages, type }) {
  agrupador ??= crearAgrupador({ esperaMs: AGRUPAR_MS, enviar: (item) => enCola(() => procesar(sockActual ?? sock, item)) })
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
    if (!BOT_ESCUCHA) continue // etapa «solo avisos»: no se lee ni se registra nada
    if (vistos.has(msg.key.id)) continue
    recordar(msg.key.id)
    const contenido = extractMessageContent(msg.message)
    const tipoMedia = esAudio(contenido) ? 'audio' : esImagen(contenido) ? 'image' : null
    if (tipoMedia) {
      const telefono = telefonoDelAutor(msg.key, LID_TELEFONOS)
      if (telefono) enCola(() => procesarMedia(sockActual ?? sock, { telefono, tipo: tipoMedia, id: msg.key.id, timestamp: segundos(msg.messageTimestamp), msg }))
      continue
    }
    const item = prepararItem(msg)
    if (item) agrupador.agregar(item)
  }
}

// WhatsApp sube de vez en cuando la versión mínima del cliente web y rechaza con 405 las más viejas (pasó el
// 1-dic-2026). La versión que publica Baileys puede ir atrasada, así que primero se pide la actual a
// web.whatsapp.com; si falla, la de Baileys; y si todo falla, la que trae la librería.
let ultimaVersionBuena
async function versionDeWhatsApp() {
  for (const [nombre, pedir] of [['web.whatsapp.com', fetchLatestWaWebVersion], ['Baileys', fetchLatestBaileysVersion]]) {
    try {
      const { version, isLatest } = await pedir()
      if (isLatest) {
        ultimaVersionBuena = version
        console.log(`Versión de WhatsApp Web: ${version.join('.')} (${nombre})`)
        return version
      }
    } catch (e) {
      console.warn(`No pude pedir la versión a ${nombre}: ${e.message}`)
    }
  }
  if (ultimaVersionBuena) console.warn(`Uso la última versión que funcionó: ${ultimaVersionBuena.join('.')}`)
  return ultimaVersionBuena   // undefined: Baileys usa la suya
}

async function iniciar() {
  const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR)
  const version = await versionDeWhatsApp()
  const sock = makeWASocket({
    ...(version && { version }),
    auth: state,
    logger,
    browser: Browsers.ubuntu('Power Gym'),
    markOnlineOnConnect: false, // no aparecer "en línea" todo el día
    syncFullHistory: false,
  })

  sockActual = sock
  sock.ev.on('creds.update', saveCreds)
  sock.ev.on('messages.upsert', (m) => manejarMensajes(sock, m))

  sock.ev.on('connection.update', ({ connection, lastDisconnect, qr }) => {
    if (qr) {
      console.log('\nEscanea este QR desde WhatsApp > Dispositivos vinculados (con el número del bot):\n')
      qrcode.generate(qr, { small: true })
    }
    if (connection === 'open') {
      conectado = true
      console.log(GROUP_JID
        ? `Conectado. ${BOT_ESCUCHA ? 'Escuchando' : 'SIN escuchar (BOT_ESCUCHA=0, solo avisos automáticos)'} el grupo ${GROUP_JID}${DRY_RUN ? ' (DRY_RUN: no escribe)' : ''}`
        : 'Conectado en modo descubrimiento: escribe algo en el grupo para ver su GROUP_JID')
    }
    if (connection === 'close') {
      conectado = false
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

function iniciarReceptorDeTransferencias() {
  const token = process.env.TRANSFERENCIAS_TOKEN ?? ''
  if (!token) return
  const leerUrl = process.env.TRANSFERENCIAS_URL ?? API_URL.replace(/\/webhook\/?$/, '') + '/transferencias/leer'
  const manejar = crearReceptor({
    token,
    leer: async (texto) => {
      const res = await fetch(leerUrl, {
        method: 'POST', headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ texto }), signal: AbortSignal.timeout(30_000),
      })
      if (!res.ok) throw new Error(`La API respondió ${res.status}`)
      return res.json()
    },
    enviar: async (texto) => {
      if (DRY_RUN) { console.log(`[DRY_RUN] mandaría al grupo (transferencia):\n${texto}\n`); return }
      await sockActual.sendMessage(GROUP_JID, { text: texto })
    },
    estaConectado: () => conectado && Boolean(GROUP_JID) && Boolean(sockActual),
    yaProcesado: (id) => transferenciasProcesadas.includes(id),
    marcarProcesado: (id) => {
      transferenciasProcesadas = [...transferenciasProcesadas.filter((x) => x !== id), id].slice(-500)
      if (DRY_RUN) return
      try { fs.writeFileSync(ARCHIVO_TRANSFERENCIAS, JSON.stringify(transferenciasProcesadas)) }
      catch (e) { console.warn('No pude guardar las transferencias procesadas:', e.message) }
    },
  })
  iniciarServidor({ manejar, puerto: Number(process.env.PORT ?? 8080) })
}

setInterval(enviarAutomaticosSiToca, 60_000)
iniciarReceptorDeTransferencias()
iniciar()
