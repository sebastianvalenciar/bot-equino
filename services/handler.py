from __future__ import annotations

import re
from typing import Any, Dict, Optional, Tuple

from config import Config
from models import db, Usuario
from logic.admin import handle_admin_command, _procesar_veredicto
from logic.menu import handle_menu_flow
from logic.registro import handle_reg_flow
from logic.prediccion import handle_pred_flow
from logic.trivia import handle_triv_flow
from services.whatsapp import enviar_mensaje

# Captura "admin veredicto <secuencia de dígitos separados por espacios>".
# ([\d\s]+) garantiza que sólo pasan números enteros; cualquier letra o símbolo
# hace que la regex NO coincida y el mensaje cae al stub de ayuda en handle_admin_command.
# Ejemplos válidos  : "admin veredicto 5 2 8"  /  "admin veredicto 5  2  8 1 3"
# Ejemplos inválidos: "admin veredicto"  /  "admin veredicto 5a 2"
_RE_VEREDICTO = re.compile(r"^admin\s+veredicto\s+([\d\s]+)$", re.IGNORECASE)

_FALLBACK_TEMPLATE = (
    "No entendí tu mensaje para el paso {paso}. Intenta de nuevo o escribe ayuda"
)

# Estados gestionados por logic/menu.py.
# Se evalúan antes que los prefijos para que triv_inicio / pred_inicio
# no sean capturados por las rutas triv_ / pred_.
_MENU_STATES = frozenset({"menu_principal", "ver_ranking", "triv_inicio", "pred_inicio"})


def handle_message(data: Dict[str, Any]) -> Dict[str, str]:
    """
    Procesa el payload del webhook.
    Siempre devuelve {"status": "success"} para que Meta no reintente el envío.
    En caso de excepción: rollback, intento de mensaje de fallback al usuario y log.
    """
    # Hoistear variables de contexto para que el bloque except pueda usarlas
    # si ocurre un error después del parsing.
    msg_from: str = ""
    paso_actual: str = "(sin paso)"

    try:
        parsed = _parse_incoming_message(data)
        if parsed is None:
            return {"status": "success", "note": "no_message"}

        msg_from, msg_input, msg_id = parsed
        if not msg_from:
            return {"status": "success", "note": "missing_sender"}

        user = _get_or_create_user(msg_from)
        paso_actual = user.paso_actual or "(sin paso)"

        procesado = False

        if _is_admin_text(msg_input, msg_from):
            m_ver = _RE_VEREDICTO.match(msg_input.strip())
            if m_ver:
                # "admin veredicto <n1 n2 ...>" → lógica de puntuación dinámica
                procesado = bool(_procesar_veredicto(msg_from, m_ver.group(1).strip()))
            else:
                procesado = handle_admin_command(
                    msg_from, msg_input, msg_id, user.paso_actual or ""
                )

        if not procesado:
            procesado = _handle_user_flow(msg_from, msg_input, msg_id, user)

        if not procesado:
            enviar_mensaje(msg_from, _FALLBACK_TEMPLATE.format(paso=paso_actual))

        return {"status": "success"}

    except Exception as exc:
        db.session.rollback()
        print(f"handler.handle_message error [{paso_actual}]: {exc}", flush=True)
        # Intenta notificar al usuario; si falla, se ignora para no ocultar el error original.
        if msg_from:
            try:
                enviar_mensaje(msg_from, _FALLBACK_TEMPLATE.format(paso=paso_actual))
            except Exception:
                pass
        return {"status": "success", "note": "error_logged"}


def _is_admin_text(msg_input: str, msg_from: str) -> bool:
    """
    Detecta mensajes de texto plano cuya primera palabra sea 'admin',
    enviados por el número administrador configurado en ADMIN_NUMBER.

    Usa split() en vez de startswith() para:
      · Ignorar mayúsculas/minúsculas en la palabra 'admin'.
      · Aceptar "admin" solo (sin subcomando) → dispara el menú de ayuda.
      · No confundir con palabras como "administrador".
    Solo se activa para mensajes de texto (no para botones ni listas).
    """
    if not msg_from or Config.ADMIN_NUMBER is None:
        return False
    if msg_from != Config.ADMIN_NUMBER:
        return False
    tokens = (msg_input or "").strip().split()
    return bool(tokens) and tokens[0].lower() == "admin"


def _handle_user_flow(
    msg_from: str, msg_input: str, msg_id: str, user: Usuario
) -> bool:
    """
    Enruta el mensaje al dominio correcto según user.paso_actual.

    Orden de evaluación:
      1. Estados del menú principal (conjunto exacto → logic/menu).
      2. triv_respondiendo        (único estado activo de trivia → logic/trivia).
      3. Prefijos reg_ / pred_    (flujos de registro y predicción).
    """
    step = user.paso_actual or ""

    if step in _MENU_STATES:
        return bool(handle_menu_flow(msg_from, msg_input, msg_id, user))

    if step == "triv_respondiendo":
        return bool(handle_triv_flow(msg_from, msg_input, msg_id, user))

    if step.startswith("reg_"):
        return bool(handle_reg_flow(msg_from, msg_input, msg_id, user))

    if step.startswith("pred_"):
        return bool(handle_pred_flow(msg_from, msg_input, msg_id, user))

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
            interactive = msg.get("interactive", {})
            itype = interactive.get("type", "")
            # button_reply (hasta 3 opciones) y list_reply (hasta 10 opciones)
            # tienen la misma estructura {id, title}, sólo cambia la clave.
            if itype == "list":
                reply = interactive.get("list_reply", {})
            else:
                reply = interactive.get("button_reply", {})
            msg_input = reply.get("title") or ""
            msg_id = reply.get("id") or ""
        else:
            msg_input = (msg.get("text") or {}).get("body") or ""
            # Replica el comportamiento original: msg_id es el texto normalizado,
            # lo que permite que logic/ compare directamente con msg_id.
            msg_id = msg_input.strip().lower()

        return msg_from, str(msg_input).strip(), str(msg_id)
    except (KeyError, IndexError, TypeError):
        return None
