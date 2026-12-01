from werkzeug.security import generate_password_hash
from flask import current_app

from config import MARKETPLACE_CATEGORIES
from app.extensions import db
from app.models import Category, User


def seed_initial_data() -> None:
    for slug, name_pt, icon_name, sort_order in MARKETPLACE_CATEGORIES:
        if not Category.query.filter_by(slug=slug).first():
            db.session.add(Category(slug=slug, name_pt=name_pt, icon_name=icon_name, sort_order=sort_order))
    db.session.commit()

    admin_email = current_app.config.get("ADMIN_EMAIL", "")
    admin_password = current_app.config.get("ADMIN_PASSWORD", "")
    admin_name = current_app.config.get("ADMIN_NAME", "Administrador Hustlers")

    if admin_email and admin_password:
        admin_user = User.query.filter_by(email=admin_email).first()
        pw_hash = generate_password_hash(admin_password, method="scrypt")
        if admin_user:
            admin_user.role = "admin"
            admin_user.status = "active"
            admin_user.password_hash = pw_hash
        else:
            db.session.add(
                User(
                    full_name=admin_name,
                    email=admin_email,
                    phone="+244900000000",
                    password_hash=pw_hash,
                    location_province="Luanda",
                    location_municipality="Luanda",
                    account_type="buyer",
                    role="admin",
                    is_verified_seller=False,
                    show_phone_to="hidden",
                    status="active",
                )
            )
        db.session.commit()
