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

# --- 2. MODELOS DE DATOS ---

# Tabla para controlar el evento (Tu panel de control)
class EstadoGlobal(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    categoria_activa = db.Column(db.String(100), default="Ninguna")
    apuestas_abiertas = db.Column(db.Boolean, default=False)

# Perfil del usuario con las 5 cintas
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
    # Las 5 predicciones
    pred_azul = db.Column(db.String(100))    # 1er Puesto
    pred_roja = db.Column(db.String(100))    # 2do Puesto
    pred_amarilla = db.Column(db.String(100)) # 3er Puesto
    pred_verde = db.Column(db.String(100))   # 4to Puesto
    pred_blanca = db.Column(db.String(100))  # 5to Puesto

# 🚨 PRECAUCIÓN: Para que las nuevas columnas de las cintas no den error 500,
# reiniciamos las tablas. (Borrar db.drop_all() cuando el bot ya esté en producción real).
with app.app_context():
    db.drop_all()
    db.create_all()
    # Inicializar el estado global si no existe
    if not EstadoGlobal.query.first():
        db.session.add(EstadoGlobal())
        db.session.commit()
    print("✅ BASE DE DATOS RECONSTRUIDA PARA MÓDULO ADMIN", flush=True)

# --- 3. VARIABLES DE ENTORNO ---
ACCESS_TOKEN = os.getenv('ACCESS_TOKEN')
PHONE_ID = os.getenv('PHONE_ID')
VERIFY_TOKEN = os.getenv('VERIFY_TOKEN', 'feria_equina_2026')
ADMIN_NUMBER = os.getenv('ADMIN_NUMBER', '573008781862') # Tu número

ASOCIACIONES = ["ASOCABA", "ASDECCA", "ACODESILLA", "ASDESILLA", "ASDECALDAS", "CRINES", "CABAQUIN", "ASOCCIDENTE", "CABALGAR", "ASOCABALLOS", "ASOPASO", "CASCO", "FEDEQUINAS"]

# --- 4. FUNCIONES DE ENVÍO A META ---
def enviar_mensaje(telefono, texto):
    url = f"https://graph.facebook.com/v18.0/{PHONE_ID}/messages"
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}", "Content-Type": "application/json"}
    data = {"messaging_product": "whatsapp", "to": telefono, "type": "text", "text": {"body": texto}}
    requests.post(url, json=data, headers=headers)

def enviar_botones(telefono, texto, botones):
    url = f"https://graph.facebook.com/v18.0/{PHONE_ID}/messages"
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}", "Content-Type": "application/json"}
    buttons_json = [{"type": "reply", "reply": {"id": b[0], "title": b[1][:20]}} for b in botones[:3]]
    data = {
        "messaging_product": "whatsapp", "to": telefono, "type": "interactive",
        "interactive": {"type": "button", "body": {"text": texto}, "action": {"buttons": buttons_json}}
    }
    requests.post(url, json=data, headers=headers)

