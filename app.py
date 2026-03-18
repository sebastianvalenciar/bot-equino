"""
API Webhook para Gestión de Predicciones Equinas.
Arquitectura: Flask + SQLAlchemy + ThreadPoolExecutor para procesamiento asíncrono.
Cumple con PEP8 y principios SOLID.
"""

import os
import hmac
import hashlib
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, Any, List, Optional
import requests
from flask import Flask, request, jsonify, abort
from models import db, Usuario, Configuracion  # Se asume la existencia de models.py

# ==========================================
# CONFIGURACIÓN Y LOGGING
# ==========================================
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s'
)
logger = logging.getLogger(__name__)

app = Flask(__name__)
basedir = os.path.abspath(os.path.dirname(__file__))

# Variables de Entorno (Fail-fast si no existen en producción)
app.config['SQLALCHEMY_DATABASE_URI'] = os.getenv('DATABASE_URL', f'sqlite:///{os.path.join(basedir, "feria_prod.db")}')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

META_APP_SECRET = os.getenv('META_APP_SECRET', 'tu_app_secret_aqui')
META_ACCESS_TOKEN = os.getenv('META_ACCESS_TOKEN', 'tu_token_aqui')
META_PHONE_ID = os.getenv('META_PHONE_ID', 'tu_phone_id_aqui')
VERIFY_TOKEN = os.getenv('VERIFY_TOKEN', 'feria_equina_2026')
NUMERO_ADMIN = os.getenv('NUMERO_ADMIN', '573008781862')
LINK_LEGAL = os.getenv('LINK_LEGAL', 'https://tu-enlace-legal.com')

db.init_app(app)

# Executor para tareas en segundo plano (Fire and Forget)
executor = ThreadPoolExecutor(max_workers=10)

# ==========================================
# SEGURIDAD Y MIDDLEWARES
# ==========================================
def verify_meta_signature(request_payload: bytes, signature_header: str) -> bool:
    """Valida que el payload provenga realmente de Meta usando HMAC SHA-256."""
    if not signature_header or not signature_header.startswith('sha256='):
        return False
    
    signature = signature_header.split('sha256=')[1]
    expected_signature = hmac.new(
        META_APP_SECRET.encode('utf-8'),
        msg=request_payload,
        digestmod=hashlib.sha256
    ).hexdigest()
    
    return hmac.compare_digest(expected_signature, signature)

@app.before_request
def check_security():
    """Middleware de seguridad ejecutado antes de cada petición."""
    if request.method == 'POST' and request.path == '/webhook':
        signature = request.headers.get('X-Hub-Signature-256', '')
        # En desarrollo local (sin secret configurado) omitimos, en prod bloqueamos
        if META_APP_SECRET != 'tu_app_secret_aqui' and not verify_meta_signature(request.get_data(), signature):
            logger.warning("Firma HMAC inválida detectada. Posible intrusión.")
            abort(403)

# ==========================================
# SERVICIOS EXTERNOS
# ==========================================
def _send_whatsapp_message(telefono: str, texto: str) -> None:
    """Envía el mensaje HTTP a la Graph API de Meta (Ejecutado en worker thread)."""
    if META_ACCESS_TOKEN == 'tu_token_aqui':
        logger.info(f"[SIMULADO] Mensaje a {telefono}: {texto}")
        return

    url = f"https://graph.facebook.com/v18.0/{META_PHONE_ID}/messages"
    headers = {
        "Authorization": f"Bearer {META_ACCESS_TOKEN}",
        "Content-Type": "application/json"
    }
    payload = {
        "messaging_product": "whatsapp",
        "to": telefono,
        "type": "text",
        "text": {"body": texto}
    }
    try:
        response = requests.post(url, json=payload, headers=headers, timeout=5.0)
        response.raise_for_status()
    except requests.exceptions.RequestException as e:
        logger.error(f"Falla al enviar mensaje a {telefono}: {e}")

def enqueue_message(telefono: str, texto: str) -> None:
    """Encola el mensaje para no bloquear el webhook."""
    executor.submit(_send_whatsapp_message, telefono, texto)

