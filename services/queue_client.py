"""
Cliente Redis + cola RQ compartida para toda la aplicación.

Se usa el patrón singleton con inicialización perezosa: la conexión se crea
la primera vez que se llama a `get_redis()` o `get_queue()`, no en tiempo
de importación. Esto evita errores en entornos donde Redis no está disponible
durante las pruebas unitarias o la carga del módulo.

Uso en el webhook (enqueue):
    from services.handler import procesar_tarea_mensaje
    from services.queue_client import get_queue
    q = get_queue()
    q.enqueue(procesar_tarea_mensaje, payload)

Uso en el ranking (caché):
    from services.queue_client import get_redis
    r = get_redis()
    r.set("clave", valor)
"""
from __future__ import annotations

from typing import Optional

import redis
from rq import Queue

from config import Config

_redis_client: Optional[redis.Redis] = None
_rq_queue: Optional[Queue] = None


def get_redis() -> redis.Redis:
    """
    Devuelve el cliente Redis singleton del proceso actual.

    decode_responses=False  →  RQ serializa internamente con pickle y necesita
                                bytes crudos; la caché de ranking almacena JSON
                                como bytes y los decodifica explícitamente.
    """
    global _redis_client
    if _redis_client is None:
        from config import Config  # noqa: PLC0415  (importación diferida)
        _redis_client = redis.from_url(Config.REDIS_URL, decode_responses=False)
    return _redis_client


def get_queue() -> Queue:
    """Devuelve la cola RQ singleton del proceso actual."""
    global _rq_queue
    if _rq_queue is None:
        _rq_queue = Queue(Config.RQ_QUEUE_NAME, connection=get_redis())
    return _rq_queue
