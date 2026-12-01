from flask import Blueprint, abort, flash, redirect, request, url_for

from app.extensions import db
from app.models import Review, Transaction
from app.security import create_notification, get_current_user, login_required

reviews_bp = Blueprint("reviews", __name__, url_prefix="/avaliacoes")


@reviews_bp.route("/criar/<int:tx_id>", methods=["POST"])
@login_required
def create_review(tx_id: int):
    user = get_current_user()
    tx = Transaction.query.get_or_404(tx_id)
    if user.id not in {tx.buyer_id, tx.seller_id}:
        abort(403)
    if tx.status != "completed":
        flash("As avaliações só ficam disponíveis após confirmação bilateral concluída.", "danger")
        return redirect(url_for("requests.cart")), 400
    if Review.query.filter_by(transaction_id=tx.id, reviewer_id=user.id).first():
        flash("Já avaliou esta transação.", "warning")
        return redirect(url_for("requests.cart")), 409

    rating = request.form.get("rating", type=int)
    comment = (request.form.get("comment") or "").strip()[:800]
    if rating is None or rating < 1 or rating > 5 or len(comment) < 5:
        flash("Indique uma nota de 1 a 5 estrelas e um comentário válido.", "danger")
        return redirect(url_for("requests.cart")), 400

    reviewee_id = tx.seller_id if user.id == tx.buyer_id else tx.buyer_id
    review_type = (
        ("service" if tx.publication.listing_type == "service" else "seller")
        if user.id == tx.buyer_id
        else "buyer"
    )
    db.session.add(
        Review(
            transaction_id=tx.id,
            reviewer_id=user.id,
            reviewee_id=reviewee_id,
            review_type=review_type,
            rating=rating,
            comment=comment,
        )
    )
    create_notification(
        reviewee_id,
        "review",
        "Nova avaliação recebida",
        f'{user.full_name} avaliou com {rating} estrela(s).',
        url_for("accounts.profile"),
    )
    db.session.commit()
    flash("Avaliação publicada com sucesso!", "success")
    return redirect(url_for("requests.cart", conv=tx.request.conversation.public_id))
