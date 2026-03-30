import os
from dotenv import load_dotenv

load_dotenv()

_DB_URL = os.getenv("DATABASE_URL", "sqlite:///bot_equino.db")


class Config:
    SQLALCHEMY_DATABASE_URI = _DB_URL
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SECRET_KEY = os.getenv("SECRET_KEY", "dev_key_123")
    VERIFY_TOKEN = os.getenv("VERIFY_TOKEN")
    ACCESS_TOKEN = os.getenv("ACCESS_TOKEN")
    PHONE_NUMBER_ID = os.getenv("PHONE_NUMBER_ID")
    ADMIN_NUMBER = os.getenv("ADMIN_NUMBER")

    # Cola de tareas asíncronas (Redis).
    # En desarrollo local basta con "redis://localhost:6379".
    REDIS_URL: str = os.getenv("REDIS_URL", "redis://localhost:6379")

    # SQLite: timeout ampliado a 30 s y FK enforcement activado por PRAGMA.
    # Se omite en PostgreSQL u otros motores para no pasar connect_args inválidos.
    if _DB_URL.startswith("sqlite"):
        SQLALCHEMY_ENGINE_OPTIONS = {"connect_args": {"timeout": 30}}