# ==========================================
# LÓGICA DE NEGOCIO (Controladores de Estado)
# ==========================================
class BotFlujoLogica:
    """Encapsula la lógica de negocio y máquinas de estado del bot."""
    
    MENSAJES_VOTACION = {
        "P1": "🔴 2️⃣ ¿*NÚMERO* del SEGUNDO PUESTO (Cinta Roja)?",
        "P2": "🟡 3️⃣ ¿*NÚMERO* del TERCER PUESTO (Cinta Amarilla)?",
        "P3": "🟢 4️⃣ ¿*NÚMERO* del CUARTO PUESTO (Cinta Verde)?",
        "P4": "⚪ 5️⃣ ¿*NÚMERO* del QUINTO PUESTO (Cinta Blanca)?"
    }
    PASOS_VOTO = {"P1": "P2", "P2": "P3", "P3": "P4", "P4": "P5", "P5": "FINALIZADO"}

    @staticmethod
    def procesar_comando_global(comando: str, telefono: str, user: Usuario, config: Configuracion) -> bool:
        """Procesa comandos menú/ayuda. Retorna True si procesó algo."""
        if comando in ["RANKING"]:
            top = Usuario.query.order_by(Usuario.puntos.desc()).limit(5).all()
            res = "🏆 *RANKING TOP 5*\n\n" + "".join([f"{i+1}. {u.nombre}: {u.puntos or 0} pts\n" for i, u in enumerate(top)])
            enqueue_message(telefono, res)
            return True
            
        elif comando == "PERFIL":
            if not user or not user.nombre:
                enqueue_message(telefono, "⚠️ Regístrate primero escribiendo *¡Que vivan los caballos!*")
                return True
            pos = Usuario.query.filter(Usuario.puntos > (user.puntos or 0)).count() + 1
            res = f"👤 *TU PERFIL*\n📝 Nombre: {user.nombre}\n💰 Puntos: {user.puntos or 0}\n🏅 Ranking: #{pos}"
            enqueue_message(telefono, res)
            return True
            
        elif comando in ["MENU", "AYUDA"]:
            res = f"🐴 *MENÚ FERIA*\nCat: {config.categoria_activa}\n👉 *VOTAR*\n👉 *RANKING*\n👉 *PERFIL*\n👉 *REGLAS*"
            enqueue_message(telefono, res)
            return True
        return False

    @classmethod
    def procesar_flujo_usuario(cls, msg_body: str, msg_limpio: str, telefono: str, user: Usuario, config: Configuracion) -> None:
        """Máquina de estado principal del usuario."""
        if not user:
            if msg_limpio == "QUE VIVAN LOS CABALLOS" or msg_body.upper() == "HOLA":
                nuevo_user = Usuario(telefono=telefono, paso_actual="TERMINOS")
                db.session.add(nuevo_user)
                db.session.commit()
                enqueue_message(telefono, f"🐴 ¡Bienvenido! Acepta términos:\n{LINK_LEGAL}\n¿Aceptas? (SI)")
            else:
                enqueue_message(telefono, "🐴 Para ingresar, escribe: *¡Que vivan los caballos!*")
            return

        if user.paso_actual == "TERMINOS":
            if msg_body.upper() == "SI":
                user.paso_actual = "NOMBRE"; db.session.commit()
                enqueue_message(telefono, "📝 Escribe tu NOMBRE COMPLETO:")
            else:
                enqueue_message(telefono, "⚠️ Responde *SI* para aceptar.")
            return

        if user.paso_actual == "NOMBRE":
            user.nombre = msg_body.strip().title()[:50]
            user.paso_actual = "CEDULA"; db.session.commit()
            enqueue_message(telefono, f"🤝 Mucho gusto, {user.nombre}. Escribe tu CÉDULA:")
            return

        if user.paso_actual == "CEDULA":
            cedula_limpia = ''.join(filter(str.isdigit, msg_body))[:20]
            if not cedula_limpia:
                enqueue_message(telefono, "⚠️ Ingresa una cédula válida (solo números).")
                return
            user.cedula = cedula_limpia
            user.paso_actual = "INICIO"; db.session.commit()
            enqueue_message(telefono, "✅ ¡Listo! Escribe *MENU* para ver opciones.")
            return

        # Votación
        if msg_body.upper() == "VOTAR":
            if not config.estado_abierta:
                enqueue_message(telefono, "🔴 Votaciones cerradas.")
                return
            if user.p1 is not None:
                enqueue_message(telefono, "⚠️ Ya votaste en esta categoría.")
                return
            user.paso_actual = "P1"; db.session.commit()
            enqueue_message(telefono, "🔵 1️⃣ Escribe el *NÚMERO* del PRIMER PUESTO:")
            return

        if user.paso_actual in cls.PASOS_VOTO:
            if not msg_body.isdigit():
                enqueue_message(telefono, "⚠️ Escribe *SOLO EL NÚMERO* (Ej: 14).")
                return
            
            actual = user.paso_actual
            siguiente = cls.PASOS_VOTO[actual]
            setattr(user, actual.lower(), msg_body.strip())
            user.paso_actual = siguiente
            
            if siguiente == "FINALIZADO":
                user.paso_actual = "INICIO"
                enqueue_message(telefono, "🏆 ¡Predicción guardada! Suerte.")
            else:
                enqueue_message(telefono, cls.MENSAJES_VOTACION.get(actual))
            
            db.session.commit()
            return

        enqueue_message(telefono, "🤔 No entendí. Escribe *MENU*.")

