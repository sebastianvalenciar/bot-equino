"""
Funciones ejecutadas por el worker RQ.

Reglas de importación
---------------------
· Ningún símbolo de Flask ni de SQLAlchemy se importa a nivel de módulo.
  Todo se importa de forma diferida dentro de las funciones, para que el
  worker no intente usar extensiones fuera del contexto de la aplicación.
· `_get_app()` crea una única instancia de Flask por proceso worker y la
  reutiliza en todos los jobs sucesivos (singleton perezoso por proceso).
  Esto evita el coste de ejecutar `create_app()` + migraciones en cada job.

Cadena de importación (sin ciclos):
    app.py → routes.webhook → services.tasks   (solo define funciones)
    worker.py              → services.tasks     (importa la función por referencia)
    services.tasks         → app.create_app     (importación DIFERIDA, sólo al ejecutar el job)
"""
from __future__ import annotations

from typing import Any, Dict

# Singleton de Flask por proceso: None hasta que se ejecuta el primer job.
_app = None


def _get_app():
    """Crea (o devuelve) la instancia de Flask para el proceso worker actual."""
    global _app
    if _app is None:
        # Importación diferida: evita que `app.py` se cargue al importar este módulo,
        # lo que causaría un ciclo app.py → routes.webhook → services.tasks → app.py.
        from app import create_app  # noqa: PLC0415
        _app = create_app()
    return _app


def process_webhook_task(data: Dict[str, Any]) -> None:
    """
    Punto de entrada para el worker RQ.

    Recibe el payload JSON del webhook de Meta, establece el contexto de
    aplicación Flask (necesario para SQLAlchemy y extensiones) y delega
    en `handle_message` para toda la lógica de negocio.

    Gestión de sesión SQLAlchemy
    ----------------------------
    · El bloque `try/except` captura errores de base de datos y hace rollback
      para que la sesión no quede en estado corrupto entre jobs del mismo worker.
    · El bloque `finally` llama a `db.session.remove()` siempre, devolviendo la
      conexión al pool. Sin esta llamada, un worker de larga vida acumularía
      conexiones abiertas que bloquearían SQLite con "database is locked".
    """
    flask_app = _get_app()
    with flask_app.app_context():
        from models import db                        # noqa: PLC0415
        from services.handler import handle_message  # noqa: PLC0415
        try:
            handle_message(data)
        except Exception as exc:
            db.session.rollback()
            print(f"[tasks] process_webhook_task error: {exc}", flush=True)
            raise  # RQ mueve el job a la failed queue para inspección posterior.
        finally:
            # Libera la conexión al pool independientemente del resultado.
            db.session.remove()
