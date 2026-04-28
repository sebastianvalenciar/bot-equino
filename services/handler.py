from __future__ import annotations

import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from config import Config
from models import CategoriaPrediccion, ProcessedMessage, Usuario
from logic.admin import AdminCommand, handle_admin_command, parse_admin_command
from logic.menu import handle_menu_flow
from logic.ranking import generar_mensaje_ranking
from logic.registro import handle_reg_flow
from logic.prediccion import handle_pred_flow
from logic.trivia import handle_triv_flow
from schemas.whatsapp import (
    WhatsAppMessage,
    WhatsAppPayloadError,
    parse_whatsapp_webhook,
)
from services.whatsapp import enviar_mensaje
from utils.db_session import close_session, session_scope
from utils.exceptions import DomainError
from utils.logging import clear_log_context, set_log_context


logger = logging.getLogger("bot.equino.handler")

_FALLBACK_TEMPLATE = (
    "No entendí tu mensaje para el paso {paso}. Intenta de nuevo o escribe ayuda"
)

# Detecta "ranking" con o sin tilde, como palabra completa.
_RE_RANKING = re.compile(r"^r[aá]nking$", re.IGNORECASE)

# Estados gestionados por logic/menu.py.
# Se evalúan antes que los prefijos para que triv_inicio / pred_inicio
# no sean capturados por las rutas triv_ / pred_.
_MENU_STATES = frozenset({"menu_principal", "ver_ranking", "triv_inicio", "pred_inicio"})

_PROCESSED_MESSAGE_TTL = timedelta(hours=24)


def _log_ctx(
    job_id: str | None, wa_id: str, user_state: str | None = None, **fields: Any
) -> dict[str, Any]:
    """Contexto estructurado: RQ job + WhatsApp ID en cada log del handler."""
    out: dict[str, Any] = {
        "job_id": job_id or "",
        "wa_id": wa_id or "",
    }
    if user_state is not None:
        out["user_state"] = user_state
    out.update(fields)
    return out


def _fmt_log_line(
    bracket: str,
    *,
    event: str,
    job_id: str | None,
    wa_id: str,
    **fields: Any,
) -> str:
    """
    Línea única para consola: ``[alcance] event=... | job_id=... | wa_id=... | ...``.

    Si ``get_current_job()`` es None (tests, llamada directa sin worker), ``job_id``
    sale vacío sin romper el flujo. Los ``extra`` de logging siguen valiendo para
    JSON/agregadores que lean el dict completo.
    """
    jid = "" if job_id is None else str(job_id)
    wa = wa_id or ""
    segments: list[str] = [
        f"event={event}",
        f"job_id={jid}",
        f"wa_id={wa}",
    ]
    for key, val in fields.items():
        if val is None:
            continue
        segments.append(f"{key}={val}")
    return f"[{bracket}] " + " | ".join(segments)


def _rq_job_id() -> str | None:
    """ID del job RQ (None en tests, import perezoso, o si RQ no está en el path)."""
    try:
        from rq.job import get_current_job
    except Exception:  # pragma: no cover - RQ / win / entornos mínimos
        return None
    try:
        job = get_current_job()
    except Exception:  # pragma: no cover
        return None
    if job is None:
        return None
    jid = getattr(job, "id", None)
    return str(jid) if jid is not None else None


def _wa_digits(text: str | None) -> str:
    """Elimina cualquier carácter no numérico (+, espacios, guiones, etc.)."""
    return re.sub(r"\D", "", str(text or ""))


def _first_inbound_message(data: dict[str, Any]) -> WhatsAppMessage | None:
    """Valida el webhook de Meta y devuelve el primer mensaje entrante."""
    try:
        return parse_whatsapp_webhook(data).first_inbound_message()
    except WhatsAppPayloadError:
        return None


def _extract_wa_id(data: dict[str, Any]) -> str:
    """``from`` del primer mensaje, para trazas antes de parsear el cuerpo completo."""
    msg = _first_inbound_message(data)
    if msg is not None:
        return msg.sender
    return ""


def _extract_meta_message_id(data: dict[str, Any]) -> str:
    """ID ``messages[0].id`` que Meta reenvía igual en retries del webhook."""
    msg = _first_inbound_message(data)
    if msg is not None:
        return msg.id or ""
    return ""


