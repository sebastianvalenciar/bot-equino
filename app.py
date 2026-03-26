from flask import Flask

from config import DATABASE_URL
from models import EstadoGlobal, Usuario, db
from routes.webhook import webhook_bp

app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = DATABASE_URL
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db.init_app(app)
app.register_blueprint(webhook_bp)


@app.route("/")
def home():
    return "Motor Equino Live", 200


with app.app_context():
    try:
        EstadoGlobal.query.first()
        Usuario.query.first()
    except Exception:
        db.session.rollback()
        db.drop_all()
        print("Detectada BD antigua. Reconstruyendo estructura...", flush=True)

    db.create_all()

    if not EstadoGlobal.query.first():
        db.session.add(EstadoGlobal())
        db.session.commit()
    print("BASE DE DATOS INICIALIZADA", flush=True)

if __name__ == "__main__":
    app.run(port=10000)