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

class EstadoGlobal(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    categoria_activa = db.Column(db.String(100), default="Ninguna")
    tipo_competencia = db.Column(db.String(20), default="regular") # 'regular' o 'especial'
    apuestas_abiertas = db.Column(db.Boolean, default=False)

class Usuario(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    telefono = db.Column(db.String(20), unique=True, nullable=False)
    rol = db.Column(db.String(20), default='aficionado') # 'aficionado' (x1) o 'caballista' (x2)
    paso_actual = db.Column(db.String(50), default='inicio')
    acepto_terminos = db.Column(db.Boolean, default=False)
    
    # Datos de Registro
    nombre = db.Column(db.String(100))
    cedula = db.Column(db.String(20))
    es_criador = db.Column(db.String(10))
    asociacion = db.Column(db.String(100))
    nombre_criadero = db.Column(db.String(100))
    
    # Dinámica de Competencia y Puntos
    prediccion_actual = db.Column(db.String(200)) # Guarda "14,5,22,8,1"
    puntos_ronda = db.Column(db.Integer, default=0)
    puntos_totales = db.Column(db.Integer, default=0)
    trivia_correctas = db.Column(db.Integer, default=0)

# 🚨 AUTO-MIGRACIÓN INTELIGENTE (Soluciona el error de Render)
with app.app_context():
    try:
        # Intentamos leer la BD. Si faltan columnas, esto lanzará un error.
        EstadoGlobal.query.first()
        Usuario.query.first()
    except Exception:
        # Si da error, limpiamos la transacción, borramos la BD vieja y preparamos el terreno
        db.session.rollback()
        db.drop_all()
        print("🔄 Detectada BD antigua. Reconstruyendo estructura...", flush=True)

    # Creamos las tablas con la estructura nueva y perfecta
    db.create_all()
    
    # Nos aseguramos de que exista el estado global
    if not EstadoGlobal.query.first():
        db.session.add(EstadoGlobal())
        db.session.commit()
    print("✅ BASE DE DATOS Y MOTOR DE PUNTOS INICIALIZADOS", flush=True)

# --- 3. VARIABLES DE ENTORNO ---
ACCESS_TOKEN = os.getenv('ACCESS_TOKEN')
PHONE_ID = os.getenv('PHONE_ID')
VERIFY_TOKEN = os.getenv('VERIFY_TOKEN', 'feria_equina_2026')
ADMIN_NUMBER = os.getenv('ADMIN_NUMBER', '573008781862')

ASOCIACIONES = ["ASOCABA", "ASDECCA", "ACODESILLA", "ASDESILLA", "ASDECALDAS", "CRINES", "CABAQUIN", "ASOCCIDENTE", "CABALGAR", "ASOCABALLOS", "ASOPASO", "CASCO", "FEDEQUINAS"]

PUNTOS_REGULAR = [10, 8, 6, 4, 2]
PUNTOS_ESPECIAL = [14, 12, 10, 8, 6, 4, 2]

# --- 4. FUNCIONES DE ENVÍO ---
def enviar_mensaje(telefono, texto):
    url = f"https://graph.facebook.com/v18.0/{PHONE_ID}/messages"
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}", "Content-Type": "application/json"}
    data = {"messaging_product": "whatsapp", "to": telefono, "type": "text", "text": {"body": texto}}
    requests.post(url, json=data, headers=headers)

def enviar_botones(telefono, texto, botones):
    url = f"https://graph.facebook.com/v18.0/{PHONE_ID}/messages"
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}", "Content-Type": "application/json"}
    buttons_json = [{"type": "reply", "reply": {"id": b[0], "title": b[1][:20]}} for b in botones[:3]]
    data = {"messaging_product": "whatsapp", "to": telefono, "type": "interactive", "interactive": {"type": "button", "body": {"text": texto}, "action": {"buttons": buttons_json}}}
    requests.post(url, json=data, headers=headers)

