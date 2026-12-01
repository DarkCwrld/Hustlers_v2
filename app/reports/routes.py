from flask import Blueprint, flash, redirect, request, url_for

from app.extensions import db
from app.models import Report
from app.security import get_current_user, login_required, rate_limit

reports_bp = Blueprint("reports", __name__, url_prefix="/denuncias")

VALID_TARGETS = {"seller", "buyer", "publication", "conversation", "review"}
VALID_REASONS = {
    "suspicious_seller",
    "suspicious_buyer",
    "fraudulent_publication",
    "fake_product",
    "suspicious_conversation",
    "harassment",
    "spam",
    "misleading_price",
    "other",
}


@reports_bp.route("/enviar", methods=["POST"])
@login_required
@rate_limit("reports", max_requests=15, window_seconds=900)
def submit_report():
    user = get_current_user()
    target_type = (request.form.get("target_type") or "").strip()
    target_id = (request.form.get("target_id") or "").strip()[:64]
    reason_category = (request.form.get("reason_category") or "").strip()
    details = (request.form.get("details") or "").strip()[:1200]

    if target_type not in VALID_TARGETS or reason_category not in VALID_REASONS or not target_id or len(details) < 10:
        flash("Dados de denúncia inválidos. Descreva o motivo com pelo menos 10 caracteres.", "danger")
        return redirect(request.referrer or url_for("marketplace.home")), 400

    db.session.add(
        Report(
            reporter_id=user.id,
            target_type=target_type,
            target_id=target_id,
            reason_category=reason_category,
            details=details,
            status="open",
        )
    )
    db.session.commit()
    flash("Denúncia registada para análise administrativa.", "success")
    return redirect(request.referrer or url_for("marketplace.home"))
