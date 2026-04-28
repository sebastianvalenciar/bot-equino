# ── Etapa única — imagen de producción ───────────────────────────────────────
# python:3.11-slim mantiene el tamaño pequeño sin sacrificar compatibilidad.
FROM python:3.11-slim

# libpq-dev proporciona las cabeceras de cliente de PostgreSQL que necesita
# psycopg2-binary en tiempo de instalación. git es solo por si alguna dep
# lo requiere. Se limpian las listas de apt al final para reducir la imagen.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libpq-dev \
        gcc \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copiar e instalar dependencias primero para aprovechar la caché de capas.
# Si requirements.txt no cambia, Docker reutiliza esta capa en cada build.
# pydantic (wheel manylinux) valida webhooks en producción; dev local sin pydantic
# usa el fallback en schemas/meta_webhook.py.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copiar el resto del código fuente.
COPY . .

# Puerto que expone Gunicorn (debe coincidir con -b en el CMD).
EXPOSE 10000

# Comando por defecto para el contenedor web.
# docker-compose.yml puede sobreescribir este CMD para el worker.
#   -w 4   → 4 workers Gunicorn (ajustar según CPUs del VPS)
#   --timeout 120 → evita kills prematuros en webhooks que tarden algo más
CMD ["gunicorn", "-w", "4", "-b", "0.0.0.0:10000", "--timeout", "120", "app:app"]
