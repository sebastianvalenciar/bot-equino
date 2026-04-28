"""
Extensiones Flask compartidas (patrón Application Factory).

``db`` y ``migrate`` se inicializan en ``create_app()`` para evitar importaciones
circulares entre ``models`` ↔ ``app`` y permitir que Alembic use un único
``metadata``.

Resiliencia RQ / pool
---------------------
Cada job debe llamar a ``db.session.remove()`` al final (p. ej. en
``services.handler._rq_session_cleanup``) para devolver la conexión al pool y
evitar fugas entre tareas del worker.
"""
from __future__ import annotations

from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
migrate = Migrate()
