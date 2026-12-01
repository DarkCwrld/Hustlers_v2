from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from config import ANGOLA_PROVINCES
from app.extensions import db
from app.models import (
    Category,
    Favorite,
    PriceAlert,
    Publication,
    Review,
    SellerFollow,
    Transaction,
    User,
    UserSession,
)
from app.security import (
    get_current_user,
    is_valid_angolan_phone,
    login_required,
    normalize_angolan_phone,
    process_and_save_public_image,
)

accounts_bp = Blueprint("accounts", __name__, url_prefix="/conta")


@accounts_bp.route("/", methods=["GET", "POST"])
@login_required
def profile():
    user = get_current_user()

    if request.method == "POST":
        action = request.form.get("action")
        if action == "update_profile":
            full_name = (request.form.get("full_name") or "").strip()[:120]
            phone_raw = (request.form.get("phone") or "").strip()
            show_phone = request.form.get("show_phone_to")
            if len(full_name) < 3 or not is_valid_angolan_phone(phone_raw):
                flash("Nome ou telefone angolano inválido.", "danger")
                return redirect(url_for("accounts.profile")), 400
            if show_phone not in {"public", "requesters", "hidden"}:
                show_phone = "requesters"

            user.full_name = full_name
            user.phone = normalize_angolan_phone(phone_raw)
            user.location_province = (request.form.get("location_province") or user.location_province).strip()
            user.location_municipality = (
                request.form.get("location_municipality") or user.location_municipality
            ).strip()
            user.bio = (request.form.get("bio") or "").strip()[:400]
            user.show_phone_to = show_phone

            avatar_file = request.files.get("avatar")
            if avatar_file and avatar_file.filename:
                try:
                    url, _, _ = process_and_save_public_image(avatar_file, square_size=256, quality=78)
                    user.avatar_url = url
                except ValueError as exc:
                    flash(str(exc), "danger")
                    return redirect(url_for("accounts.profile")), 400

            db.session.commit()
            flash("Perfil e definições de privacidade guardados.", "success")
            return redirect(url_for("accounts.profile"))

        if action == "change_password":
            curr_pw = request.form.get("current_password") or ""
            new_pw = request.form.get("new_password") or ""
            if not check_password_hash(user.password_hash, curr_pw):
                flash("Palavra-passe atual incorreta.", "danger")
                return redirect(url_for("accounts.profile")), 400
            if len(new_pw) < 8:
                flash("A nova palavra-passe deve ter pelo menos 8 caracteres.", "danger")
                return redirect(url_for("accounts.profile")), 400
            user.password_hash = generate_password_hash(new_pw, method="scrypt")
            db.session.commit()
            flash("Palavra-passe atualizada com sucesso.", "success")
            return redirect(url_for("accounts.profile"))

        if action == "deactivate":
            user.status = "deactivated"
            Publication.query.filter_by(seller_id=user.id, status="active").update({"status": "paused"})
            UserSession.query.filter_by(user_id=user.id).delete()
            session.pop("session_token", None)
            db.session.commit()
            flash("Conta desativada conforme política de retenção de dados.", "info")
            return redirect(url_for("marketplace.home"))

    transactions = (
        Transaction.query.filter((Transaction.buyer_id == user.id) | (Transaction.seller_id == user.id))
        .order_by(Transaction.created_at.desc())
        .limit(20)
        .all()
    )
    reviews = (
        Review.query.filter_by(reviewee_id=user.id, is_moderated=False)
        .order_by(Review.created_at.desc())
        .limit(20)
        .all()
    )
    favorites = (
        Favorite.query.filter_by(user_id=user.id).order_by(Favorite.created_at.desc()).all()
    )
    alerts = PriceAlert.query.filter_by(user_id=user.id).order_by(PriceAlert.created_at.desc()).all()
    cat_map = {c.slug: c.name_pt for c in Category.query.all()}
    following = (
        SellerFollow.query.filter_by(follower_id=user.id)
        .order_by(SellerFollow.created_at.desc())
        .all()
    )

    return render_template(
        "accounts/profile.html",
        provinces=ANGOLA_PROVINCES,
        transactions=transactions,
        reviews=reviews,
        favorites=favorites,
        alerts=alerts,
        cat_map=cat_map,
        following=following,
    )


