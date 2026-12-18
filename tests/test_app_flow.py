import json
from app.database import SessionLocal
from app.models import LicenseKey, Order, Product, SmsLog


def _get_csrf(client, path="/"):
    resp = client.get(path)
    assert resp.status_code == 200
    token = client.cookies.get("sb_csrf")
    assert token
    return token


def test_public_pages_render(client):
    for path in ("/", "/shop", "/shop?sale=1", "/shop?q=پایتون", "/contact", "/auth", "/checkout", "/health"):
        r = client.get(path)
        assert r.status_code == 200, f"Failed {path}: {r.status_code}"

    # Demo product page
    r = client.get("/product/pro-software-license")
    assert r.status_code == 200
    assert "لایسنس اورجینال" in r.text

    # Live search API
    sr = client.get("/api/search?q=پایتون")
    assert sr.status_code == 200
    assert len(sr.json()["results"]) >= 1


def test_full_purchase_and_sms_auto_verification(client):
    csrf = _get_csrf(client, "/auth")

    # 1. Check identifier (does not exist yet)
    chk = client.post("/api/auth/check", json={"identifier": "09123456789"})
    assert chk.status_code == 200
    assert chk.json()["exists"] is False

    # 2. Register first user -> becomes admin
    r = client.post(
        "/auth/register",
        data={"identifier": "09123456789", "name": "مدیر تست", "password": "password123", "csrf_token": csrf},
    )
    assert r.status_code == 303
    assert r.headers["location"].startswith("/admin")

    # Admin dashboard accessible
    assert client.get("/admin").status_code == 200
    assert client.get("/admin/payments").status_code == 200
    assert client.get("/admin/products").status_code == 200
    assert client.get("/admin/users").status_code == 200

    # Logout and register a regular buyer
    client.get("/auth/logout")
    csrf = _get_csrf(client, "/auth")
    r = client.post(
        "/auth/register",
        data={"identifier": "buyer@example.com", "name": "خریدار نمونه", "password": "buyerpass", "csrf_token": csrf},
    )
    assert r.status_code == 303

    # Buyer cannot access admin
    assert client.get("/admin").status_code == 403

    # Pick the 1,000 Toman test license product
    db = SessionLocal()
    prod = db.query(Product).filter(Product.slug == "test-digital-item").first()
    assert prod is not None
    initial_avail = db.query(LicenseKey).filter(LicenseKey.product_id == prod.id, LicenseKey.status == "available").count()
    db.close()

    # Cart preview API
    cart_items = [{"product_id": prod.id, "variant_id": None, "quantity": 1}]
    prev = client.post("/api/cart/preview", json={"items": cart_items})
    assert prev.status_code == 200
    assert prev.json()["subtotal"] == 1000

    # Create checkout order
    r = client.post(
        "/checkout/create",
        data={"cart_json": json.dumps(cart_items), "coupon_code": "", "csrf_token": csrf},
    )
    assert r.status_code == 303
    loc = r.headers["location"]
    assert loc.startswith("/orders/SB-")
    order_code = loc.split("/orders/")[1].split("?")[0]

    # Verify order detail & unique offset
    db = SessionLocal()
    order = db.query(Order).filter(Order.code == order_code).first()
    assert order is not None
    assert order.status == "pending_payment"
    assert order.total_amount == 1000
    assert order.unique_offset >= 1
    assert order.payable_amount == 1000 + order.unique_offset
    payable = order.payable_amount
    # License should be reserved
    reserved_cnt = db.query(LicenseKey).filter(LicenseKey.product_id == prod.id, LicenseKey.status == "reserved").count()
    assert reserved_cnt == 1
    db.close()

    # Customer clicks "I paid"
    r = client.post(f"/orders/{order_code}/mark-paid", data={"csrf_token": csrf})
    assert r.status_code == 303
    st = client.get(f"/api/orders/{order_code}/status").json()
    assert st["status"] == "awaiting_verification"

    # Upload a valid minimal PNG receipt
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    r = client.post(
        f"/orders/{order_code}/receipt",
        data={"payer_card_last4": "4321", "tracking_code": "998877", "csrf_token": csrf},
        files={"receipt": ("receipt.png", png_bytes, "image/png")},
    )
    assert r.status_code == 303

    # Webhook with wrong secret -> 401
    bad = client.post(
        "/api/webhooks/sms",
        headers={"X-Webhook-Secret": "wrong"},
        json={"sender": "BankMellat", "message": f"واریز: {payable * 10:,} ریال"},
    )
    assert bad.status_code == 401

    # Webhook with valid secret & matching Rial amount -> auto-approved!
    sms_text = f"بانک ملت\nحساب 123\nواریز: {payable * 10:,} ریال\nمانده: 90,000,000 ریال"
    ok = client.post(
        "/api/webhooks/sms",
        headers={"X-Webhook-Secret": "test-webhook-secret-xyz"},
        json={"sender": "BankMellat", "message": sms_text},
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["status"] == "matched"
    assert body["matched_order"] == order_code

    # Duplicate SMS should be ignored
    dup = client.post(
        "/api/webhooks/sms?secret=test-webhook-secret-xyz",
        json={"sender": "BankMellat", "message": sms_text},
    )
    assert dup.status_code == 200
    assert dup.json()["status"] == "duplicate"

    # Order status is now completed & license is revealed on page!
    st2 = client.get(f"/api/orders/{order_code}/status").json()
    assert st2["status"] == "completed"
    assert st2["verified_by"] == "sms"

    page = client.get(f"/orders/{order_code}")
    assert page.status_code == 200
    assert "TEST-OK-" in page.text

    # Stock decreased by 1
    db = SessionLocal()
    sold_cnt = db.query(LicenseKey).filter(LicenseKey.product_id == prod.id, LicenseKey.status == "sold").count()
    avail_cnt = db.query(LicenseKey).filter(LicenseKey.product_id == prod.id, LicenseKey.status == "available").count()
    assert sold_cnt == 1
    assert avail_cnt == initial_avail - 1
    db.close()


def test_unique_amounts_do_not_collide(client):
    csrf = _get_csrf(client, "/auth")
    client.post("/auth/register", data={"identifier": "u1@example.com", "name": "کاربر ۱", "password": "password1", "csrf_token": csrf})
    db = SessionLocal()
    prod = db.query(Product).filter(Product.slug == "test-digital-item").first()
    db.close()

    payables = set()
    for _ in range(5):
        r = client.post(
            "/checkout/create",
            data={"cart_json": json.dumps([{"product_id": prod.id, "quantity": 1}]), "csrf_token": csrf},
        )
        assert r.status_code == 303
        code = r.headers["location"].split("/orders/")[1].split("?")[0]
        db = SessionLocal()
        o = db.query(Order).filter(Order.code == code).first()
        payables.add(o.payable_amount)
        db.close()
    assert len(payables) == 5


def test_coupon_and_protected_file_download(client):
    csrf = _get_csrf(client, "/auth")
    client.post("/auth/register", data={"identifier": "admin@example.com", "name": "ادمین", "password": "password1", "csrf_token": csrf})
    client.get("/auth/logout")
    csrf = _get_csrf(client, "/auth")
    client.post("/auth/register", data={"identifier": "c1@example.com", "name": "خریدار", "password": "password1", "csrf_token": csrf})

    db = SessionLocal()
    ebook = db.query(Product).filter(Product.slug == "python-web-ebook").first()
    assert ebook is not None and ebook.price == 280000
    file_id = ebook.files[0].id
    db.close()

    # Apply WELCOME10 (10% off -> 28,000 off -> 252,000)
    prev = client.post("/api/cart/preview", json={"items": [{"product_id": ebook.id, "quantity": 1}], "coupon_code": "welcome10"}).json()
    assert prev["discount"] == 28000
    assert prev["total"] == 252000

    # Create order
    r = client.post(
        "/checkout/create",
        data={"cart_json": json.dumps([{"product_id": ebook.id, "quantity": 1}]), "coupon_code": "WELCOME10", "csrf_token": csrf},
    )
    code = r.headers["location"].split("/orders/")[1].split("?")[0]
    db = SessionLocal()
    order = db.query(Order).filter(Order.code == code).first()
    item_id = order.items[0].id
    payable = order.payable_amount
    db.close()

    # Cannot download before payment is approved!
    assert client.get(f"/downloads/{item_id}/{file_id}").status_code == 403

    # Approve via SMS webhook
    client.post(
        "/api/webhooks/sms",
        headers={"X-Webhook-Secret": "test-webhook-secret-xyz"},
        json={"sender": "blu", "message": f"{payable:,} تومان به حسابتان واریز شد."},
    )

    # Now download succeeds!
    dl = client.get(f"/downloads/{item_id}/{file_id}")
    assert dl.status_code == 200
    assert b"FastAPI" in dl.content

    # Another user cannot download this order's file
    client.get("/auth/logout")
    csrf = _get_csrf(client, "/auth")
    client.post("/auth/register", data={"identifier": "c2@example.com", "name": "دیگری", "password": "password1", "csrf_token": csrf})
    assert client.get(f"/downloads/{item_id}/{file_id}").status_code == 403


def test_admin_pages_and_crud(client):
    csrf = _get_csrf(client, "/auth")
    client.post("/auth/register", data={"identifier": "adm@example.com", "name": "مدیر", "password": "password123", "csrf_token": csrf})

    for path in (
        "/admin",
        "/admin/products",
        "/admin/products/new",
        "/admin/categories",
        "/admin/orders",
        "/admin/coupons",
        "/admin/users",
        "/admin/payments",
        "/admin/reviews",
        "/admin/settings",
    ):
        r = client.get(path)
        assert r.status_code == 200, f"Admin page failed: {path} -> {r.status_code}"

    # Create a product
    r = client.post(
        "/admin/products/save",
        data={
            "csrf_token": csrf,
            "title": "قالب تست جدید",
            "product_type": "file",
            "price": "150000",
            "sale_price": "99000",
            "is_active": "1",
        },
    )
    assert r.status_code == 303
    assert "/edit" in r.headers["location"]

    # Edit page renders
    edit_url = r.headers["location"].split("?")[0]
    assert client.get(edit_url).status_code == 200

    # SMS parser tester endpoint
    tr = client.post(
        "/admin/payments/test-sms",
        json={"sender": "BankMellat", "body": "بانک ملت\nواریز: 50,020 ریال\nمانده: 1,000,000 ریال"},
    )
    assert tr.status_code == 200
    assert tr.json()["amount_toman"] == 5002

    # CSV exports
    for kind in ("users", "orders", "products"):
        er = client.get(f"/admin/export/{kind}.csv")
        assert er.status_code == 200
        assert er.content.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM for Excel Persian
