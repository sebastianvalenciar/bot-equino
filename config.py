import os


DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///feria_local.db")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

ACCESS_TOKEN = os.getenv("ACCESS_TOKEN")
PHONE_ID = os.getenv("PHONE_ID")
ADMIN_NUMBER = os.getenv("ADMIN_NUMBER", "573008781862")
VERIFY_TOKEN = os.getenv("VERIFY_TOKEN", "feria_equina_2026")
