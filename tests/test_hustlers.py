import io
from PIL import Image
import pytest

from app import create_app
from app.extensions import db
from app.models import (
    AdminAction,
    Category,
    Conversation,
    Notification,
    PriceAlert,
    Publication,
    Report,
    Request as MarketRequest,
    Review,
    SellerFollow,
    Transaction,
    User,
    UserVerification,
)


def _make_png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color=(22, 163, 74)).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def app_client(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCUMENT_ENCRYPTION_KEY", "test-encryption-key-angola-hustlers")
    app = create_app("testing")
    app.config["PUBLIC_UPLOAD_FOLDER"] = str(tmp_path / "public_uploads")
    app.config["PRIVATE_KYC_FOLDER"] = str(tmp_path / "private_kyc")
    with app.app_context():
        db.create_all()
        yield app, app.test_client()
        db.session.remove()
        db.drop_all()


def _register_and_login(client, email: str, account_type: str = "buyer", name: str = "Teste Angola"):
    resp = client.post(
        "/auth/register",
        data={
            "full_name": name,
            "email": email,
            "phone": "+244923111222",
            "password": "PasswordForte123",
            "location_province": "Luanda",
            "location_municipality": "Talatona",
            "account_type": account_type,
        },
        follow_redirects=False,
    )
    assert resp.status_code in (302, 200)


def test_registration_login_logout_and_lockout(app_client):
    app, client = app_client
    _register_and_login(client, "comprador@hustlers.ao", "buyer", "João Comprador")

    res_out = client.post("/auth/logout", follow_redirects=False)
    assert res_out.status_code == 302

    for _ in range(5):
        bad = client.post(
            "/auth/login",
            data={"email": "comprador@hustlers.ao", "password": "errada"},
            follow_redirects=False,
        )
        assert bad.status_code == 401

    locked = client.post(
        "/auth/login",
        data={"email": "comprador@hustlers.ao", "password": "PasswordForte123"},
        follow_redirects=False,
    )
    assert locked.status_code == 429


def test_buyer_cannot_publish_or_access_admin(app_client):
    app, client = app_client
    _register_and_login(client, "tipo1@hustlers.ao", "buyer")

    res_sell = client.get("/vender", follow_redirects=False)
    assert res_sell.status_code == 403

    res_admin = client.get("/admin/", follow_redirects=False)
    assert res_admin.status_code == 403


def test_kyc_upload_encryption_admin_approval_and_full_marketplace_flow(app_client):
    app, client = app_client

    # 1. Seller registers (Type 2) and cannot publish until approved
    _register_and_login(client, "vendedor@hustlers.ao", "seller", "Maria Vendedora")
    assert client.get("/vender").status_code == 403

    # 2. Invalid magic bytes rejected
    bad_kyc = client.post(
        "/verificacao/",
        data={
            "legal_name": "Maria dos Santos",
            "nif": "5401234567",
            "bi_number": "004512345LA041",
            "phone": "+244923444555",
            "bi_front": (io.BytesIO(b"not-an-image"), "fake.jpg"),
            "bi_back": (io.BytesIO(b"not-an-image"), "fake2.jpg"),
        },
        content_type="multipart/form-data",
    )
    assert bad_kyc.status_code == 400

    # 3. Valid KYC submission stored encrypted outside public static dir
    png_bytes = _make_png_bytes()
    ok_kyc = client.post(
        "/verificacao/",
        data={
            "legal_name": "Maria dos Santos",
            "nif": "5401234567",
            "bi_number": "004512345LA041",
            "phone": "+244923444555",
            "bi_front": (io.BytesIO(png_bytes), "bi_frente.png"),
            "bi_back": (io.BytesIO(png_bytes), "bi_verso.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    assert ok_kyc.status_code == 302

    with app.app_context():
        verif = UserVerification.query.first()
        assert verif is not None
        assert verif.status == "pending_review"
        assert "5401234567" not in verif.nif_encrypted
        assert verif.bi_front_path.endswith(".enc")

    client.post("/auth/logout")

    # 4. Initial admin claim & audited KYC inspection + approval
    claim = client.post(
        "/admin/claim",
        data={
            "full_name": "Admin Angola",
            "email": "admin@hustlers.ao",
            "password": "AdminPasswordMuitoForte123",
        },
        follow_redirects=False,
    )
    assert claim.status_code == 302

    with app.app_context():
        verif_id = UserVerification.query.first().id

    doc_res = client.get(f"/admin/verificacoes/{verif_id}/documento/front")
    assert doc_res.status_code == 200
    assert doc_res.mimetype == "image/jpeg"

    approve_res = client.post(
        f"/admin/verificacoes/{verif_id}/decisao",
        data={"status": "approved", "reason": "BI e NIF válidos."},
        follow_redirects=False,
    )
    assert approve_res.status_code == 302

    with app.app_context():
        assert AdminAction.query.filter_by(action_type="view_identity_document").count() == 1
        assert AdminAction.query.filter_by(action_type="verification_approved").count() == 1

    client.post("/auth/logout")

    # 5. Approved seller creates publication
    client.post("/auth/login", data={"email": "vendedor@hustlers.ao", "password": "PasswordForte123"})
    with app.app_context():
        cat_id = Category.query.first().id

    pub_res = client.post(
        "/vender",
        data={
            "title": "iPhone 14 Pro 256GB Luanda",
            "description": "Aparelho em ótimo estado com fatura e caixa original.",
            "category_id": str(cat_id),
            "listing_type": "product",
            "condition": "used",
            "price_kz": "650000",
            "location_province": "Luanda",
            "location_municipality": "Maianga",
            "is_negotiable": "on",
            "images": (io.BytesIO(_make_png_bytes()), "iphone.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    assert pub_res.status_code == 302

    with app.app_context():
        pub = Publication.query.first()
        assert pub is not None
        pub_id = pub.id

    client.post("/auth/logout")

    # 6. Buyer attempts request WITHOUT safety gate -> 400; WITH safety gate -> 302
    _register_and_login(client, "carlos@hustlers.ao", "buyer", "Carlos Comprador")
    no_gate = client.post(
        f"/pedidos/criar/{pub_id}",
        data={"safety_confirmed": "false", "offered_price_kz": "620000"},
    )
    assert no_gate.status_code == 400

    with_gate = client.post(
        f"/pedidos/criar/{pub_id}",
        data={"safety_confirmed": "true", "offered_price_kz": "620000", "note": "Podemos fechar hoje?"},
        follow_redirects=False,
    )
    assert with_gate.status_code == 302

    with app.app_context():
        req = MarketRequest.query.first()
        conv = Conversation.query.first()
        tx = Transaction.query.first()
        assert req is not None and conv is not None and tx is not None
        req_id, conv_pid, tx_id = req.id, conv.public_id, tx.id

    # 7. Cannot review before bilateral confirmation
    premature_rev = client.post(
        f"/avaliacoes/criar/{tx_id}",
        data={"rating": "5", "comment": "Excelente vendedor!"},
    )
    assert premature_rev.status_code == 400

    # 8. Buyer confirms first -> still pending
    client.post(f"/pedidos/{req_id}/confirmar", follow_redirects=False)
    with app.app_context():
        assert Transaction.query.get(tx_id).status == "pending"

    # 9. Third-party user cannot access or message inside private conversation
    client.post("/auth/logout")
    _register_and_login(client, "intruso@hustlers.ao", "buyer", "Intruso")
    intruder_chat = client.post(f"/chat/{conv_pid}/enviar", data={"body": "Espionagem"})
    assert intruder_chat.status_code == 403
    client.post("/auth/logout")

    # 10. Seller confirms -> transaction completes bilaterally
    client.post("/auth/login", data={"email": "vendedor@hustlers.ao", "password": "PasswordForte123"})
    client.post(f"/pedidos/{req_id}/confirmar", follow_redirects=False)
    with app.app_context():
        assert Transaction.query.get(tx_id).status == "completed"
    client.post("/auth/logout")

    # 11. Buyer can now submit one review, duplicate blocked
    client.post("/auth/login", data={"email": "carlos@hustlers.ao", "password": "PasswordForte123"})
    rev_ok = client.post(
        f"/avaliacoes/criar/{tx_id}",
        data={"rating": "5", "comment": "Produto impecável, entrega pontual em Talatona."},
        follow_redirects=False,
    )
    assert rev_ok.status_code == 302
    rev_dup = client.post(
        f"/avaliacoes/criar/{tx_id}",
        data={"rating": "4", "comment": "Tentativa duplicada."},
    )
    assert rev_dup.status_code == 409

    # 12. Fraud report submission
    rep_res = client.post(
        "/denuncias/enviar",
        data={
            "target_type": "publication",
            "target_id": str(pub_id),
            "reason_category": "misleading_price",
            "details": "Preço anunciado diverge da descrição apresentada.",
        },
        follow_redirects=False,
    )
    assert rep_res.status_code == 302
    with app.app_context():
        assert Review.query.count() == 1
        assert Report.query.count() == 1


def test_price_alerts_and_seller_follows_notifications(app_client):
    app, client = app_client

    _register_and_login(client, "comerciante@hustlers.ao", "seller", "Loja Angola")
    with app.app_context():
        seller = User.query.filter_by(email="comerciante@hustlers.ao").first()
        seller.is_verified_seller = True
        db.session.commit()
        seller_id = seller.id
        cat = Category.query.first()
        cat_id = cat.id
        cat_slug = cat.slug
    client.post("/auth/logout")

    # Buyer creates alert and follows seller
    _register_and_login(client, "cliente@hustlers.ao", "buyer", "Ana Cliente")
    al_res = client.post(
        "/conta/alertas/criar",
        data={
            "category_slug": cat_slug,
            "search_query": "Tablet",
            "location_province": "Luanda",
            "min_price_kz": "100000",
            "max_price_kz": "300000",
        },
        follow_redirects=False,
    )
    assert al_res.status_code == 302

    fol_res = client.post(f"/conta/seguir/{seller_id}/alternar", follow_redirects=False)
    assert fol_res.status_code == 302
    client.post("/auth/logout")

    # Seller publishes matching product
    client.post("/auth/login", data={"email": "comerciante@hustlers.ao", "password": "PasswordForte123"})
    pub_res = client.post(
        "/vender",
        data={
            "title": "Tablet Pro Angola",
            "description": "Tablet novo com caixa e carregador original.",
            "category_id": str(cat_id),
            "listing_type": "product",
            "condition": "new",
            "price_kz": "240000",
            "location_province": "Luanda",
            "location_municipality": "Talatona",
        },
        follow_redirects=False,
    )
    assert pub_res.status_code == 302

    with app.app_context():
        buyer = User.query.filter_by(email="cliente@hustlers.ao").first()
        assert PriceAlert.query.filter_by(user_id=buyer.id).count() == 1
        assert SellerFollow.query.filter_by(follower_id=buyer.id, seller_id=seller_id).count() == 1
        notifs = Notification.query.filter_by(user_id=buyer.id).all()
        types = {n.type for n in notifs}
        assert "price_alert" in types
        assert "seller_follow" in types

