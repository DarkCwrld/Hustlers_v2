from datetime import datetime, timezone
import uuid
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship
from app.extensions import db


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def gen_public_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:14]}"


class User(db.Model):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    public_id = Column(String(32), unique=True, nullable=False, default=lambda: gen_public_id("usr"))
    full_name = Column(String(120), nullable=False)
    email = Column(String(150), unique=True, nullable=False, index=True)
    phone = Column(String(32), nullable=False)
    password_hash = Column(String(255), nullable=False)
    location_province = Column(String(64), nullable=False, default="Luanda")
    location_municipality = Column(String(64), nullable=False, default="Luanda")
    avatar_url = Column(String(255), nullable=True)
    bio = Column(Text, default="")
    account_type = Column(String(16), nullable=False, default="buyer")  # buyer | seller
    role = Column(String(16), nullable=False, default="user")  # user | admin
    is_verified_seller = Column(Boolean, nullable=False, default=False)
    show_phone_to = Column(String(20), nullable=False, default="requesters")  # public | requesters | hidden
    status = Column(String(20), nullable=False, default="active")  # active | suspended | blocked | deactivated
    suspension_reason = Column(Text, nullable=True)
    totp_secret = Column(String(64), nullable=True)
    totp_enabled = Column(Boolean, nullable=False, default=False)
    recovery_token_hash = Column(String(128), nullable=True)
    recovery_expires_at = Column(DateTime, nullable=True)
    failed_login_attempts = Column(Integer, nullable=False, default=0)
    locked_until = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    verification = relationship(
        "UserVerification",
        foreign_keys="UserVerification.user_id",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )
    publications = relationship("Publication", back_populates="seller", cascade="all, delete-orphan")
    favorites = relationship("Favorite", back_populates="user", cascade="all, delete-orphan")
    notifications = relationship("Notification", back_populates="user", cascade="all, delete-orphan")
    sessions = relationship("UserSession", back_populates="user", cascade="all, delete-orphan")

    __table_args__ = (
        CheckConstraint("account_type IN ('buyer', 'seller')", name="ck_user_account_type"),
        CheckConstraint("role IN ('user', 'admin')", name="ck_user_role"),
        CheckConstraint("show_phone_to IN ('public', 'requesters', 'hidden')", name="ck_user_phone_priv"),
        CheckConstraint("status IN ('active', 'suspended', 'blocked', 'deactivated')", name="ck_user_status"),
        Index("ix_users_role_status", "role", "status"),
    )


class UserSession(db.Model):
    __tablename__ = "user_sessions"

    id = Column(Integer, primary_key=True)
    session_token_hash = Column(String(128), unique=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    ip_address = Column(String(64), nullable=True)
    user_agent = Column(String(255), nullable=True)
    expires_at = Column(DateTime, nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)

    user = relationship("User", back_populates="sessions")


class UserVerification(db.Model):
    __tablename__ = "user_verifications"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    legal_name = Column(String(140), nullable=False)
    nif_encrypted = Column(Text, nullable=False)
    nif_masked = Column(String(32), nullable=False)
    bi_number_encrypted = Column(Text, nullable=False)
    bi_masked = Column(String(32), nullable=False)
    bi_front_path = Column(String(255), nullable=False)
    bi_back_path = Column(String(255), nullable=False)
    phone = Column(String(32), nullable=False)
    status = Column(String(30), nullable=False, default="not_submitted", index=True)
    reviewer_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decision_reason = Column(Text, nullable=True)
    retention_delete_after = Column(DateTime, nullable=True)
    submitted_at = Column(DateTime, nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    user = relationship("User", foreign_keys=[user_id], back_populates="verification")

    __table_args__ = (
        CheckConstraint(
            "status IN ('not_submitted', 'pending_review', 'approved', 'rejected', 'requires_more_info')",
            name="ck_verification_status",
        ),
    )


class Category(db.Model):
    __tablename__ = "categories"

    id = Column(Integer, primary_key=True)
    slug = Column(String(64), unique=True, nullable=False)
    name_pt = Column(String(80), nullable=False)
    icon_name = Column(String(40), nullable=False, default="tag")
    sort_order = Column(Integer, nullable=False, default=0)

    publications = relationship("Publication", back_populates="category")


class Publication(db.Model):
    __tablename__ = "publications"

    id = Column(Integer, primary_key=True)
    public_id = Column(String(32), unique=True, nullable=False, default=lambda: gen_public_id("pub"))
    seller_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    category_id = Column(Integer, ForeignKey("categories.id"), nullable=False, index=True)
    title = Column(String(140), nullable=False)
    description = Column(Text, nullable=False)
    listing_type = Column(String(16), nullable=False, default="product")  # product | service
    condition = Column(String(16), nullable=False, default="used")  # new | used | service
    price_kz = Column(Integer, nullable=False)
    is_negotiable = Column(Boolean, nullable=False, default=True)
    location_province = Column(String(64), nullable=False, index=True)
    location_municipality = Column(String(64), nullable=False)
    status = Column(String(24), nullable=False, default="active")
    moderation_reason = Column(Text, nullable=True)
    is_featured = Column(Boolean, nullable=False, default=False)
    views_count = Column(Integer, nullable=False, default=0)
    content_hash = Column(String(128), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    seller = relationship("User", back_populates="publications")
    category = relationship("Category", back_populates="publications")
    images = relationship(
        "PublicationImage",
        back_populates="publication",
        order_by="PublicationImage.sort_order",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        CheckConstraint("listing_type IN ('product', 'service')", name="ck_pub_listing_type"),
        CheckConstraint("condition IN ('new', 'used', 'service')", name="ck_pub_condition"),
        CheckConstraint("price_kz >= 0", name="ck_pub_price"),
        CheckConstraint(
            "status IN ('active', 'paused', 'sold', 'unavailable', 'under_moderation', 'removed')",
            name="ck_pub_status",
        ),
        Index("ix_pub_status_created", "status", "created_at"),
    )


class PublicationImage(db.Model):
    __tablename__ = "publication_images"

    id = Column(Integer, primary_key=True)
    publication_id = Column(Integer, ForeignKey("publications.id", ondelete="CASCADE"), nullable=False, index=True)
    image_url = Column(String(255), nullable=False)
    sort_order = Column(Integer, nullable=False, default=0)
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)

    publication = relationship("Publication", back_populates="images")


class Favorite(db.Model):
    __tablename__ = "favorites"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    publication_id = Column(Integer, ForeignKey("publications.id", ondelete="CASCADE"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)

    user = relationship("User", back_populates="favorites")
    publication = relationship("Publication")

    __table_args__ = (UniqueConstraint("user_id", "publication_id", name="uq_fav_user_pub"),)


class Request(db.Model):
    __tablename__ = "requests"

    id = Column(Integer, primary_key=True)
    public_id = Column(String(32), unique=True, nullable=False, default=lambda: gen_public_id("req"))
    publication_id = Column(Integer, ForeignKey("publications.id", ondelete="CASCADE"), nullable=False, index=True)
    buyer_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    seller_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    agreed_price_kz = Column(Integer, nullable=False)
    initial_note = Column(Text, default="")
    safety_confirmed_at = Column(DateTime, nullable=False)
    status = Column(String(36), nullable=False, default="pending_seller_response")
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    publication = relationship("Publication")
    buyer = relationship("User", foreign_keys=[buyer_id])
    seller = relationship("User", foreign_keys=[seller_id])
    conversation = relationship("Conversation", back_populates="request", uselist=False, cascade="all, delete-orphan")
    transaction = relationship("Transaction", back_populates="request", uselist=False, cascade="all, delete-orphan")

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending_seller_response', 'accepted', 'negotiation', 'awaiting_delivery', "
            "'awaiting_buyer_confirmation', 'awaiting_seller_confirmation', 'completed', 'cancelled', 'disputed', 'rejected')",
            name="ck_request_status",
        ),
    )


class Conversation(db.Model):
    __tablename__ = "conversations"

    id = Column(Integer, primary_key=True)
    public_id = Column(String(48), unique=True, nullable=False, index=True, default=lambda: gen_public_id("conv"))
    request_id = Column(Integer, ForeignKey("requests.id", ondelete="CASCADE"), unique=True, nullable=False)
    publication_id = Column(Integer, ForeignKey("publications.id", ondelete="CASCADE"), nullable=False)
    buyer_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    seller_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    status = Column(String(20), nullable=False, default="active")
    blocked_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    request = relationship("Request", back_populates="conversation")
    publication = relationship("Publication")
    messages = relationship("Message", back_populates="conversation", order_by="Message.created_at", cascade="all, delete-orphan")

    __table_args__ = (
        CheckConstraint("status IN ('active', 'blocked', 'under_review', 'closed')", name="ck_conv_status"),
    )


class Message(db.Model):
    __tablename__ = "messages"

    id = Column(Integer, primary_key=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True)
    sender_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    body = Column(Text, nullable=False)
    is_read = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)

    conversation = relationship("Conversation", back_populates="messages")
    sender = relationship("User")


class Transaction(db.Model):
    __tablename__ = "transactions"

    id = Column(Integer, primary_key=True)
    public_id = Column(String(32), unique=True, nullable=False, default=lambda: gen_public_id("tx"))
    request_id = Column(Integer, ForeignKey("requests.id", ondelete="CASCADE"), unique=True, nullable=False)
    publication_id = Column(Integer, ForeignKey("publications.id", ondelete="CASCADE"), nullable=False)
    buyer_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    seller_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    agreed_price_kz = Column(Integer, nullable=False)
    status = Column(String(20), nullable=False, default="pending")
    dispute_reason = Column(Text, nullable=True)
    dispute_opened_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    resolution_notes = Column(Text, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    request = relationship("Request", back_populates="transaction")
    publication = relationship("Publication")
    buyer = relationship("User", foreign_keys=[buyer_id])
    seller = relationship("User", foreign_keys=[seller_id])
    confirmations = relationship("TransactionConfirmation", back_populates="transaction", cascade="all, delete-orphan")
    reviews = relationship("Review", back_populates="transaction", cascade="all, delete-orphan")

    __table_args__ = (
        CheckConstraint("status IN ('pending', 'completed', 'disputed', 'suspended', 'cancelled')", name="ck_tx_status"),
    )


class TransactionConfirmation(db.Model):
    __tablename__ = "transaction_confirmations"

    id = Column(Integer, primary_key=True)
    transaction_id = Column(Integer, ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    role = Column(String(10), nullable=False)  # buyer | seller
    confirmed = Column(Boolean, nullable=False, default=False)
    confirmed_at = Column(DateTime, nullable=True)

    transaction = relationship("Transaction", back_populates="confirmations")

    __table_args__ = (
        CheckConstraint("role IN ('buyer', 'seller')", name="ck_tx_conf_role"),
        UniqueConstraint("transaction_id", "user_id", name="uq_tx_conf_user"),
    )


class Review(db.Model):
    __tablename__ = "reviews"

    id = Column(Integer, primary_key=True)
    transaction_id = Column(Integer, ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False)
    reviewer_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    reviewee_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    review_type = Column(String(16), nullable=False)  # seller | buyer | service | product
    rating = Column(Integer, nullable=False)
    comment = Column(Text, nullable=False)
    is_moderated = Column(Boolean, nullable=False, default=False)
    moderation_reason = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)

    transaction = relationship("Transaction", back_populates="reviews")
    reviewer = relationship("User", foreign_keys=[reviewer_id])
    reviewee = relationship("User", foreign_keys=[reviewee_id])

    __table_args__ = (
        CheckConstraint("rating BETWEEN 1 AND 5", name="ck_review_rating"),
        CheckConstraint("review_type IN ('seller', 'buyer', 'service', 'product')", name="ck_review_type"),
        UniqueConstraint("transaction_id", "reviewer_id", name="uq_review_tx_reviewer"),
    )


class Report(db.Model):
    __tablename__ = "reports"

    id = Column(Integer, primary_key=True)
    public_id = Column(String(32), unique=True, nullable=False, default=lambda: gen_public_id("rep"))
    reporter_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    target_type = Column(String(20), nullable=False)
    target_id = Column(String(64), nullable=False)
    reason_category = Column(String(36), nullable=False)
    details = Column(Text, nullable=False)
    status = Column(String(20), nullable=False, default="open", index=True)
    assigned_admin_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    resolution_notes = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    reporter = relationship("User", foreign_keys=[reporter_id])

    __table_args__ = (
        CheckConstraint("target_type IN ('seller', 'buyer', 'publication', 'conversation', 'review')", name="ck_rep_target"),
        CheckConstraint(
            "reason_category IN ('suspicious_seller', 'suspicious_buyer', 'fraudulent_publication', "
            "'fake_product', 'suspicious_conversation', 'harassment', 'spam', 'misleading_price', 'other')",
            name="ck_rep_reason",
        ),
        CheckConstraint("status IN ('open', 'reviewing', 'resolved', 'dismissed')", name="ck_rep_status"),
    )


class AdminAction(db.Model):
    __tablename__ = "admin_actions"

    id = Column(Integer, primary_key=True)
    admin_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    action_type = Column(String(64), nullable=False)
    target_type = Column(String(40), nullable=False)
    target_id = Column(String(64), nullable=False)
    reason = Column(Text, nullable=False)
    metadata_json = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow, index=True)

    admin = relationship("User", foreign_keys=[admin_id])


class Notification(db.Model):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(40), nullable=False)
    title = Column(String(160), nullable=False)
    body = Column(Text, nullable=False)
    link_url = Column(String(255), nullable=True)
    is_read = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)

    user = relationship("User", back_populates="notifications")


class PriceAlert(db.Model):
    __tablename__ = "price_alerts"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    category_slug = Column(String(64), nullable=False, default="all")
    search_query = Column(String(100), nullable=False, default="")
    location_province = Column(String(64), nullable=False, default="all")
    min_price_kz = Column(Integer, nullable=True)
    max_price_kz = Column(Integer, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)

    user = relationship("User", foreign_keys=[user_id])


class SellerFollow(db.Model):
    __tablename__ = "seller_follows"

    id = Column(Integer, primary_key=True)
    follower_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    seller_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)

    follower = relationship("User", foreign_keys=[follower_id])
    seller = relationship("User", foreign_keys=[seller_id])

    __table_args__ = (UniqueConstraint("follower_id", "seller_id", name="uq_follow_pair"),)

