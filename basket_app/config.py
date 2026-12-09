import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_CSV = DATA_DIR / "Supermarket_dataset_PAI.csv"
ACTIVITY_LOG_PATH = DATA_DIR / "activity.log"
load_dotenv(PROJECT_ROOT / ".env")

DATABASE_URL = os.getenv("SUPABASE_DB_URL", "").strip()
if not DATABASE_URL:
    raise RuntimeError(
        "SUPABASE_DB_URL must be set. Copy .env.example to .env and add the "
        "PostgreSQL connection URI from Supabase Project Settings > Database."
    )

if "[YOUR-DATABASE-PASSWORD]" in DATABASE_URL:
    raise RuntimeError(
        "SUPABASE_DB_URL still contains the password placeholder. Run "
        "`python -m basket_app.env_setup` to enter the database password securely."
    )

if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg://", 1)
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)

if not DATABASE_URL.startswith("postgresql+psycopg://"):
    raise ValueError("SUPABASE_DB_URL must use PostgreSQL with the psycopg driver.")

PAI_SECRET_KEY = os.getenv("PAI_SECRET_KEY", "").strip()
if len(PAI_SECRET_KEY) < 32:
    raise RuntimeError(
        "PAI_SECRET_KEY must be at least 32 characters. Generate one with "
        "`openssl rand -hex 32` and set it in .env."
    )

API_BASE_URL = os.getenv("PAI_API_URL", "http://127.0.0.1:8000")
ALLOW_REGISTRATION = os.getenv("ALLOW_REGISTRATION", "true").strip().casefold() in {"1", "true", "yes", "on"}
