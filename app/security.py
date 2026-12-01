import base64
import hashlib
import io
import os
import re
import time
import uuid
from datetime import datetime, timezone
from functools import wraps
from typing import Callable

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from flask import abort, current_app, flash, g, redirect, request, session, url_for
from PIL import Image, ImageOps

from app.extensions import db
from app.models import Notification, User, UserSession

# In-memory sliding window buckets for login/report rate limiting
_RATE_BUCKETS: dict[str, list[float]] = {}


def _get_aes_key() -> bytes:
    raw = current_app.config["DOCUMENT_ENCRYPTION_KEY"]
    return hashlib.sha256(f"hustlers-kyc-v1:{raw}".encode("utf-8")).digest()


def encrypt_bytes(data: bytes) -> bytes:
    key = _get_aes_key()
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, data, None)
    return nonce + ct


def decrypt_bytes(payload: bytes) -> bytes:
    if len(payload) < 13:
        raise ValueError("Dados encriptados inválidos.")
    key = _get_aes_key()
    nonce, ct = payload[:12], payload[12:]
    return AESGCM(key).decrypt(nonce, ct, None)


def encrypt_text(text: str) -> str:
    return base64.b64encode(encrypt_bytes(text.encode("utf-8"))).decode("ascii")


def decrypt_text(encoded: str) -> str:
    return decrypt_bytes(base64.b64decode(encoded.encode("ascii"))).decode("utf-8")


def mask_sensitive(value: str, visible_end: int = 3) -> str:
    if not value:
        return ""
    if len(value) <= visible_end:
        return "*" * len(value)
    return ("*" * max(4, len(value) - visible_end)) + value[-visible_end:]


def resolve_confined_path(base_dir: str, filename: str) -> str:
    base_real = os.path.realpath(base_dir)
    target_real = os.path.realpath(os.path.join(base_real, filename))
    if not target_real.startswith(base_real + os.sep):
        raise ValueError("Tentativa de acesso fora do diretório permitido.")
    return target_real


def is_valid_angolan_phone(phone: str) -> bool:
    normalized = re.sub(r"[\s\-()]", "", phone or "")
    return bool(re.match(r"^(\+?244)?9\d{8}$", normalized))


def normalize_angolan_phone(phone: str) -> str:
    digits = re.sub(r"[^\d+]", "", phone or "")
    if digits.startswith("+244"):
        return digits
    if digits.startswith("244"):
        return f"+{digits}"
    if digits.startswith("9") and len(digits) == 9:
        return f"+244{digits}"
    return digits


def _validate_and_open_image(file_bytes: bytes) -> Image.Image:
    max_bytes = current_app.config["MAX_CONTENT_LENGTH"]
    if len(file_bytes) > max_bytes:
        raise ValueError(f"A imagem excede o limite de {current_app.config['UPLOAD_MAX_MB']} MB.")
    try:
        img = Image.open(io.BytesIO(file_bytes))
        img.verify()
        img = Image.open(io.BytesIO(file_bytes))
    except Exception as exc:
        raise ValueError("Ficheiro inválido. Envie apenas imagens JPEG, PNG ou WebP válidas.") from exc

    if (img.format or "").upper() not in {"JPEG", "PNG", "WEBP"}:
        raise ValueError("Formato de imagem não suportado. Utilize JPEG, PNG ou WebP.")
    return ImageOps.exif_transpose(img).convert("RGB")


def process_and_save_public_image(
    file_storage,
    max_width: int = 960,
    square_size: int | None = None,
    quality: int = 76,
) -> tuple[str, int, int]:
    raw = file_storage.read()
    img = _validate_and_open_image(raw)

    if square_size:
        img = ImageOps.fit(img, (square_size, square_size), method=Image.Resampling.LANCZOS)
    elif img.width > max_width:
        ratio = max_width / float(img.width)
        img = img.resize((max_width, max(1, int(img.height * ratio))), Image.Resampling.LANCZOS)

    os.makedirs(current_app.config["PUBLIC_UPLOAD_FOLDER"], exist_ok=True)
    filename = f"img_{uuid.uuid4().hex}.webp"
    target = resolve_confined_path(current_app.config["PUBLIC_UPLOAD_FOLDER"], filename)
    img.save(target, format="WEBP", quality=quality, method=6)
    return f"/uploads/{filename}", img.width, img.height


