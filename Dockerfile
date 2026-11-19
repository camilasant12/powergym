# Bot (FastAPI) de Power Gym para Fly.io
FROM python:3.14-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv
COPY requirements.txt .
# google-genai y google-auth son restos de pruebas: el bot no los usa y chocan con websockets.
RUN grep -viE '^(google-genai|google-auth)==' requirements.txt > requirements.deploy.txt \
    && pip install -r requirements.deploy.txt
COPY app ./app
# "::" = escucha también por la red privada IPv6 de Fly (así el gateway lo alcanza como powergym-bot.internal)
CMD ["uvicorn", "app.main:app", "--host", "::", "--port", "8000"]
