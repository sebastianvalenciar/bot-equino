from datetime import datetime

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import func, select
from sqlalchemy.ext.hybrid import hybrid_property

db = SQLAlchemy()


class Usuario(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    telefono = db.Column(db.String(20), unique=True, nullable=False)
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
    prediccion_actual = db.Column(db.String(200))
    puntos_ronda = db.Column(db.Integer, default=0)

    # Trivia: contadores de sesión (se resetean en cada partida)
    trivia_correctas = db.Column(db.Integer, default=0)
    trivia_index = db.Column(db.Integer, default=0)
    trivia_score = db.Column(db.Integer, default=0)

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


class CategoriaPrediccion(db.Model):
    """Categoría de competencia a la que los usuarios predicen un ganador.

    Ciclo de vida del campo `estado`:
        PREPARADA → (admin activar categoria <id>) → ABIERTA
        ABIERTA   → (admin cerrar <id>)            → CERRADA
        CERRADA   → (admin veredicto ...)           → PROCESADA
    """
    __tablename__ = "categoria_prediccion"
    id = db.Column(db.Integer, primary_key=True)
    nombre_categoria = db.Column(db.String(150), nullable=False)
    activa = db.Column(db.Boolean, default=False, nullable=False)
    # Estados del ciclo de vida: PREPARADA | ABIERTA | CERRADA | PROCESADA
    estado = db.Column(db.String(20), nullable=False, default="PREPARADA")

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
    """Registro de la predicción que un usuario hizo para una categoría."""
    __tablename__ = "prediccion_usuario"
    id = db.Column(db.Integer, primary_key=True)
    usuario_id = db.Column(
        db.Integer, db.ForeignKey("usuario.id"), nullable=False, index=True
    )
    categoria_id = db.Column(
        db.Integer, db.ForeignKey("categoria_prediccion.id"), nullable=False
    )
    caballo_id = db.Column(
        db.Integer, db.ForeignKey("caballo_prediccion.id"), nullable=False
    )
    fecha_registro = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    # Un usuario sólo puede tener una predicción activa por categoría.
    # Si cambia de opinión se actualiza el registro existente.
    __table_args__ = (
        db.UniqueConstraint(
            "usuario_id", "categoria_id", name="uq_pred_usuario_categoria"
        ),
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
