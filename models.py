from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

class Usuario(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    telefono = db.Column(db.String(20), unique=True, nullable=False, index=True)
    nombre = db.Column(db.String(100))
    cedula = db.Column(db.String(20))
    paso_actual = db.Column(db.String(50), default="INICIO")
    puntos = db.Column(db.Integer, default=0)
    tipo_usuario = db.Column(db.String(20), default="normal")
    p1 = db.Column(db.String(10))
    p2 = db.Column(db.String(10))
    p3 = db.Column(db.String(10))
    p4 = db.Column(db.String(10))
    p5 = db.Column(db.String(10))

class Configuracion(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    categoria_activa = db.Column(db.String(100))
    estado_abierta = db.Column(db.Boolean, default=False)