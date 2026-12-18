import os
import secrets
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data"))).resolve()
UPLOADS_DIR = DATA_DIR / "uploads"
IMAGES_DIR = UPLOADS_DIR / "images"
RECEIPTS_DIR = DATA_DIR / "receipts"
DIGITAL_FILES_DIR = DATA_DIR / "files"
BACKUPS_DIR = DATA_DIR / "backups"

for _d in (DATA_DIR, UPLOADS_DIR, IMAGES_DIR, RECEIPTS_DIR, DIGITAL_FILES_DIR, BACKUPS_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def _load_or_create_secret(env_name: str, filename: str, nbytes: int = 32) -> str:
    val = os.getenv(env_name, "").strip()
    if val:
        return val
    secret_path = DATA_DIR / filename
    if secret_path.exists():
        stored = secret_path.read_text(encoding="utf-8").strip()
        if stored:
            return stored
    generated = secrets.token_urlsafe(nbytes)
    try:
        secret_path.write_text(generated, encoding="utf-8")
        os.chmod(secret_path, 0o600)
    except OSError:
        pass
    return generated


APP_HOST = os.getenv("APP_HOST", "0.0.0.0")
APP_PORT = int(os.getenv("APP_PORT", "8000"))
APP_ENV = os.getenv("APP_ENV", "production")
APP_URL = os.getenv("APP_URL", f"http://localhost:{APP_PORT}").rstrip("/")

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{(DATA_DIR / 'sitebuilder.db').as_posix()}")

SECRET_KEY = _load_or_create_secret("SECRET_KEY", ".secret_key", 32)
WEBHOOK_SECRET_DEFAULT = _load_or_create_secret("WEBHOOK_SECRET", ".webhook_secret", 24)

ADMIN_NAME = os.getenv("ADMIN_NAME", "مدیر فروشگاه").strip() or "مدیر فروشگاه"
ADMIN_IDENTIFIER = os.getenv("ADMIN_IDENTIFIER", "").strip()
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "").strip()

SEED_DEMO_DATA = os.getenv("SEED_DEMO_DATA", "true").strip().lower() in ("1", "true", "yes", "on")

MAX_IMAGE_BYTES = int(os.getenv("MAX_IMAGE_MB", "5")) * 1024 * 1024
MAX_FILE_BYTES = int(os.getenv("MAX_FILE_MB", "200")) * 1024 * 1024
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").strip().lower() in ("1", "true", "yes", "on")
