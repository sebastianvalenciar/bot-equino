import os
import requests
from flask import Flask, request, jsonify
from flask_sqlalchemy import SQLAlchemy

app = Flask(__name__)

# --- 1. CONFIGURACIÓN DB ---
uri = os.getenv("DATABASE_URL", "sqlite:///feria_local.db")
if uri.startswith("postgres://"):
    uri = uri.replace("postgres://", "postgresql://", 1)

app.config['SQLALCHEMY_DATABASE_URI'] = uri
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)

# --- 2. MODELO DE DATOS (Estructura de 7 Pasos) ---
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

with app.app_context():
    db.create_all()

# --- 3. VARIABLES DE ENTORNO ---
ACCESS_TOKEN = os.getenv('ACCESS_TOKEN')
PHONE_ID = os.getenv('PHONE_ID')
VERIFY_TOKEN = os.getenv('VERIFY_TOKEN', 'feria_equina_2026')

# --- 4. FUNCIONES DE COMUNICACIÓN ---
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

# --- 5. LÓGICA DEL WEBHOOK (Secuencia 1-7) ---
@app.route('/webhook', methods=['POST'])
def webhook():
    body = request.get_json()
    try:
        value = body['entry'][0]['changes'][0]['value']
        if 'messages' in value:
            message = value['messages'][0]
            msg_from = message['from']
            
            # Extraer respuesta (botón o texto)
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

            # --- FLUJO DEFINIDO POR EL USUARIO ---

            # PASO 1: Términos y Condiciones
            if not user.acepto_terminos:
                if msg_id == "btn_acepto":
                    user.acepto_terminos = True
                    user.paso_actual = 'paso_2_nombre'
                    db.session.commit()
                    enviar_mensaje(msg_from, "✅ ¡Gracias! Iniciemos el registro.\n\n¿Cuál es tu *Nombre Completo*?")
                elif msg_id == "btn_no":
                    enviar_mensaje(msg_from, "Lo sentimos, debes aceptar los términos para usar el bot.")
                else:
                    enviar_botones(msg_from, "¡Bienvenido! 🐴\nPor favor acepta los Términos y Condiciones para continuar.", 
                                   [("btn_acepto", "ACEPTO"), ("btn_no", "NO ACEPTO")])

            # PASO 2: Nombre
            elif user.paso_actual == 'paso_2_nombre':
                user.nombre = msg_input
                user.paso_actual = 'paso_3_cedula'
                db.session.commit()
                enviar_mensaje(msg_from, f"Gusto en saludarte, {user.nombre}. Ahora, por favor ingresa tu *Cédula*:")

            # PASO 3: Cédula
            elif user.paso_actual == 'paso_3_cedula':
                user.cedula = msg_input
                user.paso_actual = 'paso_4_criador'
                db.session.commit()
                enviar_botones(msg_from, "¿Eres criador de caballos?", [("si", "SÍ"), ("no", "NO")])

            # PASO 4: ¿Es Criador?
            elif user.paso_actual == 'paso_4_criador':
                if msg_id == "si":
                    user.es_criador = "Sí"
                    user.paso_actual = 'paso_5_asociacion'
                    db.session.commit()
                    enviar_botones(msg_from, "Selecciona tu Asociación:", [("as1", "ASOCABA"), ("as2", "ASDECCA"), ("as3", "ACODESILLA")])
                else:
                    user.es_criador = "No"
                    user.paso_actual = 'paso_7_prediccion'
                    db.session.commit()
                    enviar_mensaje(msg_from, "Registro completo. Pasemos a la acción. 🏇")
                    enviar_mensaje(msg_from, "🏆 *Predicción de competencia:* ¿Quién crees que ganará la categoría en curso?")

            # PASO 5: Asociación (Solo si es criador)
            elif user.paso_actual == 'paso_5_asociacion':
                user.asociacion = msg_input
                user.paso_actual = 'paso_6_criadero'
                db.session.commit()
                enviar_mensaje(msg_from, f"¿Cuál es el nombre de tu *Criadero*?")

            # PASO 6: Nombre del Criadero
            elif user.paso_actual == 'paso_6_criadero':
                user.nombre_criadero = msg_input
                user.paso_actual = 'paso_7_prediccion'
                db.session.commit()
                enviar_mensaje(msg_from, f"¡Excelente registro para el criadero {user.nombre_criadero}! 🎉")
                enviar_mensaje(msg_from, "🏆 *Predicción de competencia:* ¿Quién crees que ganará la categoría en curso?")

            # PASO 7: Predicción de Competencia
            elif user.paso_actual == 'paso_7_prediccion':
                # Aquí se guardaría la predicción si tuviéramos la columna, por ahora damos feedback
                enviar_mensaje(msg_from, f"¡Predicción anotada! 🏇 Suerte con tu gallo. Escribe *MENU* para otras opciones.")
                user.paso_actual = 'menu_principal'
                db.session.commit()

        return jsonify({"status": "success"}), 200
    except Exception as e:
        print(f"Error: {e}")
        return jsonify({"status": "error"}), 500

@app.route('/')
def home(): return "Bot Feria Equina Operativo 🐴", 200

if __name__ == "__main__":
    app.run(port=10000)