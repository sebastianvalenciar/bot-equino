from flask import Blueprint, jsonify, request

from config import Config
from services.queue_client import get_queue
from services.tasks import process_webhook_task

webhook_bp = Blueprint("webhook", __name__)


@webhook_bp.route("/webhook", methods=["GET"])
def verify_webhook():
    mode = request.args.get("hub.mode")
    token = request.args.get("hub.verify_token")
    challenge = request.args.get("hub.challenge")
    if mode == "subscribe" and token == Config.VERIFY_TOKEN:
        return challenge, 200
    return "Forbidden", 403


@webhook_bp.route("/webhook", methods=["POST"])
def webhook():
    """
    Recibe el payload de Meta y lo encola en Redis para procesamiento asíncrono.

    Responde HTTP 200 de inmediato (< 5 ms) para que Meta no clasifique el
    webhook como fallido ni reintente el envío. La lógica de negocio completa
    se ejecuta en el worker RQ en segundo plano.

    Degradación elegante
    --------------------
    Si Redis no está disponible (p. ej. en desarrollo sin Docker), la función
    cae al procesamiento síncrono para mantener el bot operativo. El error
    queda registrado en el log del servidor.
    """
    data = request.get_json(silent=True) or {}

    try:
        get_queue().enqueue(process_webhook_task, data)
        return jsonify({"status": "queued"}), 200

    except Exception as exc:
        print(f"webhook: Redis no disponible, procesando síncronamente: {exc}", flush=True)
        # Fallback síncrono — importación diferida para no cargar handler en modo normal.
        from services.handler import handle_message  # noqa: PLC0415
        result = handle_message(data)
        return jsonify(result), 200
