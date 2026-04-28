import os
import re
from dotenv import load_dotenv

load_dotenv()

# Número admin canónico (solo dígitos). Siempre tiene privilegios aunque NUMERO_ADMIN en .env difiera.
CANONICAL_ADMIN_DIGITS = "573008781862"


def _digits_only(phone: str | None) -> str:
    return re.sub(r"\D", "", str(phone or ""))

# ---------------------------------------------------------------------------
# Construcción de DATABASE_URL — prioridad explícita
# ---------------------------------------------------------------------------
#
# 1. Variables POSTGRES_* individuales (fuente única de verdad en Docker/VPS).
#    Docker inyecta POSTGRES_HOST=db; en local puede apuntar a localhost.
# 2. DATABASE_URL completa (plataformas cloud como Render, Railway o Heroku
#    que la inyectan directamente).
# 3. SQLite local (desarrollo sin PostgreSQL).
#
# Esto garantiza que la conexión siempre se construye desde una sola fuente,
# eliminando la desincronización entre docker-compose y el código Python.

_PG_USER = os.getenv("POSTGRES_USER")
_PG_PASS = os.getenv("POSTGRES_PASSWORD", "")
_PG_HOST = os.getenv("POSTGRES_HOST", "localhost")
_PG_PORT = os.getenv("POSTGRES_PORT", "5432")
_PG_DB   = os.getenv("POSTGRES_DB", "botequino_db")

if _PG_USER:
    # ── Camino 1: variables POSTGRES_* (Docker / .env del VPS) ──────────────
    _raw_db_url = f"postgresql://{_PG_USER}:{_PG_PASS}@{_PG_HOST}:{_PG_PORT}/{_PG_DB}"

elif os.getenv("DATABASE_URL"):
    # ── Camino 2: URL completa inyectada por plataforma cloud ────────────────
    # SQLAlchemy 1.4+ rechaza el esquema "postgres://" que emiten algunos PaaS.
    _raw_db_url = os.getenv("DATABASE_URL", "").replace("postgres://", "postgresql://", 1)

else:
    # ── Camino 3: SQLite para desarrollo local sin Docker ────────────────────
    _raw_db_url = "sqlite:///bot_equino.db"

# Normalización final (cubre el caso Camino 1 si alguien pasa "postgres://")
_DB_URL = _raw_db_url.replace("postgres://", "postgresql://", 1)

# Atributos internos de Config que deben estar poblados para que el bot
# pueda enviar mensajes. Se validan en create_app() → fail-fast.
_META_REQUIRED = ("ACCESS_TOKEN", "PHONE_NUMBER_ID")


class Config:
    SQLALCHEMY_DATABASE_URI    = _DB_URL
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SECRET_KEY   = os.getenv("SECRET_KEY", "dev_key_123")
    VERIFY_TOKEN = os.getenv("VERIFY_TOKEN")

    # Mapeados desde los nombres reales del .env (prefijo META_)
    ACCESS_TOKEN    = os.getenv("META_ACCESS_TOKEN")
    PHONE_NUMBER_ID = os.getenv("META_PHONE_ID")
    # Prefijo 57 alineado con ``from`` de la API de WhatsApp; ``NUMERO_ADMIN`` en .env lo sustituye.
    ADMIN_NUMBER    = os.getenv("NUMERO_ADMIN", "573008781862")

    # Cola de tareas asíncronas (Redis).
    REDIS_URL: str = os.getenv("REDIS_URL", "redis://localhost:6379")
    # Nombre RQ compartido por webhook (enqueue) y worker — fuente única de verdad.
    RQ_QUEUE_NAME: str = os.getenv("RQ_QUEUE_NAME", "mensajes_whatsapp")
    RQ_HIGH_QUEUE_NAME: str = os.getenv("RQ_HIGH_QUEUE_NAME", RQ_QUEUE_NAME)
    RQ_LOW_QUEUE_NAME: str = os.getenv("RQ_LOW_QUEUE_NAME", "calculos_pesados")

    if _DB_URL.startswith("sqlite"):
        SQLALCHEMY_ENGINE_OPTIONS = {"connect_args": {"timeout": 30}}
    else:
        SQLALCHEMY_ENGINE_OPTIONS = {
            "pool_size": 20,
            "max_overflow": 10,
            "pool_pre_ping": True,
        }

    @classmethod
    def validate(cls) -> None:
        """
        Fail-fast: infraestructura + Meta cuando la app no está en modo test.

        Valida URI de base de datos materializada (POSTGRES_* / DATABASE_URL /
        SQLite por defecto), REDIS_URL y credenciales Meta obligatorias.
        """
        uri = getattr(cls, "SQLALCHEMY_DATABASE_URI", None)
        if not uri or not str(uri).strip():
            raise EnvironmentError(
                "[Config] SQLALCHEMY_DATABASE_URI vacía: revisa POSTGRES_* o DATABASE_URL."
            )

        redis_u = getattr(cls, "REDIS_URL", None)
        if not redis_u or not str(redis_u).strip():
            raise EnvironmentError(
                "[Config] REDIS_URL ausente o vacía: el worker y la cola RQ no pueden arrancar."
            )

        missing = [var for var in _META_REQUIRED if not getattr(cls, var)]
        if missing:
            raise EnvironmentError(
                f"[Config] Credenciales de Meta ausentes o vacías: {missing}.\n"
                "  · En local:      define META_ACCESS_TOKEN y META_PHONE_ID en el archivo .env\n"
                "  · En producción: define las variables de entorno en el panel del servicio\n"
                "  La aplicación se detiene para no enviar peticiones corruptas a Meta API."
            )


def is_admin_sender(phone: str | None) -> bool:
    """True si el remitente coincide con ``Config.ADMIN_NUMBER`` o con el admin canónico."""
    d = _digits_only(phone)
    if not d:
        return False
    return d == _digits_only(str(Config.ADMIN_NUMBER)) or d == CANONICAL_ADMIN_DIGITS
