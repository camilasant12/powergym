# Gateway de WhatsApp (Baileys) para Fly.io
FROM node:22-slim
WORKDIR /srv
COPY package.json package-lock.json ./
RUN npm ci --omit=dev
COPY index.js agrupar.js mensajes.js reporte.js transferencias.js ./
# La sesión de WhatsApp vive en el volumen montado en /data (sobrevive reinicios y despliegues)
ENV AUTH_DIR=/data/auth
CMD ["node", "index.js"]
