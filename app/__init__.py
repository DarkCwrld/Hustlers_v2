import os
from flask import Flask, render_template, send_from_directory
from config import CONFIG_MAP
from app.extensions import csrf, db, migrate
from app.models import Message, Notification, Conversation
from app.security import get_current_user
from app.seed import seed_initial_data


def create_app(config_name: str = "development") -> Flask:
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.from_object(CONFIG_MAP.get(config_name, CONFIG_MAP["development"]))

    os.makedirs(app.config["PUBLIC_UPLOAD_FOLDER"], exist_ok=True)
    os.makedirs(app.config["PRIVATE_KYC_FOLDER"], exist_ok=True)

    db.init_app(app)
    csrf.init_app(app)
    migrate.init_app(app, db)

    # Register modular Blueprints
    from app.auth.routes import auth_bp
    from app.marketplace.routes import marketplace_bp
    from app.accounts.routes import accounts_bp
    from app.verification.routes import verification_bp
    from app.requests.routes import requests_bp
    from app.chat.routes import chat_bp
    from app.reviews.routes import reviews_bp
    from app.reports.routes import reports_bp
    from app.notifications.routes import notifications_bp
    from app.admin.routes import admin_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(marketplace_bp)
    app.register_blueprint(accounts_bp)
    app.register_blueprint(verification_bp)
    app.register_blueprint(requests_bp)
    app.register_blueprint(chat_bp)
    app.register_blueprint(reviews_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(notifications_bp)
    app.register_blueprint(admin_bp)

    # Public resized images only (private KYC folder is NEVER exposed)
    @app.route("/uploads/<path:filename>")
    def uploaded_public_file(filename: str):
        return send_from_directory(app.config["PUBLIC_UPLOAD_FOLDER"], filename)

    @app.template_filter("format_kz")
    def format_kz_filter(value: int | float | None) -> str:
        if value is None:
            return "0 Kz"
        return f"{int(round(value)):,}".replace(",", ".") + " Kz"

    @app.context_processor
    def inject_globals():
        user = get_current_user()
        unread_notifications = 0
        unread_messages = 0
        if user:
            unread_notifications = Notification.query.filter_by(user_id=user.id, is_read=False).count()
            unread_messages = (
                db.session.query(Message)
                .join(Conversation, Conversation.id == Message.conversation_id)
                .filter(
                    (Conversation.buyer_id == user.id) | (Conversation.seller_id == user.id),
                    Message.sender_id != user.id,
                    Message.is_read.is_(False),
                )
                .count()
            )
        return {
            "current_user": user,
            "unread_notifications": unread_notifications,
            "unread_messages": unread_messages,
        }

    @app.after_request
    def apply_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        return response

    @app.errorhandler(403)
    def forbidden(_err):
        return render_template("errors/error.html", code=403, message="Acesso não autorizado."), 403

    @app.errorhandler(404)
    def not_found(_err):
        return render_template("errors/error.html", code=404, message="Página não encontrada."), 404

    @app.errorhandler(413)
    def too_large(_err):
        return render_template("errors/error.html", code=413, message="Ficheiro excede o tamanho máximo permitido."), 413

    with app.app_context():
        db.create_all()
        seed_initial_data()

    return app
