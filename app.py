import sqlite3

from flask import Flask
from sqlalchemy import event, text
from sqlalchemy.engine import Engine

from config import Config
from models import db
from routes.webhook import webhook_bp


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


def _apply_migrations(app: Flask) -> None:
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
            # ── 1. Columnas simples ──────────────────────────────────────────
            nuevas_columnas = [
                ("usuario",              "trivia_index", "INTEGER DEFAULT 0"),
                ("usuario",              "trivia_score",  "INTEGER DEFAULT 0"),
                ("categoria_prediccion", "estado",        "VARCHAR(20) DEFAULT 'PREPARADA'"),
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


def create_app() -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)
    db.init_app(app)
    app.register_blueprint(webhook_bp)

    with app.app_context():
        db.create_all()       # Crea tablas nuevas (PreguntaTrivia, etc.)

    _apply_migrations(app)    # Añade columnas nuevas a tablas ya existentes

    @app.route("/")
    def home():
        return "Motor Equino Live", 200

    return app


# ---------------------------------------------------------------------------
# Punto de entrada WSGI (Gunicorn, uvicorn, etc.) y desarrollo local.
#
# Gunicorn lo importa como módulo: `gunicorn app:app`.
# La llamada a `app.run()` sólo ocurre al ejecutar el script directamente,
# por lo que nunca interfiere con el servidor WSGI de producción.
# ---------------------------------------------------------------------------
app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=10000)
