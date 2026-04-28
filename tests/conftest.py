import sys
from types import ModuleType
from unittest.mock import MagicMock

import pytest

from app import create_app
from models import db as _db

_QUEUE_CLIENT = "services.queue_client"


def _install_queue_client_stub(mock_queue: MagicMock) -> None:
    """Evita importar ``queue_client`` real (RQ + fork) al parchear ``get_queue``."""
    stub = ModuleType(_QUEUE_CLIENT)
    stub.get_queue = lambda: mock_queue
    stub.get_redis = MagicMock()
    sys.modules[_QUEUE_CLIENT] = stub


@pytest.fixture(scope="session")
def app():
    import app as app_module

    previous_wsgi = app_module._wsgi_app
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        }
    )
    # ``procesar_tarea_mensaje`` hace ``from app import app``: debe resolver al
    # mismo Flask que los tests (SQLite en memoria), no a ``create_app()`` real.
    app_module._wsgi_app = app
    with app.app_context():
        _db.create_all()
        from logic.registro import ASOCIACIONES
        from models import Asociacion

        for nombre in ASOCIACIONES:
            _db.session.add(Asociacion(nombre=nombre))
        _db.session.commit()
        yield app
        _db.drop_all()
    app_module._wsgi_app = previous_wsgi


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def db(app):
    with app.app_context():
        yield _db
        _db.session.rollback()


@pytest.fixture
def mock_whatsapp(monkeypatch):
    """
    Sustituye enviar_mensaje en el módulo que consume el handler: un
    ``from services.whatsapp import enviar_mensaje`` conserva la referencia
    original si sólo se parchea ``services.whatsapp``.
    """
    mock = MagicMock()
    monkeypatch.setattr("services.handler.enviar_mensaje", mock)
    monkeypatch.setattr("services.whatsapp.enviar_mensaje", mock)
    monkeypatch.setattr("services.whatsapp.enviar_botones", mock)
    monkeypatch.setattr("services.whatsapp.enviar_payload_whatsapp", mock)
    monkeypatch.setattr("logic.registro.enviar_payload_whatsapp", mock)
    monkeypatch.setattr("services.whatsapp.enviar_menu_principal", mock)
    monkeypatch.setattr("logic.registro.enviar_menu_principal", mock)
    return mock


@pytest.fixture
def mock_queue(monkeypatch):
    mock = MagicMock()
    had = _QUEUE_CLIENT in sys.modules
    _install_queue_client_stub(mock)
    yield mock
    if not had:
        monkeypatch.delitem(sys.modules, _QUEUE_CLIENT, raising=False)
