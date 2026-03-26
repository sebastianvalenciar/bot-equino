from config import Config
from models import db, Usuario
from logic.admin import handle_admin_command
from logic.registro import handle_reg_flow
from logic.prediccion import handle_pred_flow
from logic.trivia import handle_triv_flow

def handle_message(data):
    try:
        msg_from, msg_input, msg_id = _parse_incoming_message(data)
        if not msg_from: return
        user = _get_or_create_user(msg_from)
        procesado = False
        if msg_input.lower().startswith("admin ") and msg_from == Config.ADMIN_NUMBER:
            procesado = handle_admin_command(msg_from, msg_input, msg_id, user.paso_actual)
        if not procesado:
            procesado = _handle_user_flow(msg_from, msg_input, msg_id, user)
        if not procesado:
            from services.whatsapp import enviar_mensaje
            enviar_mensaje(msg_from, "Comando no reconocido.")
    except Exception as e:
        db.session.rollback()

def _handle_user_flow(msg_from, msg_input, msg_id, user):
    step = user.paso_actual
    if step.startswith("reg_"): return handle_reg_flow(msg_from, msg_input, msg_id, user)
    if step.startswith("pred_"): return handle_pred_flow(msg_from, msg_input, msg_id, user)
    if step.startswith("triv_"): return handle_triv_flow(msg_from, msg_input, msg_id, user)
    return False

def _get_or_create_user(phone):
    user = Usuario.query.filter_by(telefono=phone).first()
    if not user:
        user = Usuario(telefono=phone, paso_actual="reg_terminos")
        db.session.add(user)
        db.session.commit()
    return user

def _parse_incoming_message(data):
    try:
        msg = data['entry'][0]['changes'][0]['value']['messages'][0]
        return msg.get('from'), msg.get('text', {}).get('body', ''), msg.get('id')
    except: return None, None, None