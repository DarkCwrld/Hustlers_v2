import os
import secrets
from datetime import timedelta

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


def _parse_int(value: str | None, default: int) -> int:
    try:
        parsed = int((value or "").strip())
        return parsed if parsed > 0 else default
    except (ValueError, TypeError):
        return default


def _normalize_database_url(raw_url: str | None) -> str:
    if not raw_url:
        os.makedirs(os.path.join(BASE_DIR, "instance"), exist_ok=True)
        return f"sqlite:///{os.path.join(BASE_DIR, 'instance', 'hustlers.db')}"
    if raw_url.startswith("postgres://"):
        return raw_url.replace("postgres://", "postgresql://", 1)
    return raw_url


ANGOLA_PROVINCES = [
    "Luanda",
    "Benguela",
    "Huambo",
    "Huíla",
    "Cabinda",
    "Cuanza Sul",
    "Cuanza Norte",
    "Malanje",
    "Uíge",
    "Zaire",
    "Namibe",
    "Bié",
    "Moxico",
    "Lunda Sul",
    "Lunda Norte",
    "Cunene",
    "Cuando Cubango",
    "Bengo",
]

MARKETPLACE_CATEGORIES = [
    ("eletronica", "Eletrónica", "cpu", 1),
    ("telemoveis", "Telemóveis", "phone", 2),
    ("computadores", "Computadores", "laptop", 3),
    ("vestuario", "Vestuário", "bag", 4),
    ("calcado", "Calçado", "tag", 5),
    ("perfumes", "Perfumes", "stars", 6),
    ("mobiliario", "Mobiliário", "house", 7),
    ("veiculos", "Veículos", "truck", 8),
    ("eletrodomesticos", "Eletrodomésticos", "plug", 9),
    ("imoveis", "Imóveis", "building", 10),
    ("beleza", "Beleza", "heart", 11),
    ("construcao", "Construção", "hammer", 12),
    ("educacao", "Educação", "book", 13),
    ("reparacoes", "Reparações", "tools", 14),
    ("transportes", "Transportes", "truck", 15),
    ("alimentacao", "Alimentação", "basket", 16),
    ("acessorios", "Acessórios", "watch", 17),
    ("outros", "Outros", "grid", 18),
]


class BaseConfig:
    SECRET_KEY = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
    DOCUMENT_ENCRYPTION_KEY = os.environ.get("DOCUMENT_ENCRYPTION_KEY") or SECRET_KEY
    SQLALCHEMY_DATABASE_URI = _normalize_database_url(os.environ.get("DATABASE_URL"))
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}

    UPLOAD_MAX_MB = _parse_int(os.environ.get("UPLOAD_MAX_MB"), 5)
    MAX_CONTENT_LENGTH = UPLOAD_MAX_MB * 1024 * 1024
    PUBLIC_UPLOAD_FOLDER = os.path.join(BASE_DIR, "storage", "public_uploads")
    PRIVATE_KYC_FOLDER = os.path.join(BASE_DIR, "storage", "private_kyc")
    KYC_RETENTION_DAYS = _parse_int(os.environ.get("KYC_RETENTION_DAYS"), 365)

    ADMIN_EMAIL = (os.environ.get("ADMIN_EMAIL") or "").strip().lower()
    ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD") or ""
    ADMIN_NAME = (os.environ.get("ADMIN_NAME") or "Administrador Hustlers").strip()

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)
    WTF_CSRF_TIME_LIMIT = 3600


class DevelopmentConfig(BaseConfig):
    DEBUG = True


class ProductionConfig(BaseConfig):
    DEBUG = False
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "true").lower() == "true"


class TestingConfig(BaseConfig):
    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"


CONFIG_MAP = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
}
