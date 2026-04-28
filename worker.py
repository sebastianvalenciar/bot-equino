"""
Worker RQ — escucha la cola definida en ``Config.RQ_QUEUE_NAME`` (p. ej.
``mensajes_whatsapp``) y procesa mensajes de WhatsApp.

Arranque
--------
    python worker.py

Variables de entorno necesarias (las mismas que usa la aplicación principal):
    REDIS_URL          URL de conexión a Redis (defecto: redis://localhost:6379)
    DATABASE_URL       URL de la base de datos  (defecto: sqlite:///bot_equino.db)
    META_ACCESS_TOKEN  Token de la API de WhatsApp
    META_PHONE_ID      ID del número de WhatsApp Business
    NUMERO_ADMIN       Número del administrador
    VERIFY_TOKEN       Token de verificación del webhook

Número de workers
-----------------
Para escalar horizontalmente basta con ejecutar múltiples instancias en
terminales/contenedores distintos. Cada proceso Python es un worker independiente
y comparte la misma cola en Redis:
    python worker.py   # proceso 1
    python worker.py   # proceso 2

Notas de producción
-------------------
· En Render/Railway/Fly se define un segundo "service" o "process" aparte
  del web server, con el comando de arranque `python worker.py`.
· El worker no expone ningún puerto HTTP; sólo lee de Redis.
· RQ incluye reintentos configurables y una cola de trabajos fallidos (failed queue).

Orden de importación — CRÍTICO
-------------------------------
load_dotenv() debe ser la PRIMERA instrucción ejecutada, antes de importar
cualquier módulo del proyecto. Cualquier módulo que lea os.getenv() a nivel
de módulo (p.ej. config.py) recibirá None si load_dotenv() no corrió primero.
"""
# ── ABSOLUTAMENTE PRIMERO: poblar os.environ desde .env antes de cualquier
#    otra importación. En producción los valores ya existen en el entorno del
#    sistema; load_dotenv() no los sobreescribe (override=False por defecto).
from dotenv import load_dotenv
load_dotenv()

# ── Resto de importaciones ────────────────────────────────────────────────────
import os
import logging

import redis
from rq import Worker, Queue

from config import Config
from utils.logging import configure_json_logging

from services.handler import procesar_tarea_mensaje  # noqa: F401 — RQ resuelve jobs por referencia de función
from services.tasks import process_webhook_task  # noqa: F401 — jobs antiguos en cola

_REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
configure_json_logging()
logger = logging.getLogger("bot.equino.worker")

# Diagnóstico temprano: detecta credenciales ausentes antes de procesar jobs.
_PHONE_OK  = bool(os.getenv("META_PHONE_ID"))
_TOKEN_OK  = bool(os.getenv("META_ACCESS_TOKEN"))
logger.info(
    "event=worker.meta_credentials_checked",
    extra={
        "event": "worker.meta_credentials_checked",
        "meta_phone_id_present": _PHONE_OK,
        "meta_access_token_present": _TOKEN_OK,
    },
)


if __name__ == "__main__":
    redis_conn = redis.from_url(_REDIS_URL)
    queues = [Queue(Config.RQ_QUEUE_NAME, connection=redis_conn)]

    logger.info(
        "event=worker.ready redis_url=%s queue=%s",
        _REDIS_URL,
        Config.RQ_QUEUE_NAME,
        extra={
            "event": "worker.ready",
            "redis_url": _REDIS_URL,
            "queue": Config.RQ_QUEUE_NAME,
        },
    )

    worker = Worker(queues, connection=redis_conn)
    worker.work()
