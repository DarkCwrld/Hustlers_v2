from flask import Blueprint, abort, flash, redirect, request, url_for

from app.extensions import db
from app.models import Conversation, Message
from app.security import create_notification, get_current_user, login_required

chat_bp = Blueprint("chat", __name__, url_prefix="/chat")


@chat_bp.route("/<string:public_id>/enviar", methods=["POST"])
@login_required
def send_message(public_id: str):
    user = get_current_user()
    conv = Conversation.query.filter_by(public_id=public_id).first_or_404()
    if user.id not in {conv.buyer_id, conv.seller_id}:
        abort(403)
    if conv.status in {"blocked", "closed"}:
        flash("Esta conversa está bloqueada ou encerrada.", "warning")
        return redirect(url_for("requests.cart", conv=conv.public_id)), 403

    body = (request.form.get("body") or "").strip()[:1500]
    if not body:
        flash("A mensagem não pode estar vazia.", "warning")
        return redirect(url_for("requests.cart", conv=conv.public_id)), 400

    db.session.add(Message(conversation_id=conv.id, sender_id=user.id, body=body))
    other_id = conv.seller_id if user.id == conv.buyer_id else conv.buyer_id
    create_notification(
        other_id,
        "message",
        "Nova mensagem no Carrinho",
        f'{user.full_name}: "{body[:65]}"',
        url_for("requests.cart", conv=conv.public_id),
    )
    db.session.commit()
    return redirect(url_for("requests.cart", conv=conv.public_id))


@chat_bp.route("/<string:public_id>/bloquear", methods=["POST"])
@login_required
def toggle_block(public_id: str):
    user = get_current_user()
    conv = Conversation.query.filter_by(public_id=public_id).first_or_404()
    if user.id not in {conv.buyer_id, conv.seller_id}:
        abort(403)

    if conv.status == "blocked" and conv.blocked_by_user_id == user.id:
        conv.status = "active"
        conv.blocked_by_user_id = None
        flash("Conversa desbloqueada.", "info")
    else:
        conv.status = "blocked"
        conv.blocked_by_user_id = user.id
        flash("Utilizador bloqueado nesta conversa.", "warning")
    db.session.commit()
    return redirect(url_for("requests.cart", conv=conv.public_id))
