# Bot (FastAPI) de Power Gym para Fly.io
FROM python:3.14-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY app ./app
# "::" = escucha también por la red privada IPv6 de Fly (así el gateway lo alcanza como powergym-bot.internal)
CMD ["uvicorn", "app.main:app", "--host", "::", "--port", "8000"]
