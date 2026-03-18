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

# --- 2. MODELO DE DATOS (7 Pasos) ---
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
    prediccion = db.Column(db.String(200))

with app.app_context():
    db.create_all()
    print("✅ BASE DE DATOS LISTA", flush=True)

# --- 3. VARIABLES DE ENTORNO ---
ACCESS_TOKEN = os.getenv('ACCESS_TOKEN')
PHONE_ID = os.getenv('PHONE_ID')
VERIFY_TOKEN = os.getenv('VERIFY_TOKEN', 'feria_equina_2026')

# --- 4. LISTA MAESTRA DE ASOCIACIONES ---
# Hemos incluido las principales a nivel nacional y regional
ASOCIACIONES = [
    "ASOCABA", "ASDECCA", "ACODESILLA", "ASDESILLA", 
    "ASDECALDAS", "CRINES", "CABAQUIN", "ASOCCIDENTE", 
    "CABALGAR", "ASOCABALLOS", "ASOPASO", "CASCO", "FEDEQUINAS"
]

# --- 5. FUNCIONES DE ENVÍO A META ---
def enviar_mensaje(telefono, texto):
    url = f"https://graph.facebook.com/v18.0/{PHONE_ID}/messages"
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}", "Content-Type": "application/json"}
    data = {"messaging_product": "whatsapp", "to": telefono, "type": "text", "text": {"body": texto}}
    requests.post(url, json=data, headers=headers)

def enviar_botones(telefono, texto, botones):
    url = f"https://graph.facebook.com/v18.0/{PHONE_ID}/messages"
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}", "Content-Type": "application/json"}
    # Meta permite máximo 3 botones por mensaje
    buttons_json = [{"type": "reply", "reply": {"id": b[0], "title": b[1][:20]}} for b in botones[:3]]
    data = {
        "messaging_product": "whatsapp", "to": telefono, "type": "interactive",
        "interactive": {"type": "button", "body": {"text": texto}, "action": {"buttons": buttons_json}}
    }
    requests.post(url, json=data, headers=headers)

# --- 6. LÓGICA DEL WEBHOOK ---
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

            # --- MÁQUINA DE ESTADOS (FLUJO LINEAL ESTRICTO) ---

            if not user.acepto_terminos:
                if msg_id == "btn_acepto":
                    user.acepto_terminos = True
                    user.paso_actual = 'paso_2_nombre'
                    db.session.commit()
                    enviar_mensaje(msg_from, "✅ ¡Aceptado!\n\n1️⃣ ¿Cuál es tu *Nombre Completo*?")
                else:
                    enviar_botones(msg_from, "¡Bienvenido a la Feria Equina! 🐴\nPor favor acepta los Términos y Condiciones para continuar.", 
                                   [("btn_acepto", "ACEPTO"), ("btn_no", "NO ACEPTO")])

            elif user.paso_actual == 'paso_2_nombre':
                user.nombre = msg_input
                user.paso_actual = 'paso_3_cedula'
                db.session.commit()
                enviar_mensaje(msg_from, f"Mucho gusto, {user.nombre}.\n\n2️⃣ Por favor, ingresa tu número de *Cédula*:")

            elif user.paso_actual == 'paso_3_cedula':
                user.cedula = msg_input
                user.paso_actual = 'paso_4_criador'
                db.session.commit()
                enviar_botones(msg_from, "3️⃣ ¿Eres criador de caballos?", [("btn_si", "SÍ"), ("btn_no", "NO")])

            elif user.paso_actual == 'paso_4_criador':
                if msg_id == "btn_si":
                    user.es_criador = "Sí"
                    user.paso_actual = 'paso_5_buscar_asoc' # Nuevo sub-paso de búsqueda
                    db.session.commit()
                    enviar_mensaje(msg_from, "4️⃣ Escribe las iniciales o parte del nombre de tu Asociación (Ej: *asd*, *caba*, *silla*):")
                elif msg_id == "btn_no":
                    user.es_criador = "No"
                    user.paso_actual = 'paso_7_prediccion'
                    db.session.commit()
                    enviar_mensaje(msg_from, "Registro básico completado. 🏇\n\n5️⃣ *Predicción:* ¿Quién crees que ganará la competencia en curso?")

            # NUEVO: PASO 5.A - BUSCAR ASOCIACIÓN
            elif user.paso_actual == 'paso_5_buscar_asoc':
                query = msg_input.upper()
                # Busca coincidencias en la lista maestra
                resultados = [asoc for asoc in ASOCIACIONES if query in asoc]
                
                if len(resultados) > 0:
                    # Preparamos los botones con los resultados encontrados
                    botones = [(res, res) for res in resultados[:3]]
                    user.paso_actual = 'paso_5_confirmar_asoc'
                    db.session.commit()
                    enviar_botones(msg_from, "Encontré estas opciones. Toca la tuya para autocompletar:", botones)
                else:
                    enviar_mensaje(msg_from, f"No encontré coincidencias para '{msg_input}'. 😅\n\nIntenta escribir otras iniciales (ej: aso, dec):")

            # NUEVO: PASO 5.B - CONFIRMAR ASOCIACIÓN CON EL BOTÓN
            elif user.paso_actual == 'paso_5_confirmar_asoc':
                # El msg_input será exactamente el nombre del botón que tocó
                user.asociacion = msg_input
                user.paso_actual = 'paso_6_criadero'
                db.session.commit()
                enviar_mensaje(msg_from, f"Asociación *{user.asociacion}* registrada. ✅\n\n5️⃣ ¿Cuál es el nombre de tu *Criadero*?")

            elif user.paso_actual == 'paso_6_criadero':
                user.nombre_criadero = msg_input
                user.paso_actual = 'paso_7_prediccion'
                db.session.commit()
                enviar_mensaje(msg_from, f"¡Criadero {user.nombre_criadero} registrado! 🎉\n\n6️⃣ *Predicción:* ¿Quién crees que ganará la competencia en curso?")

            elif user.paso_actual == 'paso_7_prediccion':
                user.prediccion = msg_input
                user.paso_actual = 'finalizado'
                db.session.commit()
                enviar_mensaje(msg_from, "🏆 ¡Predicción guardada exitosamente!\n\nGracias por registrarte. Escribe *MENU* en cualquier momento para ver opciones.")

            elif user.paso_actual == 'finalizado':
                enviar_mensaje(msg_from, "🐴 Ya te encuentras registrado en nuestro sistema. ¡Atento a la pista!")

        return jsonify({"status": "success"}), 200
    except Exception as e:
        print(f"❌ ERROR: {e}", flush=True)
        return jsonify({"status": "error"}), 500

@app.route('/')
def home(): return "Bot Operativo 🐴", 200

if __name__ == "__main__":
    app.run(port=10000)