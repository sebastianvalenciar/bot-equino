import logging
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from flask import Flask, jsonify
from sqlalchemy import func, text, event
from sqlalchemy.engine import Engine

from config import Config
from extensions import db, migrate
from routes.webhook import webhook_bp
from utils.logging import configure_json_logging

# ---------------------------------------------------------------------------
# CONFIGURACIÓN GLOBAL DE LOGGING (FORZAR SALIDA EN DOCKER)
# ---------------------------------------------------------------------------
configure_json_logging()
logger = logging.getLogger("bot.equino.app")

# ---------------------------------------------------------------------------
# PRAGMAs de SQLite — se activan en cada nueva conexión.
# El listener es global (Engine-level) y no afecta a otros motores.
# ---------------------------------------------------------------------------
@event.listens_for(Engine, "connect")
def _set_sqlite_pragmas(dbapi_conn, _record):
    if isinstance(dbapi_conn, sqlite3.Connection):
        # WAL: permite lecturas concurrentes mientras el worker escribe.
        dbapi_conn.execute("PRAGMA journal_mode=WAL")
        # NORMAL: escribe los datos al disco en cada checkpoint, no en cada
        # commit. Con WAL es seguro y reduce la contención de I/O bajo carga.
        dbapi_conn.execute("PRAGMA synchronous=NORMAL")
        # Hace cumplir las restricciones de FK en cada conexión.
        dbapi_conn.execute("PRAGMA foreign_keys=ON")


