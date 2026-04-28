from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, ClassVar

from sqlalchemy import JSON, func, select, text
from sqlalchemy.dialects.postgresql import JSONB

# PostgreSQL JSONB en producción; SQLite (tests en memoria) usa JSON.
_JSONB = JSONB().with_variant(JSON(), "sqlite")
from sqlalchemy.ext.hybrid import hybrid_property

from extensions import db


def _utcnow_naive() -> datetime:
    """UTC sin tzinfo para columnas DateTime legacy configuradas como naive."""
    return datetime.now(UTC).replace(tzinfo=None)


class Usuario(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    telefono = db.Column(db.String(20), unique=True, nullable=False)
    # Estado operativo del usuario en el bot (p. ej. activo / suspendido).
    # Distinto de ``categoria_prediccion.estado`` (ciclo de la competencia).
    estado = db.Column(
        db.String(20),
        nullable=False,
        default="activo",
        server_default=text("'activo'"),
    )
    rol = db.Column(db.String(20), default="aficionado")
    paso_actual = db.Column(db.String(50), default="inicio")
    acepto_terminos = db.Column(db.Boolean, default=False)

    # Datos de registro
    nombre = db.Column(db.String(100))
    cedula = db.Column(db.String(20))
    es_criador = db.Column(db.String(10))
    asociacion = db.Column(db.String(100))
    nombre_criadero = db.Column(db.String(100))

    # Dinámica de competencia
    # Acumulador JSONB — dict con llaves de etiqueta de puesto y valores de caballo_id.
    # Ejemplo Regular:        {"1°": 101, "2°": 87, "3°": 92, "4°": 45, "5°": 33}
    # Ejemplo Gran Campeonato (7): llaves = etiquetas UI (Gran Campeón, …).
    # Legacy 6 puestos:        {"gran_campeon": 101, "reservado": 87, …}
    # Siempre {} entre competencias; nunca NULL.
    prediccion_actual = db.Column(
        _JSONB, nullable=False, default=dict, server_default="{}"
    )
    # Token de versión del buffer: ID de la CategoriaPrediccion a la que pertenecen
    # los datos en prediccion_actual. Comparación O(1) — evita UPDATE masivos.
    buffer_categoria_id = db.Column(db.Integer, nullable=True)
    puntos_ronda = db.Column(db.Integer, default=0)

    # Puntuación denormalizada — se incrementa atómicamente cada vez que se
    # inserta un PuntosHistorico. Permite ORDER BY directo sin JOIN+GROUP BY.
    puntos_totales = db.Column(
        db.Integer, nullable=False, default=0, server_default="0"
    )
    # Jerarquía de mérito para desempate del ranking (tras puntos_totales):
    #   1º merito_categoria — puntos de la última feria calificada (se reemplaza).
    #   2º merito_trivia     — puntos de la última sesión de trivia (se reemplaza).
    #   3º id ASC — desempate determinista; alineado con logic.ranking._ranking_order_by().
    merito_categoria = db.Column(
        db.Integer, nullable=False, default=0, server_default="0"
    )
    merito_trivia = db.Column(
        db.Integer, nullable=False, default=0, server_default="0"
    )

    # Trivia: contadores de sesión (se resetean en cada partida)
    trivia_correctas = db.Column(db.Integer, default=0)
    trivia_index = db.Column(db.Integer, default=0)
    trivia_score = db.Column(db.Integer, default=0)

    __table_args__: ClassVar[tuple[Any, ...]] = (
        db.Index(
            "idx_ranking_merito",
            puntos_totales.desc(),
            merito_categoria.desc(),
            merito_trivia.desc(),
            id.asc(),
        ),
    )

    # ------------------------------------------------------------------
    # Puntuación consolidada — Única Fuente de Verdad: PuntosHistorico
    # ------------------------------------------------------------------

    @hybrid_property
    def total_score(self) -> int:
        """Suma en Python de todos los registros históricos del usuario."""
        result = (
            db.session.query(func.coalesce(func.sum(PuntosHistorico.puntos), 0))
            .filter(PuntosHistorico.usuario_id == self.id)
            .scalar()
        )
        return int(result or 0)

    @total_score.expression  # type: ignore[no-redef]
    def total_score(cls):  # noqa: N805
        """Subquery SQL para ORDER BY / WHERE a nivel de base de datos."""
        return (
            select(func.coalesce(func.sum(PuntosHistorico.puntos), 0))
            .where(PuntosHistorico.usuario_id == cls.id)
            .correlate(cls)
            .scalar_subquery()
        )


class ProcessedMessage(db.Model):
    """IDs de mensajes Meta ya procesados para deduplicar reintentos del webhook."""

    __tablename__ = "processed_messages"

    message_id = db.Column(db.String(128), primary_key=True)
    wa_id = db.Column(db.String(20), nullable=True, index=True)
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=_utcnow_naive,
        server_default=func.now(),
        index=True,
    )