def _cleanup_processed_messages(session: Any, now: datetime | None = None) -> int:
    """Borra IDs de mensajes procesados vencidos por TTL (24 horas)."""
    current = now or datetime.now(UTC).replace(tzinfo=None)
    cutoff = current - _PROCESSED_MESSAGE_TTL
    return (
        session.query(ProcessedMessage)
        .filter(ProcessedMessage.created_at < cutoff)
        .delete(synchronize_session=False)
    )


def _register_message_for_processing(session: Any, message_id: str, wa_id: str) -> bool:
    """
    Registra el ID de Meta antes del procesamiento.

    Retorna ``False`` cuando el mensaje ya existe (retry duplicado). El ``flush``
    fuerza la restricción única antes de ejecutar efectos de negocio.
    """
    _cleanup_processed_messages(session)

    if not message_id:
        return True

    if session.get(ProcessedMessage, message_id) is not None:
        return False

    session.add(
        ProcessedMessage(
            message_id=message_id,
            wa_id=wa_id or None,
        )
    )
    try:
        session.flush()
    except Exception as exc:
        if exc.__class__.__name__ != "IntegrityError":
            raise
        session.rollback()
        session.info["rollback_only"] = True
        return False
    return True


def handle_message(
    data: dict[str, Any],
    *,
    job_id: str | None = None,
    wa_id_hint: str | None = None,
    session: Any | None = None,
    admin_command: AdminCommand | None = None,
) -> dict[str, str]:
    """
    Procesa el payload del webhook (invocado desde el worker RQ).

    Al finalizar sin excepción, la unidad de trabajo externa confirma un único
    commit para todo el mensaje.

    ``DomainError``: rollback, mensaje al usuario con ``str(e)``, respuesta success.
    Otras excepciones: rollback, log y mensaje genérico de fallback.
    """
    if session is None:
        with session_scope() as scoped_session:
            return handle_message(
                data,
                job_id=job_id,
                wa_id_hint=wa_id_hint,
                session=scoped_session,
                admin_command=admin_command,
            )

    # Hoistear variables de contexto para que el bloque except pueda usarlas
    # si ocurre un error después del parsing.
    msg_from: str = ""
    paso_actual: str = "(sin paso)"
    wa_log = wa_id_hint or ""
    set_log_context(job_id=job_id, wa_id=wa_log, user_state=paso_actual)

    try:
        logger.info(
            _fmt_log_line(
                "handler.message",
                event="handler.message.start",
                job_id=job_id,
                wa_id=wa_log,
                phase="parse",
            ),
            extra=_log_ctx(job_id, wa_log, phase="parse"),
        )
        parsed = _parse_incoming_message(data)
        if parsed is None:
            logger.info(
                _fmt_log_line(
                    "handler.message",
                    event="handler.message.end",
                    job_id=job_id,
                    wa_id=wa_log,
                    phase="early_exit",
                    reason="no_message",
                    commit=True,
                ),
                extra=_log_ctx(
                    job_id,
                    wa_log,
                    phase="early_exit",
                    reason="no_message",
                    commit=True,
                ),
            )
            return {"status": "success", "note": "no_message"}

        msg_from, msg_input, msg_id = parsed
        wa_log = msg_from or wa_log
        set_log_context(wa_id=wa_log)
        if not msg_from:
            logger.info(
                _fmt_log_line(
                    "handler.message",
                    event="handler.message.end",
                    job_id=job_id,
                    wa_id=wa_log,
                    phase="early_exit",
                    reason="missing_sender",
                    commit=True,
                ),
                extra=_log_ctx(
                    job_id,
                    wa_log,
                    phase="early_exit",
                    reason="missing_sender",
                    commit=True,
                ),
            )
            return {"status": "success", "note": "missing_sender"}

        is_admin = _wa_digits(msg_from) == _wa_digits(str(Config.ADMIN_NUMBER))
        admin_intent = (msg_input or "").lstrip().lower().startswith("admin")
        if admin_command is None and is_admin:
            admin_command = parse_admin_command(msg_input)

        logger.info(
            _fmt_log_line(
                "handler.validation",
                event="handler.validation",
                job_id=job_id,
                wa_id=wa_log,
                phase="sender_ok",
                paso_preview="(loading)",
            ),
            extra=_log_ctx(
                job_id,
                wa_log,
                phase="sender_ok",
                paso_preview="(loading)",
            ),
        )
        if is_admin and admin_intent:
            user = _get_or_create_admin_user(session, msg_from)
        else:
            user = _get_or_create_user(session, msg_from)

        # ── Interceptor O(1): sincronización de buffer de predicción ─────────
        # Se ejecuta en CADA mensaje, ANTES de evaluar paso_actual o comandos.
        # Garantiza que prediccion_actual y buffer_categoria_id nunca sean NULL
        # y que el usuario no arrastre datos de una competencia anterior.
        #
        # Política de reset de paso_actual:
        #   · Solo se interrumpe al usuario si estaba en un flujo pred_*
        #     (seleccionando caballos). Otros flujos (reg_*, triv_*, menú)
        #     no se ven afectados para no romper registros en curso.
        _categoria_activa = session.query(CategoriaPrediccion).filter_by(activa=True).first()
        if _categoria_activa and (user.buffer_categoria_id != _categoria_activa.id):
            _paso = user.paso_actual or ""
            user.buffer_categoria_id = _categoria_activa.id
            user.prediccion_actual   = {}
            if _paso.startswith("pred_"):
                user.paso_actual = "menu_principal"
            logger.info(
                _fmt_log_line(
                    "handler.buffer",
                    event="handler.buffer.sync",
                    job_id=job_id,
                    wa_id=wa_log,
                    usuario=msg_from,
                    buffer_id=_categoria_activa.id,
                    paso_anterior=_paso,
                    paso_nuevo=user.paso_actual,
                ),
                extra=_log_ctx(
                    job_id,
                    wa_log,
                    usuario=msg_from,
                    buffer_id=_categoria_activa.id,
                    paso_anterior=_paso,
                    paso_nuevo=user.paso_actual,
                ),
            )

        paso_actual = user.paso_actual or "(sin paso)"
        set_log_context(user_state=paso_actual)
        logger.info(
            _fmt_log_line(
                "handler.validation",
                event="handler.validation",
                job_id=job_id,
                wa_id=wa_log,
                phase="context_ready",
                paso_actual=paso_actual,
            ),
            extra=_log_ctx(job_id, wa_log, phase="context_ready", paso_actual=paso_actual),
        )

        procesado = False

        if is_admin and admin_command is not None:
            procesado = handle_admin_command(session, msg_from, admin_command)

        # ── Interceptor de ranking: botón interactivo (prioridad) + texto ──
        # Funciona en CUALQUIER paso_actual sin alterarlo, para no romper
        # el flujo en el que esté el usuario.
        if not procesado:
            if msg_id == "btn_ranking" or _RE_RANKING.match(msg_input.strip()):
                enviar_mensaje(msg_from, generar_mensaje_ranking(session, user))
                procesado = True

        if not procesado:
            procesado = _handle_user_flow(session, msg_from, msg_input, msg_id, user)

        paso_actual = user.paso_actual or "(sin paso)"
        set_log_context(user_state=paso_actual)

        if not procesado:
            enviar_mensaje(msg_from, _FALLBACK_TEMPLATE.format(paso=paso_actual))

        logger.info(
            _fmt_log_line(
                "handler.persist",
                event="handler.persist",
                job_id=job_id,
                wa_id=wa_log,
                phase="commit",
                paso_actual=paso_actual,
            ),
            extra=_log_ctx(job_id, wa_log, phase="commit", paso_actual=paso_actual),
        )
        logger.info(
            _fmt_log_line(
                "handler.message.success",
                event="handler.message.success",
                job_id=job_id,
                wa_id=wa_log,
                phase="committed",
                paso_actual=paso_actual,
            ),
            extra=_log_ctx(job_id, wa_log, phase="committed", paso_actual=paso_actual),
        )
        return {"status": "success"}

    except DomainError as e:
        logger.info(
            _fmt_log_line(
                "handler.domain_error",
                event="handler.message.domain_error",
                job_id=job_id,
                wa_id=wa_log,
                phase="rollback",
                paso_actual=paso_actual,
                error=str(e),
            ),
            extra=_log_ctx(
                job_id,
                wa_log,
                phase="rollback",
                paso_actual=paso_actual,
                error=str(e),
            ),
        )
        session.rollback()
        session.info["rollback_only"] = True
        if msg_from:
            try:
                enviar_mensaje(msg_from, str(e))
            except Exception:
                pass
        return {"status": "success"}

    except Exception:
        logger.exception(
            _fmt_log_line(
                "handler.error",
                event="handler.message.error",
                job_id=job_id,
                wa_id=wa_log,
                phase="rollback",
                paso_actual=paso_actual,
            ),
            extra=_log_ctx(job_id, wa_log, phase="rollback", paso_actual=paso_actual),
        )
        session.rollback()
        session.info["rollback_only"] = True
        # Intenta notificar al usuario; si falla, se ignora para no ocultar el error original.
        if msg_from:
            try:
                enviar_mensaje(msg_from, _FALLBACK_TEMPLATE.format(paso=paso_actual))
            except Exception:
                pass
        return {"status": "success", "note": "error_logged"}

    finally:
        clear_log_context()


def _is_admin_text(msg_input: str, msg_from: str) -> bool:
    """
    Detecta mensajes cuya intención es comando admin (misma normalización
    de WhatsApp ID que en ``handle_message``). Primera palabra exacta \"admin\"
    para no confundir con \"administrador\".
    """
    if not msg_from:
        return False
    if _wa_digits(msg_from) != _wa_digits(str(Config.ADMIN_NUMBER)):
        return False
    tokens = (msg_input or "").strip().split()
    return bool(tokens) and tokens[0].lower() == "admin"


def _handle_user_flow(
    session: Any, msg_from: str, msg_input: str, msg_id: str, user: Usuario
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
        return bool(handle_menu_flow(session, msg_from, msg_input, msg_id, user))

    if step == "triv_respondiendo":
        return bool(handle_triv_flow(session, msg_from, msg_input, msg_id, user))

    if step.startswith("reg_"):
        return bool(handle_reg_flow(session, msg_from, msg_input, msg_id, user))

    if step.startswith("pred_"):
        return bool(handle_pred_flow(session, msg_from, msg_input, msg_id, user))

    return False


def _get_or_create_user(session: Any, phone: str) -> Usuario:
    user = session.query(Usuario).filter_by(telefono=phone).first()
    if not user:
        user = Usuario(telefono=phone, paso_actual="reg_terminos")
        session.add(user)
        session.flush()
    return user


def _get_or_create_admin_user(session: Any, phone: str) -> Usuario:
    """Crea un usuario de operador sin pasar por el flujo ``reg_terminos``."""
    user = session.query(Usuario).filter_by(telefono=phone).first()
    if not user:
        user = Usuario(
            telefono=phone,
            paso_actual="menu_principal",
            acepto_terminos=True,
            prediccion_actual={},
        )
        session.add(user)
        session.flush()
    return user


def _parse_incoming_message(
    data: dict[str, Any],
) -> tuple[str, str, str] | None:
    """
    Devuelve (msg_from, msg_input, msg_id) o None si el payload no contiene mensajes.

    Para mensajes interactivos (button_reply):
        msg_input = título visible del botón
        msg_id    = ID del botón (p. ej. "btn_acepto", "t1_fino")

    Para mensajes de texto:
        msg_input = cuerpo del texto tal como lo escribió el usuario
        msg_id    = msg_input en minúsculas (permite comparaciones directas en logic/)
    """
    msg = _first_inbound_message(data)
    if msg is None:
        return None

    msg_from = msg.sender
    if msg.type == "interactive" and msg.interactive is not None:
        # button_reply (hasta 3 opciones) y list_reply (hasta 10 opciones)
        # tienen la misma estructura {id, title}, sólo cambia la clave.
        reply = msg.interactive.selected_reply()
        msg_input = reply.title if reply is not None else ""
        msg_id = reply.id if reply is not None else ""
    else:
        msg_input = msg.text.body if msg.text is not None else ""
        # Replica el comportamiento original: msg_id es el texto normalizado,
        # lo que permite que logic/ compare directamente con msg_id.
        msg_id = msg_input.strip().lower()

    return msg_from, str(msg_input).strip(), str(msg_id)


def _preparse_admin_command(data: dict[str, Any]) -> AdminCommand | None:
    """
    Valida comandos admin antes de abrir la unidad de trabajo de BD del job RQ.

    No consulta ni escribe en la sesión: sólo parsea el payload ya recibido y
    valida enteros/estructura del comando.
    """
    parsed = _parse_incoming_message(data)
    if parsed is None:
        return None
    msg_from, msg_input, _msg_id = parsed
    if _wa_digits(msg_from) != _wa_digits(str(Config.ADMIN_NUMBER)):
        return None
    return parse_admin_command(msg_input)


def _rq_session_cleanup() -> None:
    """Cierra la sesión ORM tras un job RQ; separado para pruebas del ``finally``."""
    close_session()


def procesar_tarea_mensaje(data: dict[str, Any]) -> None:
    """
    Punto de entrada RQ (referencia serializable para Redis).

    Ejecuta ``handle_message`` dentro de ``app_context`` para SQLAlchemy y
    ``current_app``. Los commits los hace ``handle_message``; aquí sólo se
    garantiza el cierre de sesión entre jobs.

    Usa ``get_app()`` para evitar importaciones circulares con el paquete
    ``app`` durante la carga del worker.
    """
    from app import get_app

    job_id = _rq_job_id()
    wa_hint = _extract_wa_id(data)
    message_id = _extract_meta_message_id(data)
    set_log_context(job_id=job_id, wa_id=wa_hint, user_state="")
    logger.info(
        _fmt_log_line(
            "rq.task",
            event="rq.task.start",
            job_id=job_id,
            wa_id=wa_hint,
            task="procesar_tarea_mensaje",
            phase="enter",
        ),
        extra=_log_ctx(job_id, wa_hint, task="procesar_tarea_mensaje", phase="enter"),
    )
    flask_app = get_app()
    with flask_app.app_context():
        try:
            try:
                admin_command = _preparse_admin_command(data)
            except DomainError as exc:
                logger.info(
                    _fmt_log_line(
                        "rq.task",
                        event="rq.task.admin_parse_error",
                        job_id=job_id,
                        wa_id=wa_hint,
                        task="procesar_tarea_mensaje",
                        phase="pre_session_validation",
                        error=str(exc),
                    ),
                    extra=_log_ctx(
                        job_id,
                        wa_hint,
                        task="procesar_tarea_mensaje",
                        phase="pre_session_validation",
                        error=str(exc),
                    ),
                )
                if wa_hint:
                    try:
                        enviar_mensaje(wa_hint, str(exc))
                    except Exception:
                        pass
                return

            with session_scope() as session:
                if not _register_message_for_processing(session, message_id, wa_hint):
                    logger.info(
                        _fmt_log_line(
                            "rq.task",
                            event="rq.task.duplicate_message",
                            job_id=job_id,
                            wa_id=wa_hint,
                            task="procesar_tarea_mensaje",
                            message_id=message_id,
                        ),
                        extra=_log_ctx(
                            job_id,
                            wa_hint,
                            task="procesar_tarea_mensaje",
                            message_id=message_id,
                            phase="duplicate_message",
                        ),
                    )
                    return
                handle_message(
                    data,
                    job_id=job_id,
                    wa_id_hint=wa_hint,
                    session=session,
                    admin_command=admin_command,
                )
        finally:
            set_log_context(job_id=job_id, wa_id=wa_hint, user_state="")
            logger.info(
                _fmt_log_line(
                    "rq.task",
                    event="rq.task.cleanup",
                    job_id=job_id,
                    wa_id=wa_hint,
                    task="procesar_tarea_mensaje",
                    phase="session_remove",
                ),
                extra=_log_ctx(
                    job_id,
                    wa_hint,
                    task="procesar_tarea_mensaje",
                    phase="session_remove",
                ),
            )
            try:
                _rq_session_cleanup()
            except Exception:
                logger.exception(
                    _fmt_log_line(
                        "rq.task",
                        event="rq.task.session_remove_failed",
                        job_id=job_id,
                        wa_id=wa_hint,
                        task="procesar_tarea_mensaje",
                    ),
                    extra=_log_ctx(
                        job_id,
                        wa_hint,
                        task="procesar_tarea_mensaje",
                        phase="session_remove_failed",
                    ),
                )
            clear_log_context()
