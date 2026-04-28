"""Unidad de trabajo para sesiones SQLAlchemy.

Este módulo centraliza el acceso a ``db.session`` para que `logic/` y
`services/` reciban la sesión inyectada y no dependan de la sesión global.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import logging
from typing import Any

from extensions import db

logger = logging.getLogger("bot.equino.db_session")


@contextmanager
def session_scope() -> Iterator[Any]:
    """Abre una unidad de trabajo: commit al éxito, rollback al error y remove."""
    session = db.session
    try:
        yield session
        if not session.info.get("rollback_only"):
            callbacks = list(session.info.pop("after_commit_jobs", []))
            session.commit()
            for callback in callbacks:
                try:
                    callback()
                except Exception:
                    logger.exception("event=session.after_commit_callback_failed")
    except Exception:
        session.rollback()
        raise
    finally:
        session.remove()


def close_session() -> None:
    """Devuelve la conexión al pool; útil para compatibilidad con pruebas/RQ."""
    db.session.remove()