class Asociacion(db.Model):
    """Asociación afiliada (catálogo). IDs se usan como ``button_reply`` / ``list_reply``."""

    __tablename__ = "asociacion"
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(100), nullable=False, unique=True)


class EstadoGlobal(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    categoria_activa = db.Column(db.String(100), default="Ninguna")
    tipo_competencia = db.Column(db.String(20), default="regular")
    apuestas_abiertas = db.Column(db.Boolean, default=False)


class PreguntaTrivia(db.Model):
    """Banco de preguntas de trivia asociadas a un evento (evento_id)."""
    __tablename__ = "pregunta_trivia"
    id = db.Column(db.Integer, primary_key=True)
    evento_id = db.Column(db.String(100), nullable=False, index=True)
    pregunta = db.Column(db.Text, nullable=False)
    # Opciones almacenadas como JSON: {"a": "...", "b": "...", "c": "..."}
    opciones = db.Column(db.JSON, nullable=False)
    respuesta_correcta = db.Column(db.String(10), nullable=False)
    activa = db.Column(db.Boolean, default=True, nullable=False)


class TriviaRespuesta(db.Model):
    """Registro de la respuesta de un usuario a una pregunta de trivia.

    La UniqueConstraint impide que un usuario responda la misma pregunta
    más de una vez, proporcionando idempotencia a nivel de DB.
    """
    __tablename__ = "trivia_respuesta"
    id = db.Column(db.Integer, primary_key=True)
    usuario_id = db.Column(
        db.Integer, db.ForeignKey("usuario.id"), nullable=False, index=True
    )
    pregunta_id = db.Column(
        db.Integer, db.ForeignKey("pregunta_trivia.id"), nullable=False, index=True
    )
    opcion_elegida = db.Column(db.String(10), nullable=False)
    es_correcta = db.Column(db.Boolean, nullable=False)
    creado_en = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint(
            "usuario_id", "pregunta_id", name="uq_trivia_usuario_pregunta"
        ),
    )


class CategoriaPrediccion(db.Model):
    """Categoría de competencia a la que los usuarios predicen un ganador.

    Ciclo de vida del campo `estado`:
        PREPARADA → (admin activar categoria <id>) → ABIERTA
        ABIERTA   → (admin cerrar <id>)            → CERRADA
        CERRADA   → (admin veredicto ...)           → PROCESADA

    `puestos_a_premiar`:
        5  → Competencia Regular        (1°, 2°, 3°, 4°, 5°)
        7  → Gran Campeonato            (7 puestos: GC, Reservado, 1°-5° Finalista)
    """
    __tablename__ = "categoria_prediccion"
    id = db.Column(db.Integer, primary_key=True)
    nombre_categoria = db.Column(db.String(150), nullable=False)
    activa = db.Column(db.Boolean, default=False, nullable=False)
    # Estados del ciclo de vida: PREPARADA | ABIERTA | CERRADA | PROCESADA
    estado = db.Column(db.String(20), nullable=False, default="PREPARADA")
    # 5 = Regular, 7 = Gran Campeonato
    puestos_a_premiar = db.Column(db.Integer, nullable=False, default=5)
    # Escala de puntos por posición — lista JSONB de enteros.
    #   Regular (5):    [50, 40, 30, 20, 10]
    #   Campeonato (7): [50, 40, 30, 20, 10, 10, 10] (por defecto en admin)
    # Configurable por categoría; si NULL → fallback de emergencia [1,1,...].
    puntos_config = db.Column(_JSONB, nullable=True)

    caballos = db.relationship(
        "CaballoPrediccion", backref="categoria", lazy="dynamic"
    )


