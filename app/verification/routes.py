import re
from datetime import datetime, timedelta, timezone

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for

from app.extensions import db
from app.models import UserVerification
from app.security import (
    create_notification,
    encrypt_text,
    get_current_user,
    is_valid_angolan_phone,
    login_required,
    mask_sensitive,
    normalize_angolan_phone,
    process_and_save_private_kyc,
)

verification_bp = Blueprint("verification", __name__, url_prefix="/verificacao")


@verification_bp.route("/", methods=["GET", "POST"])
@login_required
def status():
    user = get_current_user()
    verif = UserVerification.query.filter_by(user_id=user.id).first()

    if request.method == "POST":
        legal_name = (request.form.get("legal_name") or "").strip()[:140]
        nif = re.sub(r"\s+", "", (request.form.get("nif") or "").strip())
        bi_number = re.sub(r"\s+", "", (request.form.get("bi_number") or "").strip()).upper()
        phone_raw = (request.form.get("phone") or "").strip()
        bi_front = request.files.get("bi_front")
        bi_back = request.files.get("bi_back")

        if len(legal_name) < 5:
            flash("Indique o nome legal completo conforme consta no Bilhete de Identidade.", "danger")
            return redirect(url_for("verification.status")), 400
        if not re.match(r"^[A-Za-z0-9]{9,14}$", nif):
            flash("NIF inválido.", "danger")
            return redirect(url_for("verification.status")), 400
        if not re.match(r"^[A-Z0-9]{9,16}$", bi_number):
            flash("Número do Bilhete de Identidade inválido.", "danger")
            return redirect(url_for("verification.status")), 400
        if not is_valid_angolan_phone(phone_raw):
            flash("Número de telefone angolano inválido.", "danger")
            return redirect(url_for("verification.status")), 400
        if not bi_front or not bi_front.filename or not bi_back or not bi_back.filename:
            flash("É obrigatório enviar a frente e o verso do Bilhete de Identidade.", "danger")
            return redirect(url_for("verification.status")), 400

        try:
            front_filename = process_and_save_private_kyc(bi_front)
            back_filename = process_and_save_private_kyc(bi_back)
        except ValueError as exc:
            flash(str(exc), "danger")
            return redirect(url_for("verification.status")), 400

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        retention_date = now + timedelta(days=current_app.config["KYC_RETENTION_DAYS"])

        if not verif:
            verif = UserVerification(user_id=user.id)
            db.session.add(verif)

        verif.legal_name = legal_name
        verif.nif_encrypted = encrypt_text(nif)
        verif.nif_masked = mask_sensitive(nif, 3)
        verif.bi_number_encrypted = encrypt_text(bi_number)
        verif.bi_masked = mask_sensitive(bi_number, 4)
        verif.bi_front_path = front_filename
        verif.bi_back_path = back_filename
        verif.phone = normalize_angolan_phone(phone_raw)
        verif.status = "pending_review"
        verif.decision_reason = None
        verif.retention_delete_after = retention_date
        verif.submitted_at = now
        verif.reviewed_at = None

        user.account_type = "seller"
        user.is_verified_seller = False
        create_notification(
            user.id,
            "verification",
            "Documentos recebidos",
            "Os seus documentos BI/NIF foram encriptados e enviados para análise administrativa.",
            url_for("verification.status"),
        )
        db.session.commit()
        flash("Verificação submetida e encriptada com sucesso! Aguarde análise.", "success")
        return redirect(url_for("verification.status"))

    return render_template("verification/status.html", verif=verif)