def process_and_save_private_kyc(file_storage) -> str:
    raw = file_storage.read()
    img = _validate_and_open_image(raw)
    if img.width > 1600:
        ratio = 1600 / float(img.width)
        img = img.resize((1600, max(1, int(img.height * ratio))), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)  # strips EXIF/GPS metadata completely
    encrypted_bytes = encrypt_bytes(buf.getvalue())

    os.makedirs(current_app.config["PRIVATE_KYC_FOLDER"], exist_ok=True)
    filename = f"kyc_{uuid.uuid4().hex}.enc"
    target = resolve_confined_path(current_app.config["PRIVATE_KYC_FOLDER"], filename)
    with open(target, "wb") as fh:
        fh.write(encrypted_bytes)
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    return filename


def create_notification(user_id: int, kind: str, title: str, body: str, link_url: str | None = None) -> None:
    db.session.add(
        Notification(
            user_id=user_id,
            kind=kind,
            title=title[:160],
            body=body,
            link_url=link_url,
        )
    )


def get_current_user() -> User | None:
    if hasattr(g, "_current_user"):
        return g._current_user
    token = session.get("session_token")
    if not token:
        g._current_user = None
        return None
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    sess = UserSession.query.filter_by(session_token_hash=token_hash).first()
    if not sess or sess.expires_at < datetime.now(timezone.utc).replace(tzinfo=None):
        if sess:
            db.session.delete(sess)
            db.session.commit()
        session.pop("session_token", None)
        g._current_user = None
        return None
    user = db.session.get(User, sess.user_id)
    if not user or user.status != "active":
        g._current_user = None
        return None
    g._current_user = user
    return user


def rate_limit(key_prefix: str, max_requests: int = 20, window_seconds: int = 600) -> Callable:
    def decorator(fn: Callable) -> Callable:
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if current_app.config.get("TESTING"):
                return fn(*args, **kwargs)
            ip = request.headers.get("X-Forwarded-For", request.remote_addr or "unknown").split(",")[0].strip()
            bucket_key = f"{key_prefix}:{ip}"
            now = time.time()
            timestamps = [t for t in _RATE_BUCKETS.get(bucket_key, []) if now - t < window_seconds]
            if len(timestamps) >= max_requests:
                flash("Muitas tentativas seguidas. Aguarde alguns minutos antes de tentar novamente.", "danger")
                return redirect(request.referrer or url_for("marketplace.home")), 429
            timestamps.append(now)
            _RATE_BUCKETS[bucket_key] = timestamps
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def login_required(fn: Callable) -> Callable:
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not get_current_user():
            flash("Por favor inicie sessão para continuar.", "warning")
            return redirect(url_for("auth.login", next=request.path))
        return fn(*args, **kwargs)

    return wrapper


def verified_seller_required(fn: Callable) -> Callable:
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if not user:
            flash("Por favor inicie sessão para continuar.", "warning")
            return redirect(url_for("auth.login", next=request.path))
        if user.account_type != "seller" or not user.is_verified_seller:
            flash(
                "Apenas contas de Vendedor (Tipo 2) com verificação documental aprovada podem publicar.",
                "warning",
            )
            return redirect(url_for("verification.status")), 403
        return fn(*args, **kwargs)

    return wrapper


def admin_required(fn: Callable) -> Callable:
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if not user or user.role != "admin":
            abort(403)
        return fn(*args, **kwargs)

    return wrapper
