from flask import Blueprint, redirect, render_template, url_for

from app.extensions import db
from app.models import Notification
from app.security import get_current_user, login_required

notifications_bp = Blueprint("notifications", __name__, url_prefix="/notificacoes")


@notifications_bp.route("/")
@login_required
def index():
    user = get_current_user()
    items = (
        Notification.query.filter_by(user_id=user.id)
        .order_by(Notification.created_at.desc())
        .limit(60)
        .all()
    )
    return render_template("notifications/index.html", items=items)


@notifications_bp.route("/ler-todas", methods=["POST"])
@login_required
def mark_all_read():
    user = get_current_user()
    Notification.query.filter_by(user_id=user.id, is_read=False).update({"is_read": True})
    db.session.commit()
    return redirect(url_for("notifications.index"))
