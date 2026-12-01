import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import pyotp
from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from app.auth.forms import LoginForm, RecoverConfirmForm, RecoverRequestForm, RegisterForm
from app.extensions import db
from app.models import User, UserSession
from app.security import (
    admin_required,
    get_current_user,
    is_valid_angolan_phone,
    login_required,
    normalize_angolan_phone,
    rate_limit,
)

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _issue_session(user: User) -> None:
    raw_token = secrets.token_hex(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    ua = (request.headers.get("User-Agent") or "")[:250]
    ip = (request.headers.get("X-Forwarded-For", request.remote_addr or ""))[:64]
    db.session.add(
        UserSession(
            session_token_hash=token_hash,
            user_id=user.id,
            ip_address=ip,
            user_agent=ua,
            expires_at=_utcnow() + timedelta(days=7),
        )
    )
    db.session.commit()
    session.permanent = True
    session["session_token"] = raw_token


@auth_bp.route("/register", methods=["GET", "POST"])
@rate_limit("register", max_requests=20, window_seconds=900)
def register():
    if get_current_user():
        return redirect(url_for("marketplace.home"))
    form = RegisterForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        phone_raw = form.phone.data.strip()
        if not is_valid_angolan_phone(phone_raw):
            flash("Número de telefone angolano inválido (ex: +244 923 000 000).", "danger")
            return render_template("auth/register.html", form=form), 400
        if User.query.filter_by(email=email).first():
            flash("Já existe uma conta registada com este e-mail.", "danger")
            return render_template("auth/register.html", form=form), 409

        account_type = form.account_type.data if form.account_type.data in {"buyer", "seller"} else "buyer"
        user = User(
            full_name=form.full_name.data.strip(),
            email=email,
            phone=normalize_angolan_phone(phone_raw),
            password_hash=generate_password_hash(form.password.data, method="scrypt"),
            location_province=form.location_province.data,
            location_municipality=form.location_municipality.data.strip(),
            account_type=account_type,
            role="user",
            is_verified_seller=False,
            show_phone_to="requesters",
            status="active",
        )
        db.session.add(user)
        db.session.commit()
        _issue_session(user)
        flash("Conta criada com sucesso!", "success")
        if account_type == "seller":
            return redirect(url_for("verification.status"))
        return redirect(url_for("marketplace.home"))

    return render_template("auth/register.html", form=form)


@auth_bp.route("/login", methods=["GET", "POST"])
@rate_limit("login", max_requests=25, window_seconds=600)
def login():
    if get_current_user():
        return redirect(url_for("marketplace.home"))
    form = LoginForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        user = User.query.filter_by(email=email).first()
        if not user:
            flash("Credenciais inválidas.", "danger")
            return render_template("auth/login.html", form=form), 401

        if user.locked_until and user.locked_until > _utcnow():
            flash("Conta temporariamente bloqueada por tentativas falhadas. Aguarde 10 minutos.", "danger")
            return render_template("auth/login.html", form=form), 429

        if not check_password_hash(user.password_hash, form.password.data):
            user.failed_login_attempts += 1
            if user.failed_login_attempts >= 5:
                user.locked_until = _utcnow() + timedelta(minutes=10)
            db.session.commit()
            flash("Credenciais inválidas.", "danger")
            return render_template("auth/login.html", form=form), 401

        if user.status != "active":
            flash(f"Conta indisponível ({user.status}).", "danger")
            return render_template("auth/login.html", form=form), 403

        if user.totp_enabled and user.totp_secret:
            code = (form.totp_code.data or "").strip()
            if not code or not pyotp.TOTP(user.totp_secret).verify(code, valid_window=1):
                flash("Introduza um código 2FA válido do seu autenticador.", "warning")
                return render_template("auth/login.html", form=form, requires_totp=True), 401

        user.failed_login_attempts = 0
        user.locked_until = None
        db.session.commit()
        _issue_session(user)
        flash(f"Bem-vindo de volta, {user.full_name}!", "success")
        next_url = request.args.get("next")
        if next_url and next_url.startswith("/"):
            return redirect(next_url)
        return redirect(url_for("marketplace.home"))

    can_claim_admin = (
        not (current_app.config.get("ADMIN_EMAIL") and current_app.config.get("ADMIN_PASSWORD"))
        and User.query.filter_by(role="admin").count() == 0
    )
    return render_template("auth/login.html", form=form, can_claim_admin=can_claim_admin)


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    raw_token = session.pop("session_token", None)
    if raw_token:
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        UserSession.query.filter_by(session_token_hash=token_hash).delete()
        db.session.commit()
    flash("Sessão terminada com segurança.", "info")
    return redirect(url_for("marketplace.home"))


@auth_bp.route("/recover", methods=["GET", "POST"])
@rate_limit("recover", max_requests=10, window_seconds=900)
def recover():
    req_form = RecoverRequestForm()
    conf_form = RecoverConfirmForm()
    preview_code = None

    if request.form.get("step") == "request" and req_form.validate_on_submit():
        email = req_form.email.data.strip().lower()
        user = User.query.filter_by(email=email, status="active").first()
        if user:
            code = secrets.token_hex(4).upper()
            user.recovery_token_hash = hashlib.sha256(code.encode("utf-8")).hexdigest()
            user.recovery_expires_at = _utcnow() + timedelta(minutes=30)
            db.session.commit()
            if current_app.config.get("DEBUG") or current_app.config.get("TESTING"):
                preview_code = code
        flash("Se o e-mail existir, gerámos um código válido por 30 minutos.", "info")
        return render_template(
            "auth/recover.html",
            req_form=req_form,
            conf_form=conf_form,
            step="confirm",
            preview_code=preview_code,
        )

    if request.form.get("step") == "confirm" and conf_form.validate_on_submit():
        email = conf_form.email.data.strip().lower()
        code = conf_form.code.data.strip().upper()
        user = User.query.filter_by(email=email, status="active").first()
        if (
            not user
            or not user.recovery_token_hash
            or not user.recovery_expires_at
            or user.recovery_expires_at <= _utcnow()
            or hashlib.sha256(code.encode("utf-8")).hexdigest() != user.recovery_token_hash
        ):
            flash("Código de recuperação inválido ou expirado.", "danger")
            return render_template("auth/recover.html", req_form=req_form, conf_form=conf_form, step="confirm"), 400

        user.password_hash = generate_password_hash(conf_form.new_password.data, method="scrypt")
        user.recovery_token_hash = None
        user.recovery_expires_at = None
        UserSession.query.filter_by(user_id=user.id).delete()
        db.session.commit()
        flash("Palavra-passe redefinida. Já pode iniciar sessão.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/recover.html", req_form=req_form, conf_form=conf_form, step="request")


@auth_bp.route("/admin-2fa/setup", methods=["POST"])
@admin_required
def setup_admin_2fa():
    user = get_current_user()
    secret = pyotp.random_base32()
    user.totp_secret = secret
    user.totp_enabled = False
    db.session.commit()
    flash(f"Chave secreta 2FA gerada: {secret}. Confirme com um código de 6 dígitos.", "info")
    return redirect(url_for("admin.dashboard"))


@auth_bp.route("/admin-2fa/enable", methods=["POST"])
@admin_required
def enable_admin_2fa():
    user = get_current_user()
    code = (request.form.get("code") or "").strip()
    if not user.totp_secret or not pyotp.TOTP(user.totp_secret).verify(code, valid_window=1):
        flash("Código 2FA inválido.", "danger")
        return redirect(url_for("admin.dashboard")), 400
    user.totp_enabled = True
    db.session.commit()
    flash("Autenticação multifator (2FA) ativada na sua conta administrativa.", "success")
    return redirect(url_for("admin.dashboard"))