@accounts_bp.route("/favoritos/<int:pub_id>/toggle", methods=["POST"])
@login_required
def toggle_favorite(pub_id: int):
    user = get_current_user()
    Publication.query.get_or_404(pub_id)
    existing = Favorite.query.filter_by(user_id=user.id, publication_id=pub_id).first()
    if existing:
        db.session.delete(existing)
        flash("Removido dos favoritos.", "info")
    else:
        db.session.add(Favorite(user_id=user.id, publication_id=pub_id))
        flash("Guardado nos favoritos.", "success")
    db.session.commit()
    return redirect(request.referrer or url_for("marketplace.home"))


@accounts_bp.route("/alertas/criar", methods=["POST"])
@login_required
def create_alert():
    user = get_current_user()
    category_slug = (request.form.get("category_slug") or "all").strip()[:64]
    search_query = (request.form.get("search_query") or "").strip()[:100]
    location_province = (request.form.get("location_province") or "all").strip()[:64]
    min_price_kz = request.form.get("min_price_kz", type=int)
    max_price_kz = request.form.get("max_price_kz", type=int)

    if min_price_kz is not None and min_price_kz < 0:
        flash("Preço mínimo inválido.", "danger")
        return redirect(request.referrer or url_for("marketplace.home")), 400
    if max_price_kz is not None and max_price_kz < 0:
        flash("Preço máximo inválido.", "danger")
        return redirect(request.referrer or url_for("marketplace.home")), 400
    if min_price_kz is not None and max_price_kz is not None and min_price_kz > max_price_kz:
        flash("O preço mínimo não pode exceder o preço máximo.", "danger")
        return redirect(request.referrer or url_for("marketplace.home")), 400
    if category_slug != "all" and not Category.query.filter_by(slug=category_slug).first():
        flash("Categoria inválida.", "danger")
        return redirect(request.referrer or url_for("marketplace.home")), 400
    if location_province != "all" and location_province not in ANGOLA_PROVINCES:
        flash("Província inválida.", "danger")
        return redirect(request.referrer or url_for("marketplace.home")), 400
    if PriceAlert.query.filter_by(user_id=user.id).count() >= 25:
        flash("Atingiu o limite máximo de 25 alertas.", "warning")
        return redirect(request.referrer or url_for("marketplace.home")), 400

    db.session.add(
        PriceAlert(
            user_id=user.id,
            category_slug=category_slug,
            search_query=search_query,
            location_province=location_province,
            min_price_kz=min_price_kz,
            max_price_kz=max_price_kz,
            is_active=True,
        )
    )
    db.session.commit()
    flash("Alerta ativado! Será notificado quando surgirem novos produtos nesta faixa.", "success")
    return redirect(request.referrer or url_for("marketplace.home"))


@accounts_bp.route("/alertas/<int:alert_id>/alternar", methods=["POST"])
@login_required
def toggle_alert(alert_id: int):
    user = get_current_user()
    alert = PriceAlert.query.filter_by(id=alert_id, user_id=user.id).first_or_404()
    alert.is_active = not alert.is_active
    db.session.commit()
    flash("Estado do alerta atualizado.", "info")
    return redirect(url_for("accounts.profile"))


@accounts_bp.route("/alertas/<int:alert_id>/remover", methods=["POST"])
@login_required
def delete_alert(alert_id: int):
    user = get_current_user()
    alert = PriceAlert.query.filter_by(id=alert_id, user_id=user.id).first_or_404()
    db.session.delete(alert)
    db.session.commit()
    flash("Alerta removido.", "info")
    return redirect(url_for("accounts.profile"))


@accounts_bp.route("/seguir/<int:seller_id>/alternar", methods=["POST"])
@login_required
def toggle_follow(seller_id: int):
    user = get_current_user()
    if seller_id == user.id:
        flash("Não pode seguir a sua própria conta.", "warning")
        return redirect(request.referrer or url_for("marketplace.home")), 400
    seller = User.query.filter_by(id=seller_id, account_type="seller", status="active").first_or_404()
    existing = SellerFollow.query.filter_by(follower_id=user.id, seller_id=seller.id).first()
    if existing:
        db.session.delete(existing)
        flash(f"Deixou de seguir {seller.full_name}.", "info")
    else:
        db.session.add(SellerFollow(follower_id=user.id, seller_id=seller.id))
        flash(f"Passou a seguir {seller.full_name}. Receberá alertas quando publicar.", "success")
    db.session.commit()
    return redirect(request.referrer or url_for("marketplace.home"))
