from __future__ import annotations

import logging
import time
from typing import Any

from flask import Blueprint, jsonify, request
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import RedisError

from config import Config
from schemas.meta_webhook import (
    WebhookPayloadError,
    parse_webhook_payload,
    payload_has_inbound_message,
)
from services.handler import procesar_tarea_mensaje

webhook_bp = Blueprint("webhook", __name__)
logger = logging.getLogger("bot.equino.webhook")

_REDIS_ENQUEUE_RETRIES = 3
_REDIS_BACKOFF_SEC = 0.05


def _enqueue_with_retry(queue: Any, payload: dict[str, Any]) -> None:
    """Encola con backoff exponencial ante fallos transitorios de Redis."""
    last_exc: RedisError | None = None
    for attempt in range(_REDIS_ENQUEUE_RETRIES):
        try:
            queue.enqueue(procesar_tarea_mensaje, payload)
            if attempt > 0:
                logger.warning(
                    "event=webhook.redis_recovered attempts=%s",
                    attempt + 1,
                )
            return
        except RedisError as exc:
            last_exc = exc
            logger.warning(
                "event=webhook.redis_enqueue_retry attempt=%s error=%s",
                attempt + 1,
                exc,
            )
            time.sleep(_REDIS_BACKOFF_SEC * (2**attempt))
    assert last_exc is not None
    raise last_exc


@webhook_bp.route("/webhook", methods=["GET"])
def verify_webhook() -> tuple[str, int] | tuple[Any, int]:
    mode = request.args.get("hub.mode")
    token = request.args.get("hub.verify_token")
    challenge = request.args.get("hub.challenge")
    if mode == "subscribe" and token == Config.VERIFY_TOKEN:
        return challenge, 200
    return "Forbidden", 403


@webhook_bp.route("/webhook", methods=["POST"])
def webhook() -> tuple[Any, int]:
    """
    Recibe el payload de Meta. Valida el esquema mínimo (Pydantic si existe) antes de Redis.

    · JSON inválido / esquema incorrecto → 400 (no encola).
    · Webhook válido sin mensajes entrantes → 200 ignored (no encola).
    · Mensaje encolable → 200 enqueued.
    · Redis caído / sin conexión tras reintentos → 503 (Meta reintentará).
    """
    raw = request.get_json(silent=True)
    try:
        validated = parse_webhook_payload(raw)
    except WebhookPayloadError as exc:
        logger.info("event=webhook.validation_failed detail=%s", exc)
        return jsonify({"status": "error", "detail": str(exc)}), 400

    if not payload_has_inbound_message(validated):
        logger.info("event=webhook.ignored reason=no_inbound_messages")
        return jsonify({"status": "ignored", "reason": "no_inbound_messages"}), 200

    if not isinstance(raw, dict):
        return jsonify({"status": "error", "detail": "invalid_payload"}), 400

    try:
        from services.queue_client import get_queue

        q = get_queue()
        _enqueue_with_retry(q, raw)
    except RedisConnectionError as exc:
        # Conexión rota / broker inalcanzable: 503 para que Meta reintente el POST.
        logger.exception("event=webhook.redis_connection_failed")
        return jsonify({"status": "error", "detail": str(exc)}), 503
    except RedisError as exc:
        logger.exception("event=webhook.redis_fatal after_retries")
        return jsonify({"status": "error", "detail": str(exc)}), 503

    return jsonify({"status": "enqueued"}), 200
