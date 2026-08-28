# Power Gym AI — Plan de Proyecto Completo

## Cómo usar este documento

Este plan está organizado en **fases secuenciales**. Cada fase tiene: objetivo, prerrequisitos, tareas concretas, herramientas/lenguajes necesarios, entregable verificable y tiempo estimado como side project (pocas horas/semana).

Regla de oro: **no pases a la siguiente fase hasta que la actual funcione de verdad en el gimnasio o con datos reales**, aunque sea de forma manual/parcial. Cada fase debe darte una victoria comprobable, no solo código que "en teoría" funciona.

---

## Resumen de alcance de V0 (referencia rápida)

- Solo Whatsapp → IA → base de datos → consultas/reportes. Nada de NFC/cámaras/QR de acceso.
- Tres reporteros autorizados: Guillén, Mami, Nana.
- Multimodal: texto, imágenes de comprobantes, notas de voz.
- Agrupación de mensajes por ventana de tiempo antes de interpretar.
- Catálogo cerrado de productos/servicios — el LLM no inventa precios ni ítems.
- Pagos compuestos (una transacción, varias líneas: membresía + producto).
- Sin inventario de bebidas en V0 — solo se registra el dinero cuando el pago es digital.
- Consultas conversacionales de solo lectura desde el día uno.
- Reportes proactivos programados (vencimientos, pagos sin confirmar).
- Pendientes de aclaración se consolidan en un resumen diario.

---

## FASE 0 — Preparación y fundamentos

**Objetivo:** tener el entorno de desarrollo listo y repasar las bases de Python/SQL que vas a necesitar constantemente.

**Prerrequisitos:** ninguno.

**Tareas:**
1. Instalar Python 3.12+, Git, Docker Desktop, un editor (VS Code recomendado).
2. Crear cuenta en GitHub, crear el repositorio `power-gym-ai`, configurar `.gitignore` para Python.
3. Repaso dirigido de Python moderno (no un curso completo — enfócate en lo que vas a usar): funciones, tipado con `type hints`, `dataclasses`/Pydantic, manejo de excepciones, entornos virtuales (`venv`), `async/await` básico (lo vas a necesitar en FastAPI).
4. Repaso de Git: `commit`, `branch`, `push`, `pull request` — practica con el propio repo del proyecto, no con tutoriales separados.
5. Crear cuenta en Anthropic Console (para la API key de Claude) y guardarla como variable de entorno, nunca en el código.

**Herramientas/lenguajes:** Python 3.12+, Git, Docker, VS Code.

**Entregable:** repo inicializado, entorno funcionando, `hello world` en FastAPI corriendo local.

**Tiempo estimado:** 1–2 semanas.

---

## FASE 1 — Modelo de datos y backend core (sin IA)

**Objetivo:** construir el backend que ejecuta las reglas de negocio, sin nada de IA todavía. Esto es intencional: valida el modelo de datos con casos reales antes de gastar esfuerzo en NLU.

**Prerrequisitos:** Fase 0 completa.

**Tareas:**
1. Levantar PostgreSQL en Docker Compose (servicio `db` en `docker-compose.yml`).
2. Diseñar y crear las tablas con SQLAlchemy + Alembic (migraciones):
   - `clientes`, `membresias`, `productos_servicios`, `pagos`, `pago_lineas`, `eventos`.
3. Escribir los modelos ORM (SQLAlchemy) y los esquemas Pydantic correspondientes (entrada/salida de API).
4. Implementar las funciones de negocio como funciones Python puras primero (antes de exponerlas como endpoints), con sus reglas:
   - `find_customer()` — con fuzzy matching (librería `rapidfuzz`) para nombres mal escritos.
   - `create_customer()`
   - `register_membership()` / `renew_membership()` — calcula fecha de vencimiento según reglas del negocio.
   - `register_payment()` — soporta pagos compuestos (`pago` + `pago_lineas`).
   - `register_partial_payment()` / `register_debt()`
   - `register_product_sale()`
   - `get_membership_status()`, `get_customer_balance()`, `get_expiring_memberships()`, `listar_clientes_con_deudas()`, `get_daily_close()`