def _apply_sqlite_legacy_patches(app: Flask) -> None:
    """
    Aplica todos los cambios de esquema necesarios sin borrar datos.

    Estrategia por tipo de cambio:
      · ADD COLUMN simple  → ALTER TABLE + try/except (SQLite ignora columna existente).
      · Cambio de schema complejo (nullable, tipo) → reconstrucción de tabla via
        create-copy-drop-rename; la función es idempotente: comprueba la existencia
        de la columna centinela ('tipo') antes de ejecutar.
    """
    with app.app_context():
        with db.engine.connect() as conn:
            # ── 1. Columnas simples (ADD COLUMN idempotente) ─────────────────
            nuevas_columnas = [
                ("usuario",              "estado",              "VARCHAR(20) DEFAULT 'activo'"),
                ("usuario",              "trivia_index",        "INTEGER DEFAULT 0"),
                ("usuario",              "trivia_score",        "INTEGER DEFAULT 0"),
                ("categoria_prediccion", "estado",              "VARCHAR(20) DEFAULT 'PREPARADA'"),
                # Tipo de competencia (Regular=5, Gran Campeonato=6)
                ("categoria_prediccion", "puestos_a_premiar",   "INTEGER NOT NULL DEFAULT 5"),
                # Token de versión del buffer: evita UPDATE masivos O(N) al
                # cambiar de competencia. NULL = sin competencia previa.
                ("usuario",              "buffer_categoria_id", "INTEGER"),
            ]
            for tabla, columna, definicion in nuevas_columnas:
                try:
                    conn.execute(
                        text(f"ALTER TABLE {tabla} ADD COLUMN {columna} {definicion}")
                    )
                    conn.commit()
                except Exception:
                    pass  # La columna ya existe; se ignora el error.

            # ── 2. Reconstrucción de puntos_historico ────────────────────────
            # Objetivo: categoria_id y puesto nullable + nueva columna 'tipo'.
            # Guarda de idempotencia: si 'tipo' ya existe, no se vuelve a migrar.
            pragma_rows = conn.execute(
                text("PRAGMA table_info(puntos_historico)")
            ).fetchall()

            if pragma_rows:  # la tabla existe en la DB
                columnas_existentes = {row[1] for row in pragma_rows}
                if "tipo" not in columnas_existentes:
                    conn.execute(text("""
                        CREATE TABLE _ph_tmp (
                            id          INTEGER  PRIMARY KEY AUTOINCREMENT,
                            usuario_id  INTEGER  NOT NULL,
                            categoria_id INTEGER,
                            puntos      INTEGER  NOT NULL,
                            puesto      INTEGER,
                            tipo        VARCHAR(20) NOT NULL DEFAULT 'PREDICCION',
                            creado_en   DATETIME NOT NULL
                        )
                    """))
                    conn.execute(text("""
                        INSERT INTO _ph_tmp
                               (id, usuario_id, categoria_id, puntos, puesto, creado_en)
                        SELECT  id, usuario_id, categoria_id, puntos, puesto, creado_en
                        FROM    puntos_historico
                    """))
                    conn.execute(text("DROP TABLE puntos_historico"))
                    conn.execute(text(
                        "ALTER TABLE _ph_tmp RENAME TO puntos_historico"
                    ))
                    conn.commit()

            # ── 3. Reconstrucción de prediccion_usuario ──────────────────────
            # Objetivo: reemplazar caballo_id (FK entero, NOT NULL) por
            # secuencia_caballos (VARCHAR, lista de IDs separados por coma).
            # Guarda de idempotencia: si 'secuencia_caballos' ya existe, omitir.
            pu_rows = conn.execute(
                text("PRAGMA table_info(prediccion_usuario)")
            ).fetchall()

            if pu_rows:
                pu_cols = {row[1] for row in pu_rows}
                if "secuencia_caballos" not in pu_cols:
                    conn.execute(text("""
                        CREATE TABLE _pu_tmp (
                            id                 INTEGER  PRIMARY KEY AUTOINCREMENT,
                            usuario_id         INTEGER  NOT NULL,
                            categoria_id       INTEGER  NOT NULL,
                            secuencia_caballos VARCHAR(200) NOT NULL DEFAULT '',
                            fecha_registro     DATETIME NOT NULL,
                            UNIQUE (usuario_id, categoria_id)
                        )
                    """))
                    # Migrar datos: caballo_id se convierte en secuencia de un elemento.
                    conn.execute(text("""
                        INSERT INTO _pu_tmp
                               (id, usuario_id, categoria_id, secuencia_caballos, fecha_registro)
                        SELECT  id, usuario_id, categoria_id,
                                CAST(caballo_id AS TEXT),
                                fecha_registro
                        FROM    prediccion_usuario
                    """))
                    conn.execute(text("DROP TABLE prediccion_usuario"))
                    conn.execute(text(
                        "ALTER TABLE _pu_tmp RENAME TO prediccion_usuario"
                    ))
                    conn.commit()


def create_app(test_config: Optional[Dict[str, Any]] = None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    db_uri = str(app.config.get("SQLALCHEMY_DATABASE_URI", ""))
    if db_uri.startswith("sqlite"):
        app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {"connect_args": {"timeout": 30}}
    else:
        app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
            "pool_size": 20,
            "max_overflow": 10,
            "pool_pre_ping": True,
        }

    # En tests (TESTING=True) no exigimos META_*: la app se crea con SQLite en
    # memoria y sin llamadas reales a Meta.
    if not app.config.get("TESTING"):
        # Fail-fast: aborta el arranque si ACCESS_TOKEN o PHONE_NUMBER_ID no están
        # definidas. Evita que el proceso arranque y comience a servir peticiones
        # que luego fallarán con 401 en Meta API.
        Config.validate()

    db.init_app(app)
    migrate.init_app(app, db)
    # Registra metadata para Alembic / create_all coherente con ``models.py``.
    import models  # noqa: F401,E402

    app.register_blueprint(webhook_bp)

    @app.route("/")
    def home():
        return "Motor Equino Live", 200

    @app.route("/health")
    def health():
        checks: dict[str, Any] = {}
        ok = True

        try:
            with db.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
                checks["postgresql"] = {
                    "status": "ok",
                    "dialect": db.engine.dialect.name,
                }
        except Exception as exc:
            ok = False
            checks["postgresql"] = {"status": "error", "detail": str(exc)}

        try:
            from services.queue_client import get_redis

            redis_client = get_redis()
            redis_client.ping()
            checks["redis"] = {"status": "ok"}
        except Exception as exc:
            ok = False
            checks["redis"] = {"status": "error", "detail": str(exc)}

        try:
            from services.queue_client import get_queue

            queue = get_queue()
            pending = len(queue)
            checks["rq"] = {
                "status": "ok",
                "queue": Config.RQ_HIGH_QUEUE_NAME,
                "pending": pending,
            }
            if pending > 100:
                logger.warning(
                    "event=rq.queue_backlog queue=%s pending=%s threshold=100",
                    Config.RQ_HIGH_QUEUE_NAME,
                    pending,
                    extra={
                        "event": "rq.queue_backlog",
                        "queue": Config.RQ_HIGH_QUEUE_NAME,
                        "pending": pending,
                        "threshold": 100,
                    },
                )
        except Exception as exc:
            ok = False
            checks["rq"] = {"status": "error", "detail": str(exc)}

        status_code = 200 if ok else 503
        return jsonify({"status": "ok" if ok else "unavailable", "checks": checks}), status_code

    @app.route("/stats")
    def stats():
        """Estadísticas agregadas para monitoreo (sin autenticación)."""
        logger.info("event=stats.request")
        try:
            from models import (  # noqa: PLC0415
                CategoriaPrediccion,
                PrediccionUsuario,
                PuntosHistorico,
                Usuario,
            )

            today_start = datetime.now(timezone.utc).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            today_cutoff = today_start.replace(tzinfo=None)

            usuarios_registrados = (
                db.session.query(func.count(Usuario.id))
                .filter(Usuario.acepto_terminos.is_(True))
                .scalar()
                or 0
            )

            total_predicciones = (
                db.session.query(func.count(PrediccionUsuario.id)).scalar() or 0
            )

            predicciones_hoy = (
                db.session.query(func.count(PrediccionUsuario.id))
                .filter(PrediccionUsuario.fecha_registro >= today_cutoff)
                .scalar()
                or 0
            )

            cat_rows = (
                db.session.query(
                    CategoriaPrediccion.estado,
                    func.count(CategoriaPrediccion.id),
                )
                .group_by(CategoriaPrediccion.estado)
                .all()
            )
            categorias = {str(estado): int(n) for estado, n in cat_rows}

            total_puntos_otorgados = int(
                db.session.query(
                    func.coalesce(func.sum(PuntosHistorico.puntos), 0)
                ).scalar()
                or 0
            )

            return jsonify(
                {
                    "status": "ok",
                    "stats": {
                        "usuarios_registrados": int(usuarios_registrados),
                        "total_predicciones": int(total_predicciones),
                        "predicciones_hoy": int(predicciones_hoy),
                        "categorias": categorias,
                        "total_puntos_otorgados": total_puntos_otorgados,
                    },
                }
            ), 200
        except Exception as exc:
            logger.exception("event=stats.error")
            return jsonify({"status": "error", "detail": str(exc)}), 500

    return app


def get_app() -> Flask:
    """
    Devuelve la instancia WSGI (singleton) sin depender de importaciones perezosas
    dentro de tareas RQ/worker — evita ciclos con ``services.handler``.
    """
    global _wsgi_app
    if _wsgi_app is None:
        _wsgi_app = create_app()
    return _wsgi_app


# ---------------------------------------------------------------------------
# Punto de entrada WSGI (Gunicorn, uvicorn, etc.) y desarrollo local.
#
# Gunicorn importa `app:app`. La instancia se construye en el primer acceso
# para que `pytest` y `from app import create_app` no ejecuten create_app()
# al importar el módulo (evita Config.validate() y conexión real antes de
# aplicar test_config en conftest).
# ---------------------------------------------------------------------------
_wsgi_app: Optional[Flask] = None


def __getattr__(name: str) -> Flask:
    if name == "app":
        return get_app()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=10000)
