import os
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

# --- 2. MODELO DE DATOS (Los 7 pasos) ---
class Usuario(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    telefono = db.Column(db.String(20), unique=True, nullable=False)
    paso_actual = db.Column(db.String(50), default='inicio')
    acepto_terminos = db.Column(db.Boolean, default=False)
    nombre = db.Column(db.String(100))
    cedula = db.Column(db.String(20))
    es_criador = db.Column(db.String(10))
    asociacion = db.Column(db.String(100))
    nombre_criadero = db.Column(db.String(100))
    prediccion = db.Column(db.String(200)) # Guardamos la predicción

with app.app_context():
    db.create_all()

# --- 3. VARIABLES DE ENTORNO ---
ACCESS_TOKEN = os.getenv('ACCESS_TOKEN')
PHONE_ID = os.getenv('PHONE_ID')
VERIFY_TOKEN = os.getenv('VERIFY_TOKEN', 'feria_equina_2026')

# --- 4. FUNCIONES DE ENVÍO ---
def enviar_mensaje(telefono, texto):
    url = f"https://graph.facebook.com/v18.0/{PHONE_ID}/messages"
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}", "Content-Type": "application/json"}
    data = {"messaging_product": "whatsapp", "to": telefono, "type": "text", "text": {"body": texto}}
    return requests.post(url, json=data, headers=headers)

def enviar_botones(telefono, texto, botones):
    url = f"https://graph.facebook.com/v18.0/{PHONE_ID}/messages"
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}", "Content-Type": "application/json"}
    buttons_json = [{"type": "reply", "reply": {"id": b[0], "title": b[1]}} for b in botones]
    data = {
        "messaging_product": "whatsapp", "to": telefono, "type": "interactive",
        "interactive": {"type": "button", "body": {"text": texto}, "action": {"buttons": buttons_json}}
    }
    return requests.post(url, json=data, headers=headers)

# --- 5. WEBHOOK LÓGICA DE 7 PASOS ---
@app.route('/webhook', methods=['GET'])
def verificar():
    if request.args.get('hub.verify_token') == VERIFY_TOKEN:
        return request.args.get('hub.challenge'), 200
    return "Error", 403

@app.route('/webhook', methods=['POST'])
def webhook():
    body = request.get_json()
    try:
        value = body['entry'][0]['changes'][0]['value']
        if 'messages' in value:
            message = value['messages'][0]
            msg_from = message['from']
            
            if message['type'] == 'interactive':
                msg_input = message['interactive']['button_reply']['title']
                msg_id = message['interactive']['button_reply']['id']
            else:
                msg_input = message.get('text', {}).get('body', '').strip()
                msg_id = msg_input.lower()

            user = Usuario.query.filter_by(telefono=msg_from).first()
            if not user:
                user = Usuario(telefono=msg_from)
                db.session.add(user)
                db.session.commit()

            # --- FLUJO ESTRICTO DE 7 PASOS ---

            # 1. T&C
            if not user.acepto_terminos:
                if msg_id == "btn_acepto":
                    user.acepto_terminos = True
                    user.paso_actual = 'paso_2_nombre'
                    db.session.commit()
                    enviar_mensaje(msg_from, "✅ ¡Aceptado! Iniciemos.\n\n1️⃣ ¿Cuál es tu *Nombre Completo*?")
                else:
                    enviar_botones(msg_from, "¡Bienvenido! 🐴\nPara continuar, acepta los Términos y Condiciones.", 
                                   [("btn_acepto", "ACEPTO"), ("btn_no", "NO ACEPTO")])

            # 2. NOMBRE
            elif user.paso_actual == 'paso_2_nombre':
                user.nombre = msg_input
                user.paso_actual = 'paso_3_cedula'
                db.session.commit()
                enviar_mensaje(msg_from, f"Mucho gusto, {user.nombre}.\n\n2️⃣ Por favor, ingresa tu número de *Cédula*:")

            # 3. CÉDULA
            elif user.paso_actual == 'paso_3_cedula':
                user.cedula = msg_input
                user.paso_actual = 'paso_4_criador'
                db.session.commit()
                enviar_botones(msg_from, "3️⃣ ¿Eres criador de caballos?", [("si", "SÍ"), ("no", "NO")])

            # 4. ¿ES CRIADOR?
            elif user.paso_actual == 'paso_4_criador':
                if msg_id == "si":
                    user.es_criador = "Sí"
                    user.paso_actual = 'paso_5_asociacion'
                    db.session.commit()
                    enviar_botones(msg_from, "4️⃣ Selecciona tu Asociación:", [("as1", "ASOCABA"), ("as2", "ASDECCA"), ("as3", "OTRA")])
                else:
                    user.es_criador = "No"
                    user.paso_actual = 'paso_7_prediccion' # Salta al paso 7
                    db.session.commit()
                    enviar_mensaje(msg_from, "Registro parcial completado. 🏇\n\n5️⃣ *Predicción:* ¿Quién crees que ganará la competencia en curso?")

            # 5. ASOCIACIÓN (Solo criadores)
            elif user.paso_actual == 'paso_5_asociacion':
                user.asociacion = msg_input
                user.paso_actual = 'paso_6_criadero'
                db.session.commit()
                enviar_mensaje(msg_from, "5️⃣ ¿Cuál es el nombre de tu *Criadero*?")

            # 6. NOMBRE CRIADERO (Solo criadores)
            elif user.paso_actual == 'paso_6_criadero':
                user.nombre_criadero = msg_input
                user.paso_actual = 'paso_7_prediccion'
                db.session.commit()
                enviar_mensaje(msg_from, f"Criadero {user.nombre_criadero} registrado. 🎉\n\n6️⃣ *Predicción:* ¿Quién ganará la competencia en curso?")

            # 7. PREDICCIÓN (Paso final para todos)
            elif user.paso_actual == 'paso_7_prediccion':
                user.prediccion = msg_input
                user.paso_actual = 'finalizado'
                db.session.commit()
                enviar_mensaje(msg_from, "🏆 ¡Predicción guardada! Gracias por registrarte en la Feria Equina.\n\nEscribe *MENU* para ver opciones adicionales.")

            # REINICIO O MENÚ
            elif msg_id in ["menu", "hola"]:
                enviar_mensaje(msg_from, "Ya estás registrado. 🐴\n\nPróximamente verás aquí los resultados de la competencia.")

        return jsonify({"status": "success"}), 200
    except Exception as e:
        return jsonify({"status": "error"}), 500

@app.route('/')
def home(): return "Bot Operativo 🐴", 200

if __name__ == "__main__":
    app.run(port=10000)