from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from config import Config
from models import db, Usuario
from logic.admin import handle_admin_command
from logic.menu import handle_menu_flow
from logic.registro import handle_reg_flow
from logic.prediccion import handle_pred_flow
from logic.trivia import handle_triv_flow
from services.whatsapp import enviar_mensaje

_FALLBACK_TEMPLATE = (
    "No entendí tu mensaje para el paso {paso}. Intenta de nuevo o escribe ayuda"
)


def handle_message(data: Dict[str, Any]) -> Dict[str, str]:
    """
    Procesa el payload del webhook. Siempre devuelve un dict apto para responder 200 OK
    a Meta (evita reintentos infinitos ante errores internos).
    """
    try:
        parsed = _parse_incoming_message(data)
        if parsed is None:
            return {"status": "success", "note": "no_message"}

        msg_from, msg_input, msg_id = parsed
        if not msg_from:
            return {"status": "success", "note": "missing_sender"}

        user = _get_or_create_user(msg_from)

        procesado = False

        if _is_admin_text(msg_input, msg_from):
            procesado = handle_admin_command(
                msg_from, msg_input, msg_id, user.paso_actual or ""
            )

        if not procesado:
            procesado = _handle_user_flow(msg_from, msg_input, msg_id, user)

        if not procesado:
            paso_actual = user.paso_actual or "(sin paso)"
            enviar_mensaje(
                msg_from,
                _FALLBACK_TEMPLATE.format(paso=paso_actual),
            )

        return {"status": "success"}
    except Exception as exc:
        db.session.rollback()
        print(f"handler.handle_message: {exc}", flush=True)
        # Respuesta consistente: Meta debe recibir 200 para no reintentar en bucle.
        return {"status": "success", "note": "error_logged"}


def _is_admin_text(msg_input: str, msg_from: str) -> bool:
    if not msg_from or Config.ADMIN_NUMBER is None:
        return False
    if msg_from != Config.ADMIN_NUMBER:
        return False
    text = (msg_input or "").strip().lower()
    return text.startswith("admin ")


_MENU_STATES = {"menu_principal", "ver_ranking", "triv_inicio", "pred_inicio"}


def _handle_user_flow(
    msg_from: str, msg_input: str, msg_id: str, user: Usuario
) -> bool:
    step = user.paso_actual or ""

    # Estados del menú se comprueban antes que los prefijos para evitar que
    # triv_inicio / pred_inicio sean capturados por las rutas triv_ / pred_.
    if step in _MENU_STATES:
        return bool(handle_menu_flow(msg_from, msg_input, msg_id, user))
    if step.startswith("reg_"):
        return bool(handle_reg_flow(msg_from, msg_input, msg_id, user))
    if step.startswith("pred_"):
        return bool(handle_pred_flow(msg_from, msg_input, msg_id, user))
    if step.startswith("triv_"):
        return bool(handle_triv_flow(msg_from, msg_input, msg_id, user))
    return False


def _get_or_create_user(phone: str) -> Usuario:
    user = Usuario.query.filter_by(telefono=phone).first()
    if not user:
        user = Usuario(telefono=phone, paso_actual="reg_terminos")
        db.session.add(user)
        db.session.commit()
    return user


def _parse_incoming_message(
    data: Dict[str, Any],
) -> Optional[Tuple[str, str, str]]:
    """
    Devuelve (msg_from, msg_input, msg_id) o None si el payload no contiene mensajes.

    Para mensajes interactivos (button_reply):
        msg_input = título visible del botón
        msg_id    = ID del botón (p. ej. "btn_acepto", "t1_fino")

    Para mensajes de texto:
        msg_input = cuerpo del texto tal como lo escribió el usuario
        msg_id    = msg_input en minúsculas (permite comparaciones directas en logic/)
    """
    try:
        value = data["entry"][0]["changes"][0]["value"]
        if "messages" not in value:
            return None
        msg = value["messages"][0]
        msg_from = msg.get("from") or ""

        if msg.get("type") == "interactive":
            br = msg.get("interactive", {}).get("button_reply", {})
            msg_input = br.get("title") or ""
            msg_id = br.get("id") or ""
        else:
            msg_input = (msg.get("text") or {}).get("body") or ""
            # Replica el comportamiento original: msg_id es el texto normalizado,
            # lo que permite que logic/ compare directamente con msg_id.
            msg_id = msg_input.strip().lower()

        return msg_from, str(msg_input).strip(), str(msg_id)
    except (KeyError, IndexError, TypeError):
        return None
