import os
from datetime import datetime, timezone

from flask import Blueprint, Response, abort, current_app, flash, redirect, render_template, request, url_for
from sqlalchemy import func
from werkzeug.security import generate_password_hash

from app.auth.routes import _issue_session
from app.extensions import db
from app.models import (
    AdminAction,
    Category,
    Conversation,
    Publication,
    Report,
    Request as MarketRequest,
    Review,
    Transaction,
    User,
    UserSession,
    UserVerification,
)
from app.security import (
    admin_required,
    create_notification,
    decrypt_bytes,
    decrypt_text,
    get_current_user,
    rate_limit,
    resolve_confined_path,
)

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def _log_admin_action(admin_id: int, action_type: str, target_type: str, target_id: str, reason: str) -> None:
    db.session.add(
        AdminAction(
            admin_id=admin_id,
            action_type=action_type,
            target_type=target_type,
            target_id=target_id,
            reason=reason,
        )
    )


@admin_bp.route("/claim", methods=["GET", "POST"])
@rate_limit("admin_claim", max_requests=10, window_seconds=900)
def claim_initial_admin():
    if current_app.config.get("ADMIN_EMAIL") and current_app.config.get("ADMIN_PASSWORD"):
        abort(403)
    if User.query.filter_by(role="admin").count() > 0:
        flash("Já existe um administrador configurado.", "warning")
        return redirect(url_for("auth.login"))

    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        if len(full_name) < 3 or "@" not in email or len(password) < 10:
            flash("Preencha nome, e-mail válido e palavra-passe forte (mín. 10 caracteres).", "danger")
            return render_template("admin/claim.html"), 400
        if User.query.filter_by(email=email).first():
            flash("Este e-mail já está registado.", "danger")
            return render_template("admin/claim.html"), 409

        admin = User(
            full_name=full_name,
            email=email,
            phone="+244900000000",
            password_hash=generate_password_hash(password, method="scrypt"),
            location_province="Luanda",
            location_municipality="Luanda",
            account_type="buyer",
            role="admin",
            is_verified_seller=False,
            show_phone_to="hidden",
            status="active",
        )
        db.session.add(admin)
        db.session.commit()
        _issue_session(admin)
        flash("Administrador inicial configurado com sucesso.", "success")
        return redirect(url_for("admin.dashboard"))

    return render_template("admin/claim.html")


@admin_bp.route("/")
@admin_required
def dashboard():
    metrics = {
        "total_users": User.query.filter_by(role="user").count(),
        "buyers": User.query.filter_by(role="user", account_type="buyer").count(),
        "sellers": User.query.filter_by(role="user", account_type="seller").count(),
        "pending_verifications": UserVerification.query.filter_by(status="pending_review").count(),
        "active_publications": Publication.query.filter_by(status="active").count(),
        "removed_publications": Publication.query.filter_by(status="removed").count(),
        "total_requests": MarketRequest.query.count(),
        "completed_transactions": Transaction.query.filter_by(status="completed").count(),
        "disputes": Transaction.query.filter_by(status="disputed").count(),
        "reported_users": Report.query.filter(
            Report.target_type.in_(["seller", "buyer"]), Report.status.in_(["open", "reviewing"])
        ).count(),
        "reported_publications": Report.query.filter(
            Report.target_type == "publication", Report.status.in_(["open", "reviewing"])
        ).count(),
        "reported_conversations": Report.query.filter(
            Report.target_type == "conversation", Report.status.in_(["open", "reviewing"])
        ).count(),
    }

    category_stats = (
        db.session.query(Category.name_pt, func.count(Publication.id))
        .outerjoin(Publication, (Publication.category_id == Category.id) & (Publication.status != "removed"))
        .group_by(Category.id)
        .order_by(func.count(Publication.id).desc())
        .limit(8)
        .all()
    )
    verifications = UserVerification.query.order_by(UserVerification.submitted_at.desc()).limit(30).all()
    users = User.query.filter_by(role="user").order_by(User.created_at.desc()).limit(40).all()
    publications = Publication.query.order_by(Publication.created_at.desc()).limit(40).all()
    transactions = Transaction.query.order_by(Transaction.created_at.desc()).limit(40).all()
    reports = Report.query.order_by(Report.created_at.desc()).limit(40).all()
    reviews = Review.query.order_by(Review.created_at.desc()).limit(30).all()
    audit_logs = AdminAction.query.order_by(AdminAction.created_at.desc()).limit(60).all()

    return render_template(
        "admin/dashboard.html",
        metrics=metrics,
        category_stats=category_stats,
        verifications=verifications,
        users=users,
        publications=publications,
        transactions=transactions,
        reports=reports,
        reviews=reviews,
        audit_logs=audit_logs,
        decrypt_text=decrypt_text,
    )