# --- 5. LÓGICA DEL WEBHOOK ---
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

            estado = EstadoGlobal.query.first()

            # =======================================================
            # 👑 MÓDULO ADMINISTRADOR (Solo tu número)
            # =======================================================
            if msg_from == ADMIN_NUMBER:
                if msg_id.startswith("admin abrir "):
                    categoria = msg_input[12:].strip()
                    estado.categoria_activa = categoria
                    estado.apuestas_abiertas = True
                    db.session.commit()
                    
                    # BROADCAST: Avisar a todos los registrados
                    registrados = Usuario.query.filter(Usuario.paso_actual.in_(['finalizado', 'esperando'])).all()
                    for u in registrados:
                        u.paso_actual = 'pred_azul'
                        enviar_mensaje(u.telefono, f"🔔 *¡NUEVA CATEGORÍA ABIERTA!*\n\nCategoría: *{categoria}*\n\nIngresa tu predicción para el **1er Puesto (Cinta Azul 🔵)**:")
                    db.session.commit()
                    
                    enviar_mensaje(msg_from, f"🛠️ ADMIN: Categoría '{categoria}' abierta. Se notificó a {len(registrados)} usuarios.")
                    return jsonify({"status": "success"}), 200

                elif msg_id == "admin cerrar":
                    estado.apuestas_abiertas = False
                    db.session.commit()
                    enviar_mensaje(msg_from, "🛠️ ADMIN: Predicciones cerradas. Nadie más puede enviar pronósticos.")
                    return jsonify({"status": "success"}), 200

            # =======================================================
            # 🐴 FLUJO DE USUARIOS (Registro y Predicciones)
            # =======================================================

            # 1. TÉRMINOS
            if not user.acepto_terminos:
                if msg_id == "btn_acepto":
                    user.acepto_terminos = True
                    user.paso_actual = 'paso_2_nombre'
                    db.session.commit()
                    enviar_mensaje(msg_from, "✅ ¡Aceptado!\n\n1️⃣ ¿Cuál es tu *Nombre Completo*?")
                else:
                    enviar_botones(msg_from, "¡Bienvenido a la Feria Equina! 🐴\nPor favor acepta los Términos y Condiciones.", [("btn_acepto", "ACEPTO"), ("btn_no", "NO ACEPTO")])

            # 2. NOMBRE
            elif user.paso_actual == 'paso_2_nombre':
                user.nombre = msg_input
                user.paso_actual = 'paso_3_cedula'
                db.session.commit()
                enviar_mensaje(msg_from, f"Mucho gusto, {user.nombre}.\n\n2️⃣ Por favor, ingresa tu *Cédula*:")

            # 3. CÉDULA
            elif user.paso_actual == 'paso_3_cedula':
                user.cedula = msg_input
                user.paso_actual = 'paso_4_criador'
                db.session.commit()
                enviar_botones(msg_from, "3️⃣ ¿Eres criador de caballos?", [("btn_si", "SÍ"), ("btn_no", "NO")])

            # 4. CRIADOR
            elif user.paso_actual == 'paso_4_criador':
                if msg_id == "btn_si":
                    user.es_criador = "Sí"
                    user.paso_actual = 'paso_5_buscar_asoc'
                    db.session.commit()
                    enviar_mensaje(msg_from, "4️⃣ Escribe las iniciales de tu Asociación (Ej: *asd*, *caba*):")
                elif msg_id == "btn_no":
                    user.es_criador = "No"
                    # Transición a predicción si está abierta, si no, lo pone en espera
                    if estado.apuestas_abiertas:
                        user.paso_actual = 'pred_azul'
                        db.session.commit()
                        enviar_mensaje(msg_from, f"Registro completo. 🏇\n\n🏆 Categoría: *{estado.categoria_activa}*\n¿Quién ganará el **1er Puesto (Cinta Azul 🔵)**?")
                    else:
                        user.paso_actual = 'esperando'
                        db.session.commit()
                        enviar_mensaje(msg_from, "Registro completo. 🏇\n\nEn este momento no hay categorías abiertas. Te enviaremos un mensaje cuando comience la competencia.")

            # 5.A BUSCAR ASOCIACIÓN
            elif user.paso_actual == 'paso_5_buscar_asoc':
                query = msg_input.upper()
                resultados = [asoc for asoc in ASOCIACIONES if query in asoc]
                if resultados:
                    botones = [(res, res) for res in resultados[:3]]
                    user.paso_actual = 'paso_5_confirmar_asoc'
                    db.session.commit()
                    enviar_botones(msg_from, "Toca tu asociación para confirmar:", botones)
                else:
                    enviar_mensaje(msg_from, f"No encontré '{msg_input}'. Intenta otras iniciales:")

            # 5.B CONFIRMAR ASOCIACIÓN
            elif user.paso_actual == 'paso_5_confirmar_asoc':
                user.asociacion = msg_input
                user.paso_actual = 'paso_6_criadero'
                db.session.commit()
                enviar_mensaje(msg_from, f"Asociación *{user.asociacion}* registrada. ✅\n\n5️⃣ ¿Cuál es el nombre de tu *Criadero*?")

            # 6. CRIADERO
            elif user.paso_actual == 'paso_6_criadero':
                user.nombre_criadero = msg_input
                if estado.apuestas_abiertas:
                    user.paso_actual = 'pred_azul'
                    db.session.commit()
                    enviar_mensaje(msg_from, f"¡Criadero registrado! 🎉\n\n🏆 Categoría: *{estado.categoria_activa}*\n¿Quién ganará el **1er Puesto (Cinta Azul 🔵)**?")
                else:
                    user.paso_actual = 'esperando'
                    db.session.commit()
                    enviar_mensaje(msg_from, "¡Criadero registrado! 🎉\n\nPor ahora no hay categorías abiertas. Te avisaremos cuando arranquen.")

            # --- MÓDULO DE PREDICCIONES (LAS 5 CINTAS) ---
            elif user.paso_actual == 'pred_azul' and estado.apuestas_abiertas:
                user.pred_azul = msg_input
                user.paso_actual = 'pred_roja'
                db.session.commit()
                enviar_mensaje(msg_from, "¿Y para el **2do Puesto (Cinta Roja 🔴)**?")

            elif user.paso_actual == 'pred_roja' and estado.apuestas_abiertas:
                user.pred_roja = msg_input
                user.paso_actual = 'pred_amarilla'
                db.session.commit()
                enviar_mensaje(msg_from, "¿Para el **3er Puesto (Cinta Amarilla 🟡)**?")

            elif user.paso_actual == 'pred_amarilla' and estado.apuestas_abiertas:
                user.pred_amarilla = msg_input
                user.paso_actual = 'pred_verde'
                db.session.commit()
                enviar_mensaje(msg_from, "¿Para el **4to Puesto (Cinta Verde 🟢)**?")

            elif user.paso_actual == 'pred_verde' and estado.apuestas_abiertas:
                user.pred_verde = msg_input
                user.paso_actual = 'pred_blanca'
                db.session.commit()
                enviar_mensaje(msg_from, "Por último, ¿para el **5to Puesto (Cinta Blanca ⚪)**?")

            elif user.paso_actual == 'pred_blanca' and estado.apuestas_abiertas:
                user.pred_blanca = msg_input
                user.paso_actual = 'finalizado'
                db.session.commit()
                enviar_mensaje(msg_from, "🏆 ¡Tus predicciones para los 5 puestos están guardadas!\n\nPronto el administrador dará el veredicto.")

            elif user.paso_actual == 'finalizado' or not estado.apuestas_abiertas:
                enviar_mensaje(msg_from, "🐴 Ya estás registrado. Atento a los anuncios de la pista.")

        return jsonify({"status": "success"}), 200
    except Exception as e:
        print(f"❌ ERROR: {e}", flush=True)
        return jsonify({"status": "error"}), 500

@app.route('/')
def home(): return "Bot Operativo 🐴", 200

if __name__ == "__main__":
    app.run(port=10000)