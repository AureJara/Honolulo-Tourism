# Construir desde la raíz del repositorio:  docker build -f services/web/Dockerfile .
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv

COPY libs/honolulo_common /opt/honolulo_common
COPY requirements-lock.txt /tmp/requirements-lock.txt
COPY services/web/requirements.txt .
RUN pip install -c /tmp/requirements-lock.txt -r requirements.txt /opt/honolulo_common

COPY services/web/ .
RUN useradd --create-home --uid 10001 app && chown -R app /srv
USER app

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2)"

# WEB_WORKERS procesos con 8 hilos cada uno. Con más de uno, la web necesita SHARED_STORE_URL (Redis) para compartir el
# límite por IP, la caché de lugares y la renovación de sesión; sin él se niega a arrancar (app/shared_state.py).
CMD ["sh", "-c", "exec gunicorn -b 0.0.0.0:8000 -w ${WEB_WORKERS:-1} --threads 8 --access-logfile - wsgi:app"]