@admin_bp.route("/verificacoes/<int:verif_id>/documento/<string:side>")
@admin_required
def view_kyc_document(verif_id: int, side: str):
    if side not in {"front", "back"}:
        abort(400)
    admin = get_current_user()
    verif = UserVerification.query.get_or_404(verif_id)
    filename = verif.bi_front_path if side == "front" else verif.bi_back_path

    _log_admin_action(
        admin.id,
        "view_identity_document",
        "user_verification",
        str(verif.id),
        f"Visualização administrativa do BI ({side}) para verificação KYC",
    )
    db.session.commit()

    if not filename:
        abort(404)
    safe_path = resolve_confined_path(current_app.config["PRIVATE_KYC_FOLDER"], filename)
    if not os.path.isfile(safe_path):
        abort(404)
    with open(safe_path, "rb") as fh:
        encrypted = fh.read()
    plain_jpeg = decrypt_bytes(encrypted)
    return Response(
        plain_jpeg,
        mimetype="image/jpeg",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@admin_bp.route("/verificacoes/<int:verif_id>/decisao", methods=["POST"])
@admin_required
def decide_verification(verif_id: int):
    admin = get_current_user()
    verif = UserVerification.query.get_or_404(verif_id)
    decision = request.form.get("status")
    reason = (request.form.get("reason") or "").strip()[:500]
    if decision not in {"approved", "rejected", "requires_more_info"}:
        abort(400)
    if decision != "approved" and len(reason) < 5:
        flash("Indique o motivo da decisão.", "danger")
        return redirect(url_for("admin.dashboard")), 400

    verif.status = decision
    verif.reviewer_id = admin.id
    verif.decision_reason = reason or "Documentação validada."
    verif.reviewed_at = datetime.now(timezone.utc).replace(tzinfo=None)

    if decision == "approved":
        verif.user.account_type = "seller"
        verif.user.is_verified_seller = True
        create_notification(
            verif.user_id,
            "verification_approved",
            "Conta de Vendedor Aprovada",
            "Já pode criar publicações no Hustlers.",
            url_for("marketplace.manage_publications"),
        )
    else:
        verif.user.is_verified_seller = False
        create_notification(
            verif.user_id,
            "verification_rejected",
            "Atualização na Verificação",
            f"Estado: {decision}. Motivo: {reason}",
            url_for("verification.status"),
        )

    _log_admin_action(
        admin.id,
        f"verification_{decision}",
        "user_verification",
        str(verif.id),
        verif.decision_reason,
    )
    db.session.commit()
    flash("Decisão registada.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/utilizadores/<int:user_id>/moderar", methods=["POST"])
@admin_required
def moderate_user(user_id: int):
    admin = get_current_user()
    target = User.query.filter_by(id=user_id, role="user").first_or_404()
    action = request.form.get("action")
    reason = (request.form.get("reason") or "").strip()[:500]
    if len(reason) < 5:
        flash("Motivo obrigatório (mín. 5 caracteres).", "danger")
        return redirect(url_for("admin.dashboard")), 400

    if action in {"suspended", "blocked", "deactivated"}:
        target.status = action
        target.suspension_reason = reason
        UserSession.query.filter_by(user_id=target.id).delete()
        Publication.query.filter_by(seller_id=target.id, status="active").update({"status": "paused"})
    elif action == "restore":
        target.status = "active"
        target.suspension_reason = None
    else:
        abort(400)

    _log_admin_action(admin.id, f"user_{action}", "user", str(target.id), reason)
    db.session.commit()
    flash("Utilizador atualizado.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/publicacoes/<int:pub_id>/moderar", methods=["POST"])
@admin_required
def moderate_publication(pub_id: int):
    admin = get_current_user()
    pub = Publication.query.get_or_404(pub_id)
    action = request.form.get("action")
    reason = (request.form.get("reason") or "").strip()[:500]
    if len(reason) < 5:
        flash("Indique o motivo.", "danger")
        return redirect(url_for("admin.dashboard")), 400

    if action == "remove":
        pub.status = "removed"
        pub.moderation_reason = reason
    elif action == "suspend":
        pub.status = "under_moderation"
        pub.moderation_reason = reason
    elif action == "restore":
        pub.status = "active"
        pub.moderation_reason = None
    elif action == "feature":
        pub.is_featured = not pub.is_featured
    else:
        abort(400)

    _log_admin_action(admin.id, f"publication_{action}", "publication", str(pub.id), reason)
    db.session.commit()
    flash("Publicação moderada.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/transacoes/<int:tx_id>/resolver", methods=["POST"])
@admin_required
def resolve_transaction(tx_id: int):
    admin = get_current_user()
    tx = Transaction.query.get_or_404(tx_id)
    status = request.form.get("status")
    reason = (request.form.get("reason") or "").strip()[:800]
    if status not in {"completed", "cancelled", "suspended"} or len(reason) < 5:
        abort(400)

    tx.status = status
    tx.resolution_notes = reason
    if status == "completed":
        tx.completed_at = datetime.now(timezone.utc).replace(tzinfo=None)
        tx.request.status = "completed"
    else:
        tx.request.status = "cancelled"

    _log_admin_action(admin.id, f"transaction_{status}", "transaction", str(tx.id), reason)
    db.session.commit()
    flash("Disputa/transação atualizada.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/conversas/<string:public_id>/auditar", methods=["POST"])
@admin_required
def inspect_conversation(public_id: str):
    admin = get_current_user()
    reason = (request.form.get("reason") or "").strip()[:400]
    if len(reason) < 8:
        flash("É obrigatória uma justificação detalhada (mín. 8 caracteres) para auditar conversas.", "danger")
        return redirect(url_for("admin.dashboard")), 400

    conv = Conversation.query.filter_by(public_id=public_id).first_or_404()
    _log_admin_action(admin.id, "inspect_reported_conversation", "conversation", public_id, reason)
    db.session.commit()
    return render_template("admin/conversation_audit.html", conv=conv, reason=reason)


@admin_bp.route("/denuncias/<int:report_id>/resolver", methods=["POST"])
@admin_required
def resolve_report(report_id: int):
    admin = get_current_user()
    rep = Report.query.get_or_404(report_id)
    status = request.form.get("status")
    notes = (request.form.get("notes") or "Analisado pela moderação.").strip()[:600]
    if status not in {"reviewing", "resolved", "dismissed"}:
        abort(400)

    rep.status = status
    rep.assigned_admin_id = admin.id
    rep.resolution_notes = notes
    _log_admin_action(admin.id, f"report_{status}", "report", str(rep.id), notes)
    db.session.commit()
    flash("Denúncia atualizada.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/avaliacoes/<int:review_id>/moderar", methods=["POST"])
@admin_required
def moderate_review(review_id: int):
    admin = get_current_user()
    rev = Review.query.get_or_404(review_id)
    reason = (request.form.get("reason") or "Violação das normas.").strip()[:400]
    rev.is_moderated = not rev.is_moderated
    rev.moderation_reason = reason if rev.is_moderated else None
    _log_admin_action(
        admin.id,
        "review_hidden" if rev.is_moderated else "review_restored",
        "review",
        str(rev.id),
        reason,
    )
    db.session.commit()
    flash("Avaliação moderada.", "info")
    return redirect(url_for("admin.dashboard"))