5. Cada función de escritura debe generar también su entrada correspondiente en `eventos` (el ledger).
6. Exponer estas funciones como endpoints FastAPI (`POST /pagos`, `GET /clientes/{id}/estado`, etc.).
7. Escribir tests con `pytest` usando **los mensajes reales de tu chat de Whatsapp** como casos de prueba (aunque la extracción del mensaje se haga a mano por ahora — el objetivo es probar que el backend calcula bien fechas, montos y estados).
8. Probar todo manualmente con Postman o Thunder Client (extensión VS Code) antes de seguir.

**Herramientas/lenguajes:** Python, FastAPI, PostgreSQL, SQLAlchemy, Alembic, Pydantic, pytest, Docker Compose, Postman.

**Entregable:** API funcionando localmente donde puedes registrar un cliente, una membresía y un pago compuesto manualmente vía Postman, y consultar su estado — sin ninguna IA todavía.

**Tiempo estimado:** 4–6 semanas.

---

## FASE 2 — Dashboard mínimo de consulta/corrección

**Objetivo:** tener una interfaz simple para ver y corregir datos, sin obligar a nadie a usarla para operar el día a día.

**Prerrequisitos:** Fase 1 completa.

**Tareas:**
1. Añadir a FastAPI plantillas server-side con Jinja2.
2. Usar HTMX para interactividad sin escribir una SPA completa.
3. Vistas mínimas: lista de clientes con estado de membresía, lista de eventos `PENDING_CLARIFICATION`, formulario simple para corregir/confirmar un evento a mano.
4. Autenticación básica (usuario/contraseña simple — no necesitas OAuth completo para 2-3 usuarios).

**Herramientas/lenguajes:** Jinja2, HTMX, CSS básico (o un framework ligero tipo Pico.css para no perder tiempo en diseño).

**Entregable:** puedes abrir una URL local y ver el estado de todos los clientes y corregir un registro a mano.

**Tiempo estimado:** 1–2 semanas.

---

## FASE 3 — Integración Whatsapp (solo texto, reglas simples)

**Objetivo:** conectar el backend real a Whatsapp, primero sin LLM — solo para aprender la integración y validar el flujo de mensajes con riesgo cero de errores de interpretación.

**Prerrequisitos:** Fase 1 y 2 completas.

**Tareas:**
1. Crear cuenta de Meta for Developers, configurar una Whatsapp Business Account (WABA) y el número de prueba.
2. Configurar el webhook: FastAPI recibe los mensajes entrantes del grupo/chat de Power Gym.
3. Implementar la whitelist de números autorizados (Guillén, Mami, Nana).
4. Loggear todos los mensajes entrantes en una tabla `mensajes_raw` (texto, remitente, timestamp, tipo: texto/imagen/audio) — esto es tu materia prima para todo lo que sigue.
5. Implementar un parser muy simple basado en reglas para los patrones más obvios y frecuentes (opcional — puede saltarse si el patrón es demasiado irregular, como ya vimos con tus mensajes reales).
6. Probar en un chat de prueba (no el real del gimnasio todavía) con mensajes reales copiados de tu export.

**Herramientas/lenguajes:** Meta Cloud API (Whatsapp Business), FastAPI (webhooks), ngrok (para exponer tu servidor local durante desarrollo).

**Entregable:** un mensaje enviado al número del bot queda guardado en la base de datos con toda su metadata.

**Tiempo estimado:** 2–3 semanas (la parte de aprobación/verificación de negocio con Meta puede tardar días por trámites externos, no por tu código).

---

## FASE 4 — Agente IA (LLM + tool calling)

**Objetivo:** el LLM interpreta el texto y decide qué función de negocio invocar, con confirmación humana para lo sensible.

**Prerrequisitos:** Fase 1 y 3 completas.

**Tareas:**
1. Definir el `system prompt` del agente: rol, reglas ("nunca calculas montos", "siempre usa el catálogo", "si hay ambigüedad, no ejecutes"), y el contexto del catálogo de productos/servicios.
2. Definir las tools (function calling) con JSON Schema — mapean 1:1 con las funciones de negocio de la Fase 1.
3. Implementar la clasificación de intención: comando / consulta / ambigua — puede ser un paso separado del LLM antes de invocar tools, o parte del mismo prompt.
4. Implementar el flujo de confirmación explícita para operaciones sensibles (pagos, deudas) — el bot repite en lenguaje natural lo que va a hacer, espera confirmación.
5. Implementar el estado `PENDING_CLARIFICATION` y el manejo de respuestas de aclaración (de cualquiera de los tres reporteros autorizados).
6. Implementar el mecanismo de pagos compuestos: el LLM extrae líneas si el mensaje las menciona explícitamente; si el monto no cuadra contra el catálogo y no hay desglose, se marca para aclarar.
7. Construir un set de evaluación (`evals`) con 30–50 mensajes reales de tu export, con la interpretación correcta anotada a mano, para medir precisión antes de confiar en producción.
8. Conectar el agente al webhook de la Fase 3: ahora si un mensaje no matchea las reglas simples, pasa al LLM.

**Herramientas/lenguajes:** Anthropic API (Claude, con tool use / structured outputs), Pydantic (validación de la salida del LLM).

**Entregable:** el bot interpreta correctamente los mensajes de prueba de tu export histórico, pide aclaración cuando corresponde, y no ejecuta nada ambiguo sin confirmar.

**Tiempo estimado:** 4–6 semanas (es la fase más iterativa — vas a ajustar el prompt muchas veces contra los evals).

---

## FASE 5 — Multimodal (imágenes y audio)

**Objetivo:** el bot procesa comprobantes de pago y notas de voz, no solo texto.

**Prerrequisitos:** Fase 4 completa.

**Tareas:**
1. Detectar tipo de mensaje entrante (imagen/audio) en el webhook.
2. Para imágenes: enviarlas directamente a Claude (soporta visión) junto con el texto del mensaje asociado, extraer monto/fecha/referencia del comprobante.
3. Para audio: transcribir primero (Whisper de OpenAI, o el servicio de transcripción que prefieras) y tratar el resultado como texto normal en el pipeline.
4. Implementar el agrupador de mensajes: mensajes del mismo remitente en una ventana corta de tiempo (ej. 2–3 minutos) se procesan como una sola unidad.
5. Implementar la validación cruzada: si hay comprobante Y texto, comparar el monto extraído de la imagen contra el monto mencionado en el texto — si no coincide, marcar para aclarar.
6. Guardar referencia a la imagen original (`comprobante_url`) y a la transcripción (`transcripcion_audio`) en el evento, para trazabilidad.

**Herramientas/lenguajes:** Anthropic API (visión), servicio de transcripción de audio, almacenamiento de archivos (puede ser tan simple como un bucket S3-compatible barato, ej. Cloudflare R2 o Backblaze B2).

**Entregable:** un comprobante de Nequi enviado al chat se procesa correctamente y se cruza contra el texto del mensaje.

**Tiempo estimado:** 2–3 semanas.

---

## FASE 6 — Consultas conversacionales y reportes proactivos

**Objetivo:** tu mamá puede preguntarle al bot directamente, y el bot avisa solo sin que le pregunten (reemplazando la función actual de Nana).

**Prerrequisitos:** Fase 4 completa (no depende de Fase 5).

**Tareas:**
1. Implementar las tools de solo lectura como parte del agente conversacional: `get_membership_status()`, `get_customer_balance()`, `listar_clientes_con_deudas()`, etc.
2. Asegurar que estas consultas nunca modifican datos (separación clara comando vs. consulta ya definida en Fase 4).
3. Implementar los jobs programados (APScheduler o cron simple):
   - Reporte diario de vencimientos (`daily_expiring_report`).
   - Reporte diario de pagos/transferencias sin confirmar (`daily_pending_confirmation`).
   - Resumen diario de pendientes de aclaración (`daily_pending_clarification_report`).
4. Configurar el envío de estos reportes al chat en un horario fijo (ej. 8pm).

**Herramientas/lenguajes:** APScheduler (o cron), reutiliza las tools ya construidas.

**Entregable:** tu mamá pregunta "¿Juan pagó?" y el bot responde correctamente; cada noche llega un resumen automático de vencimientos y pendientes.

**Tiempo estimado:** 1–2 semanas.

---

## FASE 7 — Cierre financiero / caja

**Objetivo:** automatizar la reconciliación de caja diaria que hoy se hace a mano.

**Prerrequisitos:** Fase 4, 6 completas.

**Tareas:**
1. Implementar `get_daily_close()` con desglose por método de pago (efectivo, Nequi, QR, transferencia) y por categoría (membresía vs. producto).
2. Comparar contra lo reportado manualmente (ej. "$67.000 base") como validación cruzada durante las primeras semanas.
3. Generar el reporte de cierre como mensaje automático o vista en el dashboard.