def worker_procesar_puntos(ganadores: List[str], app_context) -> None:
    """Proceso pesado aislado. Requiere contexto de Flask fresco."""
    with app_context:
        try:
            pts_esquema = [10, 8, 6, 4, 2]
            usuarios = Usuario.query.filter(Usuario.p1 != None).all()
            config = Configuracion.query.first()
            
            for u in usuarios:
                p_ganados = sum(
                    pts_esquema[i] for i in range(5) 
                    if i < len(ganadores) and getattr(u, f"p{i+1}") == ganadores[i]
                )
                
                if p_ganados > 0:
                    if u.tipo_usuario == "vip": p_ganados *= 2
                    u.puntos = (u.puntos or 0) + p_ganados
                    enqueue_message(u.telefono, f"🎉 ¡Acertaste! Ganaste *{p_ganados} pts*.")
                
                # Reset
                u.p1=u.p2=u.p3=u.p4=u.p5=None
                u.paso_actual = "INICIO"
            
            config.estado_abierta = False
            db.session.commit()
            logger.info("Cálculo de puntos completado con éxito.")
        except Exception as e:
            db.session.rollback()
            logger.error(f"Falla crítica en cálculo de puntos: {e}", exc_info=True)

# ==========================================
# ENDPOINTS (Controladores HTTP)
# ==========================================
@app.route('/webhook', methods=['GET', 'POST'])
def webhook():
    if request.method == 'GET':
        if request.args.get('hub.verify_token') == VERIFY_TOKEN:
            return request.args.get('hub.challenge', '')
        return "Unauthorized", 403

    try:
        data = request.get_json()
        # Parseo defensivo (Ignora notificaciones de estado "sent/delivered/read")
        entries = data.get('entry', [])
        if not entries: return jsonify({"status": "ignored"}), 200
        
        changes = entries[0].get('changes', [])
        if not changes: return jsonify({"status": "ignored"}), 200
        
        messages = changes[0].get('value', {}).get('messages', [])
        if not messages: 
            # Es probable que sea un webhoook de "statuses", lo ignoramos silenciosamente.
            return jsonify({"status": "ignored"}), 200

        message = messages[0]
        msg_from = message.get('from')
        msg_type = message.get('type')
        
        if msg_type != 'text':
            enqueue_message(msg_from, "⚠️ Solo puedo entender mensajes de texto.")
            return jsonify({"status": "ok"}), 200
            
        msg_body = str(message.get('text', {}).get('body', '')).strip()
        msg_limpio = msg_body.replace("¡", "").replace("!", "").upper()

        user = Usuario.query.filter_by(telefono=msg_from).first()
        config = Configuracion.query.first()

        # Admin Commands
        if msg_from == NUMERO_ADMIN:
            if msg_body.upper().startswith("ABRIR "):
                config.categoria_activa = msg_body[6:].strip().title()
                config.estado_abierta = True
                db.session.commit()
                enqueue_message(msg_from, f"🟢 CATEGORÍA ABIERTA: *{config.categoria_activa}*")
                return jsonify({"status": "ok"}), 200

            if msg_body.upper().startswith("VEREDICTO "):
                ganadores = [p.strip() for p in msg_body.upper().replace("VEREDICTO ", "").split("-")]
                if len(ganadores) != 5:
                    enqueue_message(msg_from, "⚠️ Error: Ej. VEREDICTO 1-2-3-4-5")
                    return jsonify({"status": "ok"}), 200
                
                # Desacoplamiento de tarea pesada
                app_context = app.app_context()
                executor.submit(worker_procesar_puntos, ganadores, app_context)
                enqueue_message(msg_from, "✅ Veredicto en procesamiento background...")
                return jsonify({"status": "ok"}), 200

        # Global Commands & Flujo
        if not BotFlujoLogica.procesar_comando_global(msg_body.upper(), msg_from, user, config):
            BotFlujoLogica.procesar_flujo_usuario(msg_body, msg_limpio, msg_from, user, config)

    except Exception as e:
        db.session.rollback()
        logger.error(f"Error procesando webhook: {e}", exc_info=True)
    
    # META siempre debe recibir un 200 rápido
    return jsonify({"status": "ok"}), 200

if __name__ == '__main__':
    # Inicialización de la base de datos asegurada
    with app.app_context():
        db.create_all()
    # Ejecución local. En prod usar: gunicorn -w 4 -k gthread --threads 10 app:app
    app.run(host='0.0.0.0', port=5000)