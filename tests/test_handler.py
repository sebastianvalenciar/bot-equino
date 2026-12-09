"""
Integridad transaccional del Unit of Work en ``handle_message`` /
``procesar_tarea_mensaje``.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

import models
from config import Config
from models import CategoriaPrediccion, ProcessedMessage, Usuario, db
from schemas.whatsapp import WhatsAppPayloadError, parse_whatsapp_webhook
from services.handler import (
    _parse_incoming_message,
    _rq_session_cleanup,
    handle_message,
    procesar_tarea_mensaje,
)


def _wa_text(phone: str, body: str, message_id: str | None = None) -> dict:
    msg = {
        "from": phone,
        "type": "text",
        "text": {"body": body},
    }
    if message_id:
        msg["id"] = message_id
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "messages": [msg]
                        }
                    }
                ]
            }
        ]
    }


def _wa_list_reply(phone: str, reply_id: str, title: str = "List Selection") -> dict:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "messages": [
                                {
                                    "from": phone,
                                    "type": "interactive",
                                    "interactive": {
                                        "type": "list",
                                        "list_reply": {
                                            "id": reply_id,
                                            "title": title,
                                        },
                                    },
                                }
                            ]
                        }
                    }
                ]
            }
        ]
    }


@pytest.mark.usefixtures("mock_whatsapp")
def test_atomicidad_registro_exito_un_commit_sin_rollback(app, db):
    """
    Un único ``commit`` al cerrar el último paso del registro criador; el
    usuario ya tiene en sesión previa el resto de campos (cada mensaje
    anterior habría hecho su propio commit en producción).
    """
    phone = "+573009990001"
    user = Usuario(
        telefono=phone,
        acepto_terminos=True,
        nombre="Ana María Gómez",
        cedula="1090123456",
        es_criador="Sí",
        asociacion="ASOCCIDENTE",
        paso_actual="reg_criadero",
        prediccion_actual={},
    )
    db.session.add(user)
    db.session.commit()

    payload = _wa_text(phone, "Criadero La Aurora")

    with patch(
        "models.db.session.commit", wraps=models.db.session.commit
    ) as m_commit:
        with patch(
            "models.db.session.rollback", wraps=models.db.session.rollback
        ) as m_rb:
            handle_message(payload)

    assert m_commit.call_count == 1
    assert m_rb.call_count == 0

    db.session.expire_all()
    persisted = Usuario.query.filter_by(telefono=phone).one()
    assert persisted.nombre_criadero == "Criadero La Aurora"
    assert persisted.paso_actual == "menu_principal"
    assert persisted.asociacion == "ASOCCIDENTE"
    assert persisted.cedula == "1090123456"
    assert persisted.es_criador == "Sí"


@pytest.mark.usefixtures("mock_whatsapp")
def test_integridad_domain_error_sin_commit_con_rollback(app, db, monkeypatch):
    """``DomainError`` en admin: rollback y ningún cambio persistido en ``Usuario``."""
    admin_phone = "+573001112223"
    monkeypatch.setattr(Config, "ADMIN_NUMBER", admin_phone)

    user = Usuario(
        telefono=admin_phone,
        nombre="NombreOriginal",
        acepto_terminos=True,
        paso_actual="menu_principal",
        prediccion_actual={},
    )
    db.session.add(user)
    db.session.commit()
    uid = user.id

    payload = _wa_text(admin_phone, "admin activar categoria 99999")

    with patch(
        "models.db.session.commit", wraps=models.db.session.commit
    ) as m_commit:
        with patch(
            "models.db.session.rollback", wraps=models.db.session.rollback
        ) as m_rb:
            handle_message(payload)

    assert m_commit.call_count == 0
    assert m_rb.call_count == 1

    db.session.expire_all()
    again = db.session.get(Usuario, uid)
    assert again is not None
    assert again.nombre == "NombreOriginal"


@pytest.mark.usefixtures("mock_whatsapp")
def test_busqueda_asociacion_un_commit_desde_reg_flow(app, db):
    """``reg_buscar_asoc`` se atiende en registro sin commits intermedios."""
    phone = "+573009990002"
    user = Usuario(
        telefono=phone,
        acepto_terminos=True,
        nombre="Luis",
        cedula="123",
        es_criador="Sí",
        paso_actual="reg_buscar_asoc",
        prediccion_actual={},
    )
    db.session.add(user)
    db.session.commit()

    payload = _wa_text(phone, "asocc")

    with patch(
        "models.db.session.commit", wraps=models.db.session.commit
    ) as m_commit:
        with patch(
            "models.db.session.rollback", wraps=models.db.session.rollback
        ) as m_rb:
            handle_message(payload)

    assert m_commit.call_count == 1
    assert m_rb.call_count == 0

    db.session.expire_all()
    persisted = Usuario.query.filter_by(telefono=phone).one()
    assert persisted.paso_actual == "reg_selec_asoc"


def test_parse_interactive_list_reply_usa_tipo_list():
    parsed = _parse_incoming_message(_wa_list_reply("+573009990003", "42", "ASOCCIDENTE"))

    assert parsed == ("+573009990003", "ASOCCIDENTE", "42")


def test_whatsapp_schema_valida_payload_completo_y_opcionales():
    payload = _wa_list_reply("+573009990003", "42", "ASOCCIDENTE")
    parsed = parse_whatsapp_webhook(payload)
    msg = parsed.first_inbound_message()

    assert msg is not None
    assert msg.sender == "+573009990003"
    assert msg.interactive is not None
    assert msg.interactive.selected_reply() is not None
    assert msg.interactive.selected_reply().id == "42"


def test_whatsapp_schema_rechaza_estructuras_invalidas():
    with pytest.raises(WhatsAppPayloadError):
        parse_whatsapp_webhook({"object": "whatsapp_business_account", "entry": "bad"})


def test_procesar_tarea_mensaje_llama_session_remove(app, db):
    """El ``finally`` de ``procesar_tarea_mensaje`` invoca la limpieza de sesión."""
    with patch(
        "services.handler._rq_session_cleanup", wraps=_rq_session_cleanup
    ) as m_cleanup:
        procesar_tarea_mensaje({})
    assert m_cleanup.call_count == 1


@pytest.mark.usefixtures("mock_whatsapp")
def test_procesar_tarea_mensaje_exito_un_commit(app, db):
    """El job RQ confirma el mensaje y, en sesión aparte, la limpieza TTL de processed_messages."""
    payload = _wa_text("+573009990010", "hola", message_id="wamid.commit.1")

    with patch(
        "models.db.session.commit", wraps=models.db.session.commit
    ) as m_commit:
        with patch(
            "models.db.session.rollback", wraps=models.db.session.rollback
        ) as m_rb:
            procesar_tarea_mensaje(payload)

    assert m_commit.call_count == 2
    assert m_rb.call_count == 0


@pytest.mark.usefixtures("mock_whatsapp")
def test_procesar_tarea_mensaje_error_hace_rollback_sin_commit(app, db):
    """Excepción en el flujo: rollback del mensaje; la limpieza TTL sigue en otra transacción."""
    payload = _wa_text("+573009990011", "hola", message_id="wamid.rollback.1")

    with patch("services.handler._handle_user_flow", side_effect=RuntimeError("boom")):
        with patch(
            "models.db.session.commit", wraps=models.db.session.commit
        ) as m_commit:
            with patch(
                "models.db.session.rollback", wraps=models.db.session.rollback
            ) as m_rb:
                procesar_tarea_mensaje(payload)

    assert m_commit.call_count == 1
    assert m_rb.call_count == 1


def test_logic_services_no_usan_sesion_global_directa():
    """Regresión: logic/ y services/ reciben sesión inyectada, sin query global."""
    root = Path(__file__).resolve().parents[1]
    offenders: list[str] = []
    for folder in ("logic", "services"):
        for path in (root / folder).glob("*.py"):
            text = path.read_text(encoding="utf-8")
            if "db.session" in text or ".query" in text.replace("session.query", ""):
                offenders.append(str(path.relative_to(root)))

    assert offenders == []


@pytest.mark.usefixtures("mock_whatsapp")
def test_procesar_tarea_mensaje_deduplica_message_id(app, db):
    """Un retry con el mismo ID de Meta no vuelve a ejecutar ``handle_message``."""
    phone = "+573009990004"
    payload = _wa_text(phone, "hola", message_id="wamid.retry.1")

    with patch("services.handler.handle_message", wraps=handle_message) as m_handle:
        procesar_tarea_mensaje(payload)
        procesar_tarea_mensaje(payload)

    assert m_handle.call_count == 1
    assert db.session.get(ProcessedMessage, "wamid.retry.1") is not None


@pytest.mark.usefixtures("mock_whatsapp")
def test_procesar_tarea_mensaje_limpia_processed_messages_vencidos(app, db):
    """La tabla de deduplicación se limpia de forma oportunista con TTL 24h."""
    now = datetime.now(UTC).replace(tzinfo=None)
    db.session.add_all(
        [
            ProcessedMessage(
                message_id="wamid.old",
                wa_id="+570",
                created_at=now - timedelta(hours=25),
            ),
            ProcessedMessage(
                message_id="wamid.fresh",
                wa_id="+571",
                created_at=now - timedelta(hours=23),
            ),
        ]
    )
    db.session.commit()

    procesar_tarea_mensaje(
        _wa_text("+573009990005", "hola", message_id="wamid.new")
    )

    assert db.session.get(ProcessedMessage, "wamid.old") is None
    assert db.session.get(ProcessedMessage, "wamid.fresh") is not None
    assert db.session.get(ProcessedMessage, "wamid.new") is not None


@pytest.mark.usefixtures("mock_whatsapp")
def test_idempotencia_buffer_una_transaccion(app, db):
    """
    Cambio de categoría activa: ``buffer_categoria_id`` alineado y
    ``prediccion_actual`` vacío en un solo ``commit`` al final del mensaje.
    """
    phone = "+573002223334"
    cat_vieja = CategoriaPrediccion(
        nombre_categoria="Vieja",
        activa=False,
        estado="CERRADA",
    )
    cat_nueva = CategoriaPrediccion(
        nombre_categoria="Nueva",
        activa=True,
        estado="ABIERTA",
    )
    db.session.add_all([cat_vieja, cat_nueva])
    db.session.commit()
    vid = cat_vieja.id
    nid = cat_nueva.id

    user = Usuario(
        telefono=phone,
        acepto_terminos=True,
        nombre="Test",
        cedula="1",
        paso_actual="reg_esperando",
        buffer_categoria_id=vid,
        prediccion_actual={"1°": 101},
    )
    db.session.add(user)
    db.session.commit()

    payload = _wa_text(phone, "hola")

    with patch(
        "models.db.session.commit", wraps=models.db.session.commit
    ) as m_commit:
        with patch(
            "models.db.session.rollback", wraps=models.db.session.rollback
        ) as m_rb:
            handle_message(payload)

    assert m_commit.call_count == 1
    assert m_rb.call_count == 0

    db.session.expire_all()
    u = Usuario.query.filter_by(telefono=phone).one()
    assert u.buffer_categoria_id == nid
    assert u.prediccion_actual == {}