**Herramientas/lenguajes:** las mismas del backend, sin herramientas nuevas.

**Entregable:** un cierre de caja diario que coincide con lo que Guillén reporta manualmente, usado en paralelo unas semanas antes de confiar en él al 100%.

**Tiempo estimado:** 1–2 semanas.

---

## FASE 8 — Despliegue y CI/CD

**Objetivo:** el sistema corre en producción de forma confiable, no solo en tu laptop.

**Prerrequisitos:** Fases anteriores funcionando en local/staging.

**Tareas:**
1. Elegir hosting: VPS barato (Hetzner) o plataforma gestionada (Railway/Fly.io) — evalúa cuál te da más aprendizaje de Docker/Linux vs. cuál te quita más fricción operativa.
2. Postgres gestionado (Neon o Supabase, tier gratuito cubre este volumen) para no operar tú misma los backups.
3. Configurar GitHub Actions: tests automáticos en cada push, despliegue automático a producción en merge a `main`.
4. Configurar variables de entorno/secretos de forma segura (nunca en el repo).
5. Configurar logging y alertas básicas (ej. si el webhook falla, recibir una notificación).
6. Plan de backup de la base de datos (automático, diario, con retención de al menos 30 días).

**Herramientas/lenguajes:** Docker, GitHub Actions, Hetzner/Railway/Fly.io, Neon/Supabase.

**Entregable:** el sistema corre 24/7 sin tu laptop encendida, con despliegues automáticos y backups.

**Tiempo estimado:** 1–2 semanas.

---

## Resumen del stack tecnológico

| Capa | Elección |
|---|---|
| Lenguaje backend | Python 3.12+ |
| Framework API | FastAPI |
| Base de datos | PostgreSQL |
| ORM / migraciones | SQLAlchemy + Alembic |
| Validación de datos | Pydantic |
| LLM | Anthropic API (Claude), tool calling |
| Mensajería | Meta Cloud API (Whatsapp) |
| Dashboard | Jinja2 + HTMX + Pico.css |
| Transcripción de audio | Whisper (o similar) |
| Almacenamiento de archivos | Cloudflare R2 / Backblaze B2 |
| Contenedores | Docker + Docker Compose |
| CI/CD | GitHub Actions |
| Hosting | Hetzner VPS o Railway/Fly.io |
| Postgres gestionado | Neon o Supabase |
| Testing | pytest |

**Explícitamente fuera de este stack:** Kubernetes, Kafka, microservicios, NoSQL, React/SPA para el dashboard interno, Celery, GraphQL.

---

## Orden de aprendizaje recomendado (aprovechando tu experiencia en SQL/DB2)

1. **Python moderno** (sintaxis, tipado, async básico) — Fase 0.
2. **PostgreSQL + SQLAlchemy** — terreno más cercano a tu experiencia previa, empieza aquí con confianza.
3. **FastAPI** — construir y probar endpoints con Postman, sin IA todavía.
4. **Docker y Docker Compose** — para correr Postgres y tu app de forma reproducible.
5. **Testing con pytest** — usando tus propios mensajes reales como casos de prueba.
6. **Git/GitHub moderno** (branches, PRs) — en paralelo desde el inicio, practicando con el propio repo.
7. **Integración con APIs externas** (Whatsapp Cloud API) — tu primer contacto con webhooks y APIs de terceros.
8. **LLM APIs: structured outputs y tool calling** — el corazón del proyecto, después de tener el backend sólido.
9. **Diseño de agentes y evals/guardrails** — cómo medir y mejorar la precisión del agente contra casos reales.
10. **CI/CD y despliegue** — al final, cuando ya tienes algo que vale la pena poner en producción.
11. Más adelante (fuera de este plan): NFC/IoT, Computer Vision — solo si Fase 2 del proyecto (post-V0) lo justifica.

---

## Tiempo total estimado

Como side project a pocas horas por semana: **6–9 meses** de Fase 0 a Fase 8 con un sistema funcionando en producción reemplazando el flujo manual actual. Las Fases 1–3 (backend + dashboard + Whatsapp conectado sin IA) son el hito más importante — ahí ya tienes algo tangible corriendo en el gimnasio, aunque todavía no tenga IA.