class CaballoPrediccion(db.Model):
    """Caballo participante en una categoría de predicción."""
    __tablename__ = "caballo_prediccion"
    id = db.Column(db.Integer, primary_key=True)
    categoria_id = db.Column(
        db.Integer,
        db.ForeignKey("categoria_prediccion.id"),
        nullable=False,
        index=True,
    )
    nombre_caballo = db.Column(db.String(150), nullable=False)


class PrediccionUsuario(db.Model):
    """Registro de la predicción secuencial que un usuario hizo para una categoría.

    `secuencia_caballos`: IDs de CaballoPrediccion separados por coma, en orden
    de puesto elegido por el usuario.  Ej: "101,87,92,78,95"

    Un usuario sólo puede tener una predicción por categoría; si re-envía
    durante la ventana ABIERTA el registro se actualiza (upsert).

    La restricción ``uq_pred_usuario_categoria`` (UniqueConstraint explícito
    abajo y migración Alembic ``baseline001``) evita duplicados bajo carga.
    """
    __tablename__ = "prediccion_usuario"
    id = db.Column(db.Integer, primary_key=True)
    usuario_id = db.Column(
        db.Integer, db.ForeignKey("usuario.id"), nullable=False, index=True
    )
    categoria_id = db.Column(
        db.Integer, db.ForeignKey("categoria_prediccion.id"), nullable=False
    )
    # Secuencia de IDs de CaballoPrediccion separados por coma.
    secuencia_caballos = db.Column(db.String(200), nullable=False, default="")
    fecha_registro = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    __table_args__: ClassVar[tuple[Any, ...]] = (
        db.UniqueConstraint(
            "usuario_id", "categoria_id", name="uq_pred_usuario_categoria"
        ),
        db.Index("ix_prediccion_usuario_categoria_id", "categoria_id"),
    )


class PuntosHistorico(db.Model):
    """Registro inmutable de puntos — Única Fuente de Verdad para el ranking.

    Cubre tanto predicciones (tipo='PREDICCION') como trivia (tipo='TRIVIA').
    Para entradas de trivia: categoria_id=None, puesto=None.
    Idempotencia para veredictos: si existen filas con (categoria_id, tipo='PREDICCION'),
    el veredicto ya fue ejecutado.
    """
    __tablename__ = "puntos_historico"
    id = db.Column(db.Integer, primary_key=True)
    usuario_id = db.Column(
        db.Integer, db.ForeignKey("usuario.id"), nullable=False, index=True
    )
    # NULL para registros de trivia (no hay categoría asociada)
    categoria_id = db.Column(
        db.Integer, db.ForeignKey("categoria_prediccion.id"), nullable=True, index=True
    )
    puntos = db.Column(db.Integer, nullable=False)
    # NULL para registros de trivia (no hay posición)
    puesto = db.Column(db.Integer, nullable=True)
    # Origen del puntaje: 'PREDICCION' | 'TRIVIA'
    tipo = db.Column(db.String(20), nullable=False, default="PREDICCION")
    creado_en = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    # Índice compuesto: optimiza GROUP BY usuario_id + SUM(puntos) del ranking.
    __table_args__ = (
        db.Index("ix_ph_usuario_puntos", "usuario_id", "puntos"),
    )
