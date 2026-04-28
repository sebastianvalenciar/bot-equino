"""
Entorno Alembic (Flask-Migrate). El ``metadata`` proviene de ``extensions.db``
tras importar modelos vía ``create_app()``.
"""
from __future__ import annotations

import logging
from logging.config import fileConfig

from alembic import context

config = context.config
logger = logging.getLogger("alembic.env")

if config.config_file_name is not None:
    try:
        fileConfig(config.config_file_name)
    except OSError:
        pass


def run_migrations_offline() -> None:
    from app import create_app

    flask_app = create_app()
    db = flask_app.extensions["migrate"].db
    url = str(flask_app.config["SQLALCHEMY_DATABASE_URI"])
    context.configure(
        url=url,
        target_metadata=db.metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    from app import create_app

    flask_app = create_app()
    db = flask_app.extensions["migrate"].db
    connectable = db.engine
    is_sqlite = connectable.dialect.name == "sqlite"

    with flask_app.app_context():
        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=db.metadata,
                compare_type=True,
                render_as_batch=is_sqlite,
            )
            with context.begin_transaction():
                context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
