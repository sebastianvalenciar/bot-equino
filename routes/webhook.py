from flask import Blueprint, request, jsonify
from config import Config
from services.handler import handle_message

webhook_bp = Blueprint('webhook', __name__)

@webhook_bp.route('/webhook', methods=['GET'])
def verify_webhook():
    mode = request.args.get('hub.mode')
    token = request.args.get('hub.verify_token')
    challenge = request.args.get('hub.challenge')
    if mode == 'subscribe' and token == Config.VERIFY_TOKEN:
        return challenge, 200
    return 'Forbidden', 403

@webhook_bp.route('/webhook', methods=['POST'])
def webhook():
    data = request.get_json(silent=True) or {}
    result = handle_message(data)
    # Siempre 200 OK para Meta (evita reintentos; el cuerpo refleja recepción/estado interno).
    return jsonify(result), 200