import os
import hmac
import hashlib
import requests
from flask import Flask, request, jsonify
from flask_sqlalchemy import SQLAlchemy

app = Flask(__name__)

# --- 1. CONFIGURACIÓN DE BASE DE DATOS ---
uri = os.getenv("DATABASE_URL", "sqlite:///feria_local.db")
if uri.startswith("postgres://"):
    uri = uri.replace("postgres://", "postgresql://", 1)

app.config['SQLALCHEMY_DATABASE_URI'] = uri
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)

# --- 2. MODELO DE DATOS ---
class Usuario(db.Model):
    __tablename__ = 'usuario'
    id = db.Column(db.Integer, primary_key=True)
    telefono = db.Column(db.String(20), unique=True, nullable=False)
    paso_actual = db.Column(db.String(50), default='inicio')

# --- 3. INICIALIZACIÓN (Tablas) ---
with app.app_context():
    db.create_all()
    print("✅ Base de datos verificada.")

# --- 4. VARIABLES DE ENTORNO ---
# Asegúrate de que estos nombres coincidan con Render -> Environment
APP_SECRET = os.getenv('APP_SECRET')
ACCESS_TOKEN = os.getenv('ACCESS_TOKEN')
VERIFY_TOKEN = os.getenv('VERIFY_TOKEN', 'feria_equina_2026')
PHONE_ID = os.getenv('PHONE_ID')

# --- 5. FUNCIÓN PARA ENVIAR WHATSAPP (CON DEBUG) ---
def enviar_mensaje(telefono, texto):
    print(f"🔎 DEBUG: Intentando enviar a {telefono}")
    print(f"🔎 DEBUG: Usando PHONE_ID: {PHONE_ID}")
    
    url = f"https://graph.facebook.com/v18.0/{PHONE_ID}/messages"
    headers = {
        "Authorization": f"Bearer {ACCESS_TOKEN}",
        "Content-Type": "application/json"
    }
    data = {
        "messaging_product": "whatsapp",
        "to": telefono,
        "type": "text",
        "text": {"body": texto}
    }
    
    try:
        response = requests.post(url, json=data, headers=headers)
        print(f"📡 RESPUESTA DE META: {response.status_code} - {response.text}")
        return response.status_code
    except Exception as e:
        print(f"❌ Error de red al enviar: {e}")
        return 500

# --- 6. WEBHOOKS ---
@app.route('/webhook', methods=['GET'])
def verificar():
    if request.args.get('hub.verify_token') == VERIFY_TOKEN:
        return request.args.get('hub.challenge'), 200
    return "Error de verificación", 403

@app.route('/webhook', methods=['POST'])
def webhook():
    body = request.get_json()
    try:
        if 'messages' in body['entry'][0]['changes'][0]['value']:
            message = body['entry'][0]['changes'][0]['value']['messages'][0]
            msg_from = message['from']
            msg_body = message.get('text', {}).get('body', '').strip().lower()

            print(f"📩 MENSAJE RECIBIDO de {msg_from}: {msg_body}")

            user = Usuario.query.filter_by(telefono=msg_from).first()
            if not user:
                user = Usuario(telefono=msg_from)
                db.session.add(user)
                db.session.commit()

            # Lógica de respuesta
            if msg_body in ["hola", "menu", "inicio"]:
                respuesta = "¡Bienvenido al Bot de la Feria Equina! 🐴\n\n1. Trivia\n2. Info\nEscribe un número."
            else:
                respuesta = "Escribe 'MENU' para ver las opciones."

            enviar_mensaje(msg_from, respuesta)
            
        return jsonify({"status": "success"}), 200
    except Exception as e:
        print(f"❌ ERROR WEBHOOK: {e}")
        return jsonify({"status": "error"}), 500

@app.route('/')
def home():
    return "Bot Online", 200

if __name__ == "__main__":
    app.run(port=10000)