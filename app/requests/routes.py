from datetime import datetime, timezone

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from app.extensions import db
from app.models import (
    Conversation,
    Message,
    Publication,
    Request as MarketRequest,
    Review,
    Transaction,
    TransactionConfirmation,
)
from app.security import create_notification, get_current_user, login_required

requests_bp = Blueprint("requests", __name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


@requests_bp.route("/pedidos/criar/<int:pub_id>", methods=["POST"])
@login_required
def create_request(pub_id: int):
    user = get_current_user()
    if request.form.get("safety_confirmed") != "true":
        flash(
            "É obrigatório confirmar a leitura das recomendações de segurança deslizando o controlo.",
            "danger",
        )
        return redirect(url_for("marketplace.detail", pub_id=pub_id)), 400

    pub = Publication.query.filter_by(id=pub_id, status="active").first_or_404()
    if pub.seller_id == user.id:
        flash("Não pode solicitar a sua própria publicação.", "warning")
        return redirect(url_for("marketplace.detail", pub_id=pub_id)), 400

    offered = request.form.get("offered_price_kz", type=int)
    agreed_price = offered if (offered is not None and offered >= 0) else pub.price_kz
    note = (request.form.get("note") or "").strip()[:600]

    req = MarketRequest(
        publication_id=pub.id,
        buyer_id=user.id,
        seller_id=pub.seller_id,
        agreed_price_kz=agreed_price,
        initial_note=note,
        safety_confirmed_at=_utcnow(),
        status="pending_seller_response",
    )
    db.session.add(req)
    db.session.flush()

    conv = Conversation(
        request_id=req.id,
        publication_id=pub.id,
        buyer_id=user.id,
        seller_id=pub.seller_id,
        status="active",
    )
    db.session.add(conv)
    db.session.flush()

    intro = note or f'Olá, tenho interesse em "{pub.title}" ({agreed_price} Kz).'
    db.session.add(Message(conversation_id=conv.id, sender_id=user.id, body=intro))

    tx = Transaction(
        request_id=req.id,
        publication_id=pub.id,
        buyer_id=user.id,
        seller_id=pub.seller_id,
        agreed_price_kz=agreed_price,
        status="pending",
    )
    db.session.add(tx)
    db.session.flush()

    db.session.add(
        TransactionConfirmation(transaction_id=tx.id, user_id=user.id, role="buyer", confirmed=False)
    )
    db.session.add(
        TransactionConfirmation(transaction_id=tx.id, user_id=pub.seller_id, role="seller", confirmed=False)
    )
    create_notification(
        pub.seller_id,
        "request_received",
        "Novo pedido recebido",
        f'{user.full_name} solicitou "{pub.title}".',
        url_for("requests.cart"),
    )
    db.session.commit()
    flash("Pedido enviado! Acompanhe a negociação no Carrinho.", "success")
    return redirect(url_for("requests.cart", conv=conv.public_id))


@requests_bp.route("/carrinho")
@login_required
def cart():
    user = get_current_user()
    items = (
        MarketRequest.query.filter(
            (MarketRequest.buyer_id == user.id) | (MarketRequest.seller_id == user.id)
        )
        .order_by(MarketRequest.updated_at.desc())
        .all()
    )
    selected_conv = request.args.get("conv")
    active_req = None
    if items:
        active_req = next(
            (i for i in items if i.conversation and i.conversation.public_id == selected_conv),
            items[0],
        )
        if active_req and active_req.conversation:
            Message.query.filter(
                Message.conversation_id == active_req.conversation.id,
                Message.sender_id != user.id,
                Message.is_read.is_(False),
            ).update({"is_read": True})
            db.session.commit()

    reviewed_tx_ids = {
        r.transaction_id for r in Review.query.filter_by(reviewer_id=user.id).all()
    }
    can_see_phone = False
    if active_req and active_req.seller:
        from app.marketplace.routes import can_view_seller_phone
        can_see_phone = can_view_seller_phone(active_req.seller, user)

    return render_template(
        "requests/cart.html",
        items=items,
        active_req=active_req,
        reviewed_tx_ids=reviewed_tx_ids,
        can_see_phone=can_see_phone,
    )


@requests_bp.route("/pedidos/<int:req_id>/estado", methods=["POST"])
@login_required
def update_status(req_id: int):
    user = get_current_user()
    req = MarketRequest.query.get_or_404(req_id)
    if user.id not in {req.buyer_id, req.seller_id}:
        abort(403)
    if req.status in {"completed", "cancelled", "rejected"}:
        flash("Este pedido já foi encerrado.", "warning")
        return redirect(url_for("requests.cart")), 400

    next_status = request.form.get("status")
    is_seller = user.id == req.seller_id
    seller_allowed = {"accepted", "rejected", "negotiation", "awaiting_delivery"}
    buyer_allowed = {"negotiation", "cancelled"}

    if (is_seller and next_status not in seller_allowed) or (not is_seller and next_status not in buyer_allowed):
        abort(403)

    new_price = request.form.get("agreed_price_kz", type=int)
    if new_price is not None and new_price >= 0:
        req.agreed_price_kz = new_price
        if req.transaction:
            req.transaction.agreed_price_kz = new_price

    req.status = next_status
    if next_status in {"cancelled", "rejected"} and req.transaction:
        req.transaction.status = "cancelled"

    other_id = req.buyer_id if is_seller else req.seller_id
    create_notification(
        other_id,
        f"request_{next_status}",
        "Atualização do pedido",
        f'O pedido {req.public_id} passou para o estado: {next_status}.',
        url_for("requests.cart"),
    )
    db.session.commit()
    flash("Estado do pedido atualizado.", "success")
    return redirect(url_for("requests.cart", conv=req.conversation.public_id))


@requests_bp.route("/pedidos/<int:req_id>/confirmar", methods=["POST"])
@login_required
def confirm_bilateral(req_id: int):
    user = get_current_user()
    req = MarketRequest.query.get_or_404(req_id)
    if user.id not in {req.buyer_id, req.seller_id}:
        abort(403)
    tx = req.transaction
    if not tx or tx.status in {"cancelled", "suspended"} or req.status in {"cancelled", "rejected"}:
        flash("Transação não elegível para confirmação.", "danger")
        return redirect(url_for("requests.cart")), 400

    conf = TransactionConfirmation.query.filter_by(transaction_id=tx.id, user_id=user.id).first()
    if conf:
        conf.confirmed = True
        conf.confirmed_at = _utcnow()

    db.session.flush()
    all_confs = TransactionConfirmation.query.filter_by(transaction_id=tx.id).all()
    buyer_ok = any(c.role == "buyer" and c.confirmed for c in all_confs)
    seller_ok = any(c.role == "seller" and c.confirmed for c in all_confs)

    if buyer_ok and seller_ok:
        tx.status = "completed"
        tx.completed_at = _utcnow()
        req.status = "completed"
        create_notification(req.buyer_id, "tx_done", "Transação concluída", "Ambas as partes confirmaram.", url_for("requests.cart"))
        create_notification(req.seller_id, "tx_done", "Transação concluída", "Ambas as partes confirmaram.", url_for("requests.cart"))
        flash("Transação confirmada por ambas as partes e concluída!", "success")
    else:
        req.status = "awaiting_seller_confirmation" if buyer_ok else "awaiting_buyer_confirmation"
        other_id = req.seller_id if user.id == req.buyer_id else req.buyer_id
        create_notification(
            other_id,
            "confirmation_needed",
            "Falta a sua confirmação",
            f"A outra parte confirmou o pedido {req.public_id}.",
            url_for("requests.cart"),
        )
        flash("A sua confirmação foi registada. A transação só conclui quando ambas as partes confirmarem.", "info")

    db.session.commit()
    return redirect(url_for("requests.cart", conv=req.conversation.public_id))


@requests_bp.route("/pedidos/<int:req_id>/disputa", methods=["POST"])
@login_required
def open_dispute(req_id: int):
    user = get_current_user()
    req = MarketRequest.query.get_or_404(req_id)
    if user.id not in {req.buyer_id, req.seller_id}:
        abort(403)
    reason = (request.form.get("reason") or "").strip()[:1000]
    if len(reason) < 10:
        flash("Descreva o motivo da disputa com pelo menos 10 caracteres.", "danger")
        return redirect(url_for("requests.cart")), 400

    req.status = "disputed"
    if req.transaction:
        req.transaction.status = "disputed"
        req.transaction.dispute_reason = reason
        req.transaction.dispute_opened_by = user.id
    db.session.commit()
    flash("Disputa registada para revisão administrativa.", "warning")
    return redirect(url_for("requests.cart", conv=req.conversation.public_id))
