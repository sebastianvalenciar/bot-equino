from __future__ import annotations

import importlib
from unittest.mock import MagicMock, patch

import pytest

from config import Config
from logic.admin import AdminCommandName, parse_admin_command
from models import CaballoPrediccion, CategoriaPrediccion
from services.handler import handle_message, procesar_tarea_mensaje


def _wa_text(phone: str, body: str) -> dict:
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
                                    "type": "text",
                                    "text": {"body": body},
                                }
                            ]
                        }
                    }
                ]
            }
        ],
    }


def test_parse_admin_command_valida_enteros_estrictos():
    command = parse_admin_command("admin puntos 12 50 40 30 20 10")

    assert command is not None
    assert command.name == AdminCommandName.CONFIGURAR_PUNTOS
    assert command.categoria_id == 12
    assert command.puntos == [50, 40, 30, 20, 10]
    assert all(type(value) is int for value in command.puntos or [])


@pytest.mark.usefixtures("mock_whatsapp")
def test_admin_parse_error_ocurre_antes_de_consultar_sesion(monkeypatch):
    admin_phone = "+573001112224"
    monkeypatch.setattr(Config, "ADMIN_NUMBER", admin_phone)

    class SessionSinConsultas:
        info: dict = {}
        rollback = MagicMock()

        def __getattr__(self, name: str):
            raise AssertionError(f"No se esperaba acceso a sesión: {name}")

    result = handle_message(
        _wa_text(admin_phone, "admin crear Categoria Invalida 0"),
        session=SessionSinConsultas(),
    )

    assert result == {"status": "success"}


@pytest.mark.usefixtures("mock_whatsapp")
def test_rq_admin_parse_error_ocurre_antes_de_session_scope(app, monkeypatch):
    admin_phone = "+573001112223"
    monkeypatch.setattr(Config, "ADMIN_NUMBER", admin_phone)

    with patch("services.handler.session_scope") as session_scope:
        procesar_tarea_mensaje(_wa_text(admin_phone, "admin crear Categoria Invalida 0"))

    session_scope.assert_not_called()


@pytest.mark.usefixtures("mock_whatsapp")
def test_admin_veredicto_encola_calculo_pesado_post_commit(db, mock_queue, monkeypatch):
    admin_phone = "+573001112225"
    monkeypatch.setattr(Config, "ADMIN_NUMBER", admin_phone)

    db.session.query(CategoriaPrediccion).update(
        {"estado": "PREPARADA", "activa": False},
        synchronize_session=False,
    )
    categoria = CategoriaPrediccion(
        nombre_categoria="Categoria Veredicto Async",
        activa=False,
        estado="CERRADA",
        puestos_a_premiar=5,
        puntos_config=[50, 40, 30, 20, 10],
    )
    db.session.add(categoria)
    db.session.flush()
    for nro in range(1, 6):
        db.session.add(
            CaballoPrediccion(
                categoria_id=categoria.id,
                nombre_caballo=f"Ejemplar #{nro}",
            )
        )
    db.session.commit()
    categoria_id = categoria.id

    queue = MagicMock()
    queue_client = importlib.import_module("services.queue_client")
    monkeypatch.setattr(queue_client, "get_heavy_queue", lambda: queue, raising=False)

    handle_message(_wa_text(admin_phone, "admin veredicto 1 2 3 4 5"))

    db.session.expire_all()
    persisted = db.session.get(CategoriaPrediccion, categoria_id)
    assert persisted is not None
    assert persisted.estado == "EN_PROCESO"
    queue.enqueue.assert_called_once()
    args = queue.enqueue.call_args.args
    assert args[1:] == (categoria_id, "1,2,3,4,5", admin_phone)
