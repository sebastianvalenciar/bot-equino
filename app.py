import os
import hmac
import hashlib
import json
from flask import Flask, request, jsonify
from flask_sqlalchemy import SQLAlchemy
from datetime import datetime

app = Flask(__name__)

# --- CONFIGURACIÓN DE BASE DE DATOS ---
# Corrección automática de prefijo para Render (postgres:// -> postgresql://)
uri = os.getenv("DATABASE_URL", "sqlite:///feria_local.db")
if uri.startswith("postgres://"):
    uri = uri.replace("postgres://", "postgresql://", 1)

app.config['SQLALCHEMY_DATABASE_URI'] = uri
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

# --- MODELO DE DATOS ---
class Usuario(db.Model):
    __tablename__ = 'usuario'
    id = db.Column(db.Integer, primary_key=True)
    telefono = db.Column(db.String(20), unique=True, nullable=False)
    nombre = db.Column(db.String(100))
    cedula = db.Column(db.String(20))
    paso_actual = db.Column(db.String(50), default='inicio')
    puntos = db.Column(db.Integer, default=0)
    tipo_usuario = db.Column(db.String(20), default='visitante')
    # Campos para respuestas (p1-p5)
    p1 = db.Column(db.String(255))
    p2 = db.Column(db.String(255))
    p3 = db.Column(db.String(255))
    p4 = db.Column(db.String(255))
    p5 = db.Column(db.String(255))

# --- INICIALIZACIÓN DE DB (Crucial para Render) ---
with app.app_context():
    db.create_all()
    print("✅ Base de datos verificada y tablas creadas.")

# --- VARIABLES DE ENTORNO (META) ---
# Usa exactamente estos nombres en Render -> Environment
APP_SECRET = os.getenv('APP_SECRET')
ACCESS_TOKEN = os.getenv('ACCESS_TOKEN')
VERIFY_TOKEN = os.getenv('VERIFY_TOKEN', 'feria_equina_2026')

# --- SEGURIDAD: VERIFICACIÓN DE FIRMA HMAC ---
def verificar_firma(data, signature):
    if not APP_SECRET:
        return True # Solo para desarrollo inicial, en prod debe ser estricto
    expected_sig = hmac.new(
        APP_SECRET.encode('utf-8'),
        data,
        hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(f'sha256={expected_sig}', signature)

# --- WEBHOOK: VALIDACIÓN (GET) ---
@app.route('/webhook', methods=['GET'])
def verificar_webhook():
    mode = request.args.get('hub.mode')
    token = request.args.get('hub.verify_token')
    challenge = request.args.get('hub.challenge')

    if mode == 'subscribe' and token == VERIFY_TOKEN:
        return challenge, 200
    return "Token de verificación inválido", 403

# --- WEBHOOK: RECEPCIÓN DE MENSAJES (POST) ---
@app.route('/webhook', methods=['POST'])
def recibir_mensajes():
    data = request.data
    signature = request.headers.get('X-Hub-Signature-256')

    # Validar que el mensaje viene de Meta
    if not verificar_firma(data, signature):
        app.logger.warning("❌ Firma HMAC inválida detectada.")
        return jsonify({"status": "error", "message": "Firma inválida"}), 403

    body = request.get_json()

    # Extraer el mensaje de la estructura de WhatsApp
    try:
        if 'messages' in body['entry'][0]['changes'][0]['value']:
            message = body['entry'][0]['changes'][0]['value']['messages'][0]
            msg_from = message['from']
            msg_body = message.get('text', {}).get('body', '').strip().lower()

            # --- LÓGICA DEL BOT ---
            user = Usuario.query.filter_by(telefono=msg_from).first()
            
            if not user:
                user = Usuario(telefono=msg_from, paso_actual='inicio')
                db.session.add(user)
                db.session.commit()

            # Respuesta simple de prueba (Aquí puedes expandir tu menú)
            print(f"📩 Mensaje recibido de {msg_from}: {msg_body}")
            
            # TODO: Aquí va la lógica de tus preguntas y respuestas
            
        return jsonify({"status": "success"}), 200
    except Exception as e:
        app.logger.error(f"❌ Error procesando webhook: {e}")
        return jsonify({"status": "error"}), 500

@app.route('/')
def index():
    return "Bot Equino Online 🐴", 200

if __name__ == "__main__":
    app.run(port=10000)