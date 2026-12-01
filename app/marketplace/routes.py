import hashlib
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from sqlalchemy import func

from config import ANGOLA_PROVINCES
from app.extensions import db
from app.models import (
    Category,
    Favorite,
    PriceAlert,
    Publication,
    PublicationImage,
    Request,
    Review,
    SellerFollow,
    User,
)
from app.security import (
    create_notification,
    get_current_user,
    process_and_save_public_image,
    verified_seller_required,
)

marketplace_bp = Blueprint("marketplace", __name__)


def can_view_seller_phone(seller: User, viewer: User | None) -> bool:
    if viewer and viewer.id == seller.id:
        return True
    if seller.show_phone_to == "public":
        return True
    if seller.show_phone_to == "hidden":
        return False
    if seller.show_phone_to == "requesters" and viewer:
        req = Request.query.filter(
            Request.seller_id == seller.id,
            Request.buyer_id == viewer.id,
            Request.status.notin_(["cancelled", "rejected"]),
        ).first()
        return req is not None
    return False


def _seller_rating_map(seller_ids: list[int]) -> dict[int, tuple[float, int]]:
    if not seller_ids:
        return {}
    rows = (
        db.session.query(
            Review.reviewee_id,
            func.round(func.avg(Review.rating), 1),
            func.count(Review.id),
        )
        .filter(Review.reviewee_id.in_(seller_ids), Review.is_moderated.is_(False))
        .group_by(Review.reviewee_id)
        .all()
    )
    return {uid: (float(avg or 0), int(cnt or 0)) for uid, avg, cnt in rows}


@marketplace_bp.route("/")
def home():
    viewer = get_current_user()
    categories = Category.query.order_by(Category.sort_order.asc()).all()

    q = (request.args.get("q") or "").strip()
    cat_slug = (request.args.get("category") or "all").strip()
    province = (request.args.get("province") or "all").strip()
    condition = (request.args.get("condition") or "all").strip()
    listing_type = (request.args.get("listing_type") or "all").strip()
    sort = (request.args.get("sort") or "recent").strip()
    min_price = request.args.get("min_price", type=int)
    max_price = request.args.get("max_price", type=int)
    page = max(1, request.args.get("page", 1, type=int))
    low_bandwidth = request.args.get("low_data") == "1"

    query = Publication.query.join(User, User.id == Publication.seller_id).filter(
        Publication.status == "active",
        User.status == "active",
    )

    if q:
        like = f"%{q}%"
        query = query.filter(
            (Publication.title.ilike(like))
            | (Publication.description.ilike(like))
            | (Publication.location_municipality.ilike(like))
        )
    if cat_slug != "all":
        query = query.join(Category, Category.id == Publication.category_id).filter(Category.slug == cat_slug)
    if province != "all":
        query = query.filter(Publication.location_province == province)
    if condition in {"new", "used", "service"}:
        query = query.filter(Publication.condition == condition)
    if listing_type in {"product", "service"}:
        query = query.filter(Publication.listing_type == listing_type)
    if min_price is not None and min_price >= 0:
        query = query.filter(Publication.price_kz >= min_price)
    if max_price is not None and max_price > 0:
        query = query.filter(Publication.price_kz <= max_price)

    if sort == "price_asc":
        query = query.order_by(Publication.price_kz.asc())
    elif sort == "price_desc":
        query = query.order_by(Publication.price_kz.desc())
    elif sort == "popular":
        query = query.order_by(Publication.views_count.desc(), Publication.created_at.desc())
    else:
        query = query.order_by(Publication.created_at.desc())

    pagination = query.paginate(page=page, per_page=12, error_out=False)
    featured = (
        Publication.query.join(User)
        .filter(Publication.status == "active", Publication.is_featured.is_(True), User.status == "active")
        .order_by(Publication.created_at.desc())
        .limit(4)
        .all()
    )
    popular_sellers = (
        User.query.filter_by(account_type="seller", is_verified_seller=True, status="active")
        .limit(4)
        .all()
    )

    seller_ids = list({p.seller_id for p in pagination.items + featured} | {s.id for s in popular_sellers})
    ratings = _seller_rating_map(seller_ids)
    fav_ids = (
        {f.publication_id for f in Favorite.query.filter_by(user_id=viewer.id).all()} if viewer else set()
    )
    phone_visibility = {
        p.seller_id: can_view_seller_phone(p.seller, viewer) for p in pagination.items + featured
    }
    following_ids = (
        {f.seller_id for f in SellerFollow.query.filter_by(follower_id=viewer.id).all()} if viewer else set()
    )
    follower_counts = {
        s.id: SellerFollow.query.filter_by(seller_id=s.id).count() for s in popular_sellers
    }

    return render_template(
        "marketplace/home.html",
        categories=categories,
        provinces=ANGOLA_PROVINCES,
        pagination=pagination,
        featured=featured,
        popular_sellers=popular_sellers,
        ratings=ratings,
        fav_ids=fav_ids,
        phone_visibility=phone_visibility,
        following_ids=following_ids,
        follower_counts=follower_counts,
        low_bandwidth=low_bandwidth,
        filters={
            "q": q,
            "category": cat_slug,
            "province": province,
            "condition": condition,
            "listing_type": listing_type,
            "sort": sort,
            "min_price": min_price or "",
            "max_price": max_price or "",
        },
    )


@marketplace_bp.route("/publicacao/<int:pub_id>")
def detail(pub_id: int):
    viewer = get_current_user()
    pub = Publication.query.get_or_404(pub_id)
    if pub.status == "removed":
        abort(404)

    pub.views_count += 1
    db.session.commit()

    similar = (
        Publication.query.filter(
            Publication.category_id == pub.category_id,
            Publication.id != pub.id,
            Publication.status == "active",
        )
        .order_by(Publication.created_at.desc())
        .limit(4)
        .all()
    )
    reviews = (
        Review.query.filter_by(reviewee_id=pub.seller_id, is_moderated=False)
        .order_by(Review.created_at.desc())
        .limit(6)
        .all()
    )
    rating_avg, rating_count = _seller_rating_map([pub.seller_id]).get(pub.seller_id, (0.0, 0))
    is_favorited = bool(viewer and Favorite.query.filter_by(user_id=viewer.id, publication_id=pub.id).first())
    can_see_phone = can_view_seller_phone(pub.seller, viewer)
    is_following_seller = bool(
        viewer and SellerFollow.query.filter_by(follower_id=viewer.id, seller_id=pub.seller_id).first()
    )
    seller_followers_count = SellerFollow.query.filter_by(seller_id=pub.seller_id).count()

    return render_template(
        "marketplace/detail.html",
        pub=pub,
        similar=similar,
        reviews=reviews,
        rating_avg=rating_avg,
        rating_count=rating_count,
        is_favorited=is_favorited,
        can_see_phone=can_see_phone,
        is_following_seller=is_following_seller,
        seller_followers_count=seller_followers_count,
    )


@marketplace_bp.route("/vender", methods=["GET", "POST"])
@verified_seller_required
def manage_publications():
    user = get_current_user()
    categories = Category.query.order_by(Category.sort_order.asc()).all()

    if request.method == "POST":
        title = (request.form.get("title") or "").strip()[:140]
        description = (request.form.get("description") or "").strip()[:2500]
        category_id = request.form.get("category_id", type=int)
        listing_type = "service" if request.form.get("listing_type") == "service" else "product"
        condition = "service" if listing_type == "service" else (
            "new" if request.form.get("condition") == "new" else "used"
        )
        price_kz = request.form.get("price_kz", type=int)
        is_negotiable = request.form.get("is_negotiable") == "on"
        province = (request.form.get("location_province") or user.location_province).strip()
        municipality = (request.form.get("location_municipality") or user.location_municipality).strip()

        if len(title) < 4 or len(description) < 15 or price_kz is None or price_kz < 0:
            flash("Preencha título (mín. 4), descrição (mín. 15) e preço válido em Kz.", "danger")
            return redirect(url_for("marketplace.manage_publications")), 400

        category_obj = Category.query.get(category_id)
        if not category_obj:
            flash("Categoria inválida.", "danger")
            return redirect(url_for("marketplace.manage_publications")), 400

        content_hash = hashlib.sha256(
            f"{user.id}:{title.lower()}:{price_kz}".encode("utf-8")
        ).hexdigest()
        duplicate = Publication.query.filter(
            Publication.seller_id == user.id,
            Publication.content_hash == content_hash,
            Publication.status.in_(["active", "paused"]),
        ).first()
        if duplicate:
            flash("Já possui uma publicação ativa ou pausada idêntica.", "warning")
            return redirect(url_for("marketplace.manage_publications")), 409

        pub = Publication(
            seller_id=user.id,
            category_id=category_id,
            title=title,
            description=description,
            listing_type=listing_type,
            condition=condition,
            price_kz=price_kz,
            is_negotiable=is_negotiable,
            location_province=province,
            location_municipality=municipality,
            status="active",
            content_hash=content_hash,
        )
        db.session.add(pub)
        db.session.flush()

        files = [f for f in request.files.getlist("images") if f and f.filename]
        for idx, f in enumerate(files[:5]):
            try:
                url, width, height = process_and_save_public_image(f, max_width=960, quality=76)
                db.session.add(
                    PublicationImage(publication_id=pub.id, image_url=url, sort_order=idx, width=width, height=height)
                )
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), "danger")
                return redirect(url_for("marketplace.manage_publications")), 400

        # Notify followers of this merchant/business
        detail_url = url_for("marketplace.detail", pub_id=pub.id)
        for follow in SellerFollow.query.filter_by(seller_id=user.id).all():
            if follow.follower_id != user.id:
                create_notification(
                    follow.follower_id,
                    "seller_follow",
                    f"Nova publicação de {user.full_name}",
                    f'"{title}" por {price_kz} Kz em {municipality}, {province}.',
                    detail_url,
                )

        # Notify users subscribed to matching category/price alerts
        haystack = f"{title} {description} {municipality}".lower()
        matching_alerts = PriceAlert.query.filter(
            PriceAlert.is_active.is_(True),
            PriceAlert.user_id != user.id,
            (PriceAlert.category_slug == "all") | (PriceAlert.category_slug == category_obj.slug),
            (PriceAlert.location_province == "all") | (PriceAlert.location_province == province),
        ).all()
        alerted_users = set()
        for al in matching_alerts:
            if al.min_price_kz is not None and price_kz < al.min_price_kz:
                continue
            if al.max_price_kz is not None and price_kz > al.max_price_kz:
                continue
            term = (al.search_query or "").strip().lower()
            if term and term not in haystack:
                continue
            if al.user_id in alerted_users:
                continue
            alerted_users.add(al.user_id)
            create_notification(
                al.user_id,
                "price_alert",
                f"Alerta de preço: {title}",
                f"Novo anúncio por {price_kz} Kz em {municipality}, {province}.",
                detail_url,
            )

        db.session.commit()
        flash("Publicação criada com sucesso!", "success")
        return redirect(url_for("marketplace.manage_publications"))

    my_pubs = (
        Publication.query.filter(Publication.seller_id == user.id, Publication.status != "removed")
        .order_by(Publication.created_at.desc())
        .all()
    )
    return render_template(
        "marketplace/manage.html",
        categories=categories,
        provinces=ANGOLA_PROVINCES,
        my_pubs=my_pubs,
    )


@marketplace_bp.route("/vender/<int:pub_id>/editar", methods=["POST"])
@verified_seller_required
def edit_publication(pub_id: int):
    user = get_current_user()
    pub = Publication.query.get_or_404(pub_id)
    if pub.seller_id != user.id:
        abort(403)
    if pub.status in {"removed", "under_moderation"}:
        flash("Publicação sob moderação não pode ser editada.", "danger")
        return redirect(url_for("marketplace.manage_publications")), 403

    next_status = request.form.get("status")
    if next_status in {"active", "paused", "sold", "unavailable"}:
        pub.status = next_status
    if request.form.get("title"):
        pub.title = request.form["title"].strip()[:140]
    if request.form.get("description"):
        pub.description = request.form["description"].strip()[:2500]
    if request.form.get("price_kz", type=int) is not None and request.form.get("price_kz", type=int) >= 0:
        pub.price_kz = request.form.get("price_kz", type=int)

    db.session.commit()
    flash("Publicação atualizada.", "success")
    return redirect(url_for("marketplace.manage_publications"))


@marketplace_bp.route("/vender/<int:pub_id>/remover", methods=["POST"])
@verified_seller_required
def delete_publication(pub_id: int):
    user = get_current_user()
    pub = Publication.query.get_or_404(pub_id)
    if pub.seller_id != user.id:
        abort(403)
    pub.status = "removed"
    db.session.commit()
    flash("Publicação removida.", "info")
    return redirect(url_for("marketplace.manage_publications"))