# --- 5. LÓGICA DEL WEBHOOK ---
@app.route('/webhook', methods=['GET'])
def verificar():
    if request.args.get('hub.verify_token') == VERIFY_TOKEN: return request.args.get('hub.challenge'), 200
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
            # 👑 PANEL DE ADMINISTRADOR (SOLO TU NÚMERO)
            # =======================================================
            if msg_from == ADMIN_NUMBER and msg_id.startswith("admin"):
                
                # 1. ASCENDER A VIP
                if msg_id.startswith("admin ascender"):
                    tel_vip = msg_input[14:].strip()
                    u_vip = Usuario.query.filter_by(telefono=tel_vip).first()
                    if u_vip:
                        u_vip.rol = 'caballista'
                        db.session.commit()
                        enviar_mensaje(tel_vip, "🌟 *¡FELICIDADES!* 🌟\nTu cuenta ha sido ascendida a **CABALLISTA VIP**.\nA partir de ahora, todos tus puntos se multiplicarán x2.")
                        enviar_mensaje(msg_from, f"✅ Usuario {tel_vip} ascendido a CABALLISTA.")
                    else:
                        enviar_mensaje(msg_from, "❌ Usuario no encontrado.")
                    return jsonify({"status": "success"}), 200

                # 2. ABRIR COMPETENCIA
                elif msg_id.startswith("admin abrir regular") or msg_id.startswith("admin abrir especial"):
                    partes = msg_input.split(" ", 3)
                    if len(partes) < 4:
                        enviar_mensaje(msg_from, "⚠️ Usa: admin abrir [regular/especial] [Nombre de Categoría]")
                        return jsonify({"status": "success"}), 200
                    
                    tipo = partes[2].lower()
                    categoria = partes[3]
                    estado.tipo_competencia = tipo
                    estado.categoria_activa = categoria
                    estado.apuestas_abiertas = True
                    db.session.commit()
                    
                    req_nums = 5 if tipo == "regular" else 7
                    mensaje_cast = f"🏆 *¡COMPETENCIA ABIERTA!*\n\n🐎 *{categoria}*\n\nEnvía tu pronóstico escribiendo **SOLO LOS NÚMEROS** de las paletas separados por comas. Prepara **{req_nums} posiciones**.\n\n👉 Ejemplo: "
                    mensaje_cast += "14, 5, 22, 8, 1" if tipo == "regular" else "14, 5, 22, 8, 1, 9, 11"
                    
                    registrados = Usuario.query.filter(Usuario.paso_actual.in_(['esperando', 'recibiendo_prediccion', 'finalizado'])).all()
                    for u in registrados:
                        u.paso_actual = 'recibiendo_prediccion'
                        u.prediccion_actual = ""
                        enviar_mensaje(u.telefono, mensaje_cast)
                    db.session.commit()
                    enviar_mensaje(msg_from, f"✅ Abierta: {categoria} ({tipo}). Notificados: {len(registrados)} usuarios.")
                    return jsonify({"status": "success"}), 200

                # 3. CERRAR COMPETENCIA
                elif msg_id == "admin cerrar":
                    estado.apuestas_abiertas = False
                    db.session.commit()
                    enviar_mensaje(msg_from, "🔒 Apuestas cerradas correctamente.")
                    
                    usuarios_activos = Usuario.query.filter_by(paso_actual='recibiendo_prediccion').all()
                    for u in usuarios_activos:
                        enviar_mensaje(u.telefono, "🔒 La pista se ha cerrado. Ya no se reciben más pronósticos para esta categoría. ¡Atento a los resultados oficiales!")
                    return jsonify({"status": "success"}), 200

                # 4. VEREDICTO Y REPARTO DE PUNTOS
                elif msg_id.startswith("admin veredicto"):
                    res_oficial = msg_input[15:].strip().split(',')
                    res_oficial = [r.strip() for r in res_oficial]
                    
                    tabla_puntos = PUNTOS_REGULAR if estado.tipo_competencia == 'regular' else PUNTOS_ESPECIAL
                    participantes = Usuario.query.filter(Usuario.prediccion_actual.isnot(None), Usuario.prediccion_actual != "").all()
                    
                    for u in participantes:
                        pred_usuario = [p.strip() for p in u.prediccion_actual.split(',')]
                        puntos_ganados = 0
                        
                        # Comparar el orden exacto de los números
                        for i in range(min(len(pred_usuario), len(res_oficial), len(tabla_puntos))):
                            if pred_usuario[i] == res_oficial[i]:
                                puntos_ganados += tabla_puntos[i]
                                
                        # Multiplicador VIP (x2 para Caballistas)
                        if u.rol == 'caballista':
                            puntos_ganados *= 2
                            
                        u.puntos_ronda = puntos_ganados
                        u.puntos_totales += puntos_ganados
                        u.prediccion_actual = "" 
                        u.paso_actual = 'esperando'
                        
                        enviar_mensaje(u.telefono, f"🏁 *RESULTADOS OFICIALES*\nCategoría: {estado.categoria_activa}\n\n🏆 Obtuviste: *{puntos_ganados} pts* en esta ronda.\nTu acumulado total es: *{u.puntos_totales} pts*.\n\nRol actual: {u.rol.upper()}")
                    
                    db.session.commit()
                    enviar_mensaje(msg_from, f"✅ Veredicto aplicado. Puntos calculados para {len(participantes)} usuarios participantes.")
                    return jsonify({"status": "success"}), 200

                # 5. LANZAR TRIVIA CON FILTRO DINÁMICO
                elif msg_id.startswith("admin trivia"):
                    try:
                        umbral = int(msg_input[12:].strip())
                        # FILTRO: Solo trae usuarios con puntaje mayor o igual al umbral que definiste
                        elegibles = Usuario.query.filter(Usuario.puntos_totales >= umbral).all()
                        
                        for u in elegibles:
                            u.paso_actual = 'trivia_q1'
                            u.trivia_correctas = 0
                            enviar_botones(u.telefono, "🧠 *¡TRIVIA DE EXPERTOS!*\nTe ganaste el derecho a participar.\n\nPregunta 1: ¿Cuál es el andar característico que posee 4 tiempos isócronos?", [("t1_fino", "Paso Fino"), ("t1_trocha", "Trocha"), ("t1_trote", "Trote")])
                        db.session.commit()
                        
                        enviar_mensaje(msg_from, f"✅ Trivia lanzada exitosamente a {len(elegibles)} usuarios que cumplen el requisito de {umbral} o más puntos.")
                    except:
                        enviar_mensaje(msg_from, "⚠️ Error. Usa el comando así: admin trivia [puntos_minimos] (Ejemplo: admin trivia 20)")
                    return jsonify({"status": "success"}), 200

            # =======================================================
            # 🐎 FLUJO DE USUARIOS (Registro, Predicción y Trivia)
            # =======================================================

            # REGISTRO Y PERFIL (Pasos 1 al 6)
            if not user.acepto_terminos:
                if msg_id == "btn_acepto":
                    user.acepto_terminos = True
                    user.paso_actual = 'paso_2_nombre'
                    db.session.commit()
                    enviar_mensaje(msg_from, "✅ ¡Aceptado!\n\n1️⃣ ¿Cuál es tu *Nombre Completo*?")
                else:
                    enviar_botones(msg_from, "¡Bienvenido a la Feria! 🐴\nPor favor, acepta los Términos y Condiciones:", [("btn_acepto", "ACEPTO"), ("btn_no", "NO ACEPTO")])

            elif user.paso_actual == 'paso_2_nombre':
                user.nombre = msg_input
                user.paso_actual = 'paso_3_cedula'
                db.session.commit()
                enviar_mensaje(msg_from, f"Mucho gusto, {user.nombre}.\n\n2️⃣ Ingresa tu *Cédula*:")

            elif user.paso_actual == 'paso_3_cedula':
                user.cedula = msg_input
                user.paso_actual = 'paso_4_criador'
                db.session.commit()
                enviar_botones(msg_from, "3️⃣ ¿Eres criador?", [("btn_si", "SÍ"), ("btn_no", "NO")])

            elif user.paso_actual == 'paso_4_criador':
                if msg_id == "btn_si":
                    user.es_criador = "Sí"
                    user.paso_actual = 'paso_5_buscar_asoc'
                    db.session.commit()
                    enviar_mensaje(msg_from, "4️⃣ Escribe las iniciales de tu Asociación (Ej: asd):")
                else:
                    user.es_criador = "No"
                    user.paso_actual = 'esperando'
                    db.session.commit()
                    enviar_mensaje(msg_from, "Registro listo como Aficionado. 🏇\nSerás notificado cuando el administrador inicie la competencia.")

            elif user.paso_actual == 'paso_5_buscar_asoc':
                query = msg_input.upper()
                resultados = [asoc for asoc in ASOCIACIONES if query in asoc]
                if resultados:
                    botones = [(res, res) for res in resultados[:3]]
                    user.paso_actual = 'paso_5_confirmar_asoc'
                    db.session.commit()
                    enviar_botones(msg_from, "Confirma tu asociación:", botones)
                else:
                    enviar_mensaje(msg_from, f"No encontré '{msg_input}'. Intenta otra vez:")

            elif user.paso_actual == 'paso_5_confirmar_asoc':
                user.asociacion = msg_input
                user.paso_actual = 'paso_6_criadero'
                db.session.commit()
                enviar_mensaje(msg_from, f"✅ Registrada.\n\n5️⃣ ¿Cuál es el nombre de tu *Criadero*?")

            elif user.paso_actual == 'paso_6_criadero':
                user.nombre_criadero = msg_input
                user.paso_actual = 'esperando'
                db.session.commit()
                enviar_mensaje(msg_from, "Registro oficial listo. 🎉\nQuedas a la espera del llamado a pista.")

            # ENVIANDO PREDICCIONES
            elif user.paso_actual == 'recibiendo_prediccion':
                if not estado.apuestas_abiertas:
                    enviar_mensaje(msg_from, "Las apuestas para esta categoría ya fueron cerradas. 🔒")
                else:
                    nums = [n.strip() for n in msg_input.split(',')]
                    largo_req = 5 if estado.tipo_competencia == 'regular' else 7
                    
                    # Validar que mandó la cantidad correcta y que son números
                    if len(nums) != largo_req or not all(n.isdigit() for n in nums):
                        enviar_mensaje(msg_from, f"⚠️ Error de formato.\nDebes enviar exactamente **{largo_req} números** separados por comas.\nEjemplo: 1, 2, 3, 4, 5" + (", 6, 7" if largo_req == 7 else ""))
                    else:
                        user.prediccion_actual = msg_input
                        user.paso_actual = 'esperando'
                        db.session.commit()
                        enviar_mensaje(msg_from, "✅ ¡Pronóstico recibido y asegurado! Mucha suerte.")

            # SISTEMA DE TRIVIA CONDICIONADA AL ROL
            elif user.paso_actual == 'trivia_q1':
                if msg_id == "t1_fino": user.trivia_correctas += 1
                user.paso_actual = 'trivia_q2'
                db.session.commit()
                enviar_botones(msg_from, "Pregunta 2: ¿De qué color es la cinta otorgada al Primer Puesto?", [("t2_azul", "Azul"), ("t2_roja", "Roja"), ("t2_verde", "Verde")])

            elif user.paso_actual == 'trivia_q2':
                if msg_id == "t2_azul": user.trivia_correctas += 1
                user.paso_actual = 'trivia_q3'
                db.session.commit()
                enviar_botones(msg_from, "Pregunta 3: ¿Qué andar se ejecuta en dos tiempos por diagonales?", [("t3_trocha", "Trocha"), ("t3_trote", "Trote"), ("t3_fino", "Paso Fino")])

            elif user.paso_actual == 'trivia_q3':
                if msg_id == "t3_trocha": user.trivia_correctas += 1
                
                # REGLAS ESTRICTAS DE TRIVIA SEGÚN ROL
                ganador = False
                puntos_extra = 0
                
                # Aficionado: Exigencia Perfecta (3/3)
                if user.rol == 'aficionado' and user.trivia_correctas == 3:
                    ganador = True
                    puntos_extra = 10
                # VIP Caballista: Margen de error (2/3 o 3/3) y doble puntaje
                elif user.rol == 'caballista' and user.trivia_correctas >= 2:
                    ganador = True
                    puntos_extra = 20

                user.paso_actual = 'esperando'
                if ganador:
                    user.puntos_totales += puntos_extra
                    enviar_mensaje(msg_from, f"🎉 ¡EXCELENTE!\nAcertaste {user.trivia_correctas}/3 preguntas.\nComo eres *{user.rol.upper()}*, ganaste *+{puntos_extra} pts*.\n\nTotal acumulado: {user.puntos_totales} pts.")
                else:
                    enviar_mensaje(msg_from, f"Lo siento, acertaste {user.trivia_correctas}/3.\nLa regla para tu nivel ({user.rol.upper()}) requiere mayor precisión. No sumas puntos extra esta vez.")
                db.session.commit()

            # ESTADO DE REPOSO
            elif user.paso_actual == 'esperando':
                if msg_from != ADMIN_NUMBER:
                    enviar_mensaje(msg_from, "🐴 Estás en la gradería. Espera a que el anunciador abra una categoría o envíe una trivia.")

        return jsonify({"status": "success"}), 200
    except Exception as e:
        print(f"❌ ERROR CRÍTICO: {e}", flush=True)
        return jsonify({"status": "error"}), 500

@app.route('/')
def home(): return "Motor Equino Live 🐴", 200

if __name__ == "__main__":
    app.run(port=10000)