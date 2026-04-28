"""Migración manual: prediccion_actual VARCHAR → JSONB (PostgreSQL)

Ejecutar vía ``python migrations/run_001.py`` en bases que aún tengan la
columna legada. No forma parte de la cadena Alembic (ver ``baseline001``).
"""
try:
    from alembic import op
except ImportError:
    op = None  # type: ignore[assignment]  # Se inyecta desde run_001.py

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

# ── Llaves canónicas (deben coincidir con logic/prediccion.py) ─────────────
_KEYS_REGULAR = ["1°", "2°", "3°", "4°", "5°"]
_KEYS_CAMPEONATO = [
    "gran_campeon", "reservado",
    "1_finalista", "2_finalista", "3_finalista", "4_finalista",
]

_PG_REGULAR = "ARRAY[" + ",".join(f"'{k}'" for k in _KEYS_REGULAR) + "]"
_PG_CAMPEONATO = "ARRAY[" + ",".join(f"'{k}'" for k in _KEYS_CAMPEONATO) + "]"


def upgrade() -> None:
    # ── 1. Renombrar columna actual ────────────────────────────────────────
    op.alter_column(
        "usuario",
        "prediccion_actual",
        new_column_name="prediccion_actual_old",
    )

    # ── 2. Crear nueva columna JSONB ──────────────────────────────────────
    op.add_column(
        "usuario",
        sa.Column(
            "prediccion_actual",
            JSONB,
            nullable=False,
            server_default="{}",
        ),
    )

    # ── 3. Migrar datos CSV → JSONB ──────────────────────────────────────
    op.execute(f"""
        UPDATE usuario u
        SET prediccion_actual = COALESCE(
            (
                SELECT jsonb_object_agg(
                    CASE
                        WHEN COALESCE(
                            (SELECT puestos_a_premiar
                               FROM categoria_prediccion
                              WHERE id = u.buffer_categoria_id),
                            5
                        ) = 6
                        THEN ({_PG_CAMPEONATO})[t.ordinality::int]
                        ELSE ({_PG_REGULAR})[t.ordinality::int]
                    END,
                    t.elem::integer
                )
                FROM unnest(
                    string_to_array(u.prediccion_actual_old, ',')
                ) WITH ORDINALITY AS t(elem, ordinality)
                WHERE t.elem IS NOT NULL
                  AND trim(t.elem) != ''
            ),
            '{{}}'::jsonb
        )
        WHERE u.prediccion_actual_old IS NOT NULL
          AND trim(u.prediccion_actual_old) != '';
    """)

    # ── 4. Eliminar columna legacy ────────────────────────────────────────
    op.drop_column("usuario", "prediccion_actual_old")


def downgrade() -> None:
    op.alter_column(
        "usuario",
        "prediccion_actual",
        new_column_name="prediccion_actual_jsonb_bak",
    )

    op.add_column(
        "usuario",
        sa.Column(
            "prediccion_actual",
            sa.String(200),
            nullable=True,
            server_default="",
        ),
    )

    op.execute(f"""
        UPDATE usuario u
        SET prediccion_actual = (
            SELECT string_agg(val, ',' ORDER BY ord)
            FROM (
                SELECT
                    (u.prediccion_actual_jsonb_bak ->> k) AS val,
                    t.ordinality AS ord
                FROM unnest(
                    CASE
                        WHEN u.prediccion_actual_jsonb_bak ? 'gran_campeon'
                        THEN {_PG_CAMPEONATO}
                        ELSE {_PG_REGULAR}
                    END
                ) WITH ORDINALITY AS t(k, ordinality)
                WHERE u.prediccion_actual_jsonb_bak ? k
            ) kv
        )
        WHERE u.prediccion_actual_jsonb_bak IS NOT NULL
          AND u.prediccion_actual_jsonb_bak != '{{}}'::jsonb;
    """)

    op.execute("""
        UPDATE usuario
        SET prediccion_actual = ''
        WHERE prediccion_actual IS NULL;
    """)

    op.drop_column("usuario", "prediccion_actual_jsonb_bak")
