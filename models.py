from flask_sqlalchemy import SQLAlchemy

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

    # Dinamica de competencia y puntos
    prediccion_actual = db.Column(db.String(200))
    puntos_ronda = db.Column(db.Integer, default=0)
    puntos_totales = db.Column(db.Integer, default=0)
    trivia_correctas = db.Column(db.Integer, default=0)


class EstadoGlobal(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    categoria_activa = db.Column(db.String(100), default="Ninguna")
    tipo_competencia = db.Column(db.String(20), default="regular")
    apuestas_abiertas = db.Column(db.Boolean, default=False)