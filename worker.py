"""
Worker RQ — escucha la cola 'mensajes_whatsapp' y procesa mensajes de WhatsApp.

Arranque
--------
    python worker.py

Variables de entorno necesarias (las mismas que usa la aplicación principal):
    REDIS_URL        URL de conexión a Redis (defecto: redis://localhost:6379)
    DATABASE_URL     URL de la base de datos  (defecto: sqlite:///bot_equino.db)
    ACCESS_TOKEN     Token de la API de WhatsApp
    PHONE_NUMBER_ID  ID del número de WhatsApp Business
    ADMIN_NUMBER     Número del administrador
    VERIFY_TOKEN     Token de verificación del webhook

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
"""
import os

# Carga el .env antes de leer cualquier variable de entorno.
# En producción (Render, Railway, Fly) las variables vienen del entorno del
# sistema, por lo que dotenv no sobreescribe valores ya definidos.
from dotenv import load_dotenv
load_dotenv()

import redis
from rq import Worker, Queue

from services.tasks import process_webhook_task  # noqa: F401 — importado para que RQ pueda resolverlo

_QUEUE_NAME = "mensajes_whatsapp"
_REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")


if __name__ == "__main__":
    redis_conn = redis.from_url(_REDIS_URL)
    queues = [Queue(_QUEUE_NAME, connection=redis_conn)]

    print(
        f"[worker] Conectado a Redis: {_REDIS_URL}\n"
        f"[worker] Escuchando cola: {_QUEUE_NAME!r}\n"
        "[worker] Listo. Ctrl+C para detener.",
        flush=True,
    )

    worker = Worker(queues, connection=redis_conn)
    worker.work()
