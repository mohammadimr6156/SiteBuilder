import json
import re
import secrets
import sqlite3
from datetime import datetime, timedelta
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.config import BACKUPS_DIR, DATA_DIR, DIGITAL_FILES_DIR, IMAGES_DIR
from app.database import get_db
from app.models import (
    BankCard,
    Category,
    Coupon,
    LicenseKey,
    Order,
    Product,
    ProductFile,
    ProductVariant,
    Review,
    SmsLog,
    SupportMessage,
    User,
    utcnow,
)
from app.security import hash_password, slugify, to_english_digits, verify_csrf
from app.services.exporter import export_orders_csv, export_products_csv, export_users_csv
from app.services.payment import approve_order, available_license_count, cancel_order, reject_order
from app.services.settings_svc import get_setting, set_setting
from app.services.sms_parser import parse_bank_sms
from app.services.storage import remove_file_safe, save_digital_file, save_image
from app.services.telegram import send_telegram_test
from app.web import base_context, format_jalali, get_current_user, render

router = APIRouter(prefix="/admin")


def _guard(request: Request, user: Optional[User]):
    if not user:
        return RedirectResponse(f"/auth?next={quote(request.url.path)}", status_code=303)
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="دسترسی به پنل مدیریت فقط برای مدیران مجاز است.")
    return None


def _parse_int(val: str, default: int = 0) -> int:
    cleaned = re.sub(r"[^\d\-]", "", to_english_digits(str(val or "")))
    try:
        return int(cleaned)
    except ValueError:
        return default


def _parse_opt_int(val: str) -> Optional[int]:
    cleaned = re.sub(r"[^\d]", "", to_english_digits(str(val or "")))
    if not cleaned:
        return None
    try:
        return int(cleaned)
    except ValueError:
        return None


def _parse_opt_dt(val: str) -> Optional[datetime]:
    s = (val or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def _unique_slug(db: Session, model, base: str, exclude_id: Optional[int] = None) -> str:
    candidate = slugify(base, "item")
    idx = 2
    while True:
        q = db.query(model.id).filter(model.slug == candidate)
        if exclude_id is not None:
            q = q.filter(model.id != exclude_id)
        if q.first() is None:
            return candidate
        candidate = f"{slugify(base, 'item')}-{idx}"
        idx += 1


# ---------- Dashboard ----------
@router.get("")
@router.get("/")
def dashboard(request: Request, db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir

    now = utcnow()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = now - timedelta(days=30)

    total_rev = (
        db.query(func.coalesce(func.sum(Order.total_amount), 0)).filter(Order.status == "completed").scalar() or 0
    )
    today_rev = (
        db.query(func.coalesce(func.sum(Order.total_amount), 0))
        .filter(Order.status == "completed", Order.paid_at >= today_start)
        .scalar()
        or 0
    )
    month_rev = (
        db.query(func.coalesce(func.sum(Order.total_amount), 0))
        .filter(Order.status == "completed", Order.paid_at >= month_start)
        .scalar()
        or 0
    )
    completed_orders = db.query(func.count(Order.id)).filter(Order.status == "completed").scalar() or 0
    awaiting_orders = (
        db.query(Order)
        .filter(Order.status == "awaiting_verification")
        .order_by(Order.submitted_at.desc(), Order.created_at.desc())
        .limit(10)
        .all()
    )
    recent_orders = db.query(Order).order_by(Order.created_at.desc()).limit(10).all()
    users_count = db.query(func.count(User.id)).scalar() or 0
    products_count = db.query(func.count(Product.id)).filter(Product.is_active.is_(True)).scalar() or 0
    unread_msgs = db.query(func.count(SupportMessage.id)).filter(SupportMessage.is_read.is_(False)).scalar() or 0
    pending_reviews = db.query(func.count(Review.id)).filter(Review.is_approved.is_(False)).scalar() or 0
    recent_sms = db.query(SmsLog).order_by(SmsLog.received_at.desc()).limit(6).all()

    # 14-day revenue chart
    chart = []
    for i in range(13, -1, -1):
        day = (now - timedelta(days=i)).replace(hour=0, minute=0, second=0, microsecond=0)
        nxt = day + timedelta(days=1)
        rev = (
            db.query(func.coalesce(func.sum(Order.total_amount), 0))
            .filter(Order.status == "completed", Order.paid_at >= day, Order.paid_at < nxt)
            .scalar()
            or 0
        )
        chart.append({
            "label": format_jalali(day, with_time=False)[5:],
            "revenue": int(rev),
        })
    max_chart = max([c["revenue"] for c in chart] + [1])

    ctx = base_context(
        request,
        db,
        user,
        admin_tab="dashboard",
        kpi={
            "total_rev": total_rev,
            "today_rev": today_rev,
            "month_rev": month_rev,
            "completed_orders": completed_orders,
            "awaiting_count": len(awaiting_orders),
            "users_count": users_count,
            "products_count": products_count,
            "unread_msgs": unread_msgs,
            "pending_reviews": pending_reviews,
        },
        chart=chart,
        max_chart=max_chart,
        awaiting_orders=awaiting_orders,
        recent_orders=recent_orders,
        recent_sms=recent_sms,
    )
    return render(request, "admin/dashboard.html", ctx)


# ---------- Products ----------
@router.get("/products")
def products_list(request: Request, q: str = "", db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir

    query = db.query(Product)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(Product.title.ilike(like), Product.slug.ilike(like), Product.tags.ilike(like)))
    products = query.order_by(Product.id.desc()).all()
    stock_info = {}
    for p in products:
        if p.product_type in ("license", "hybrid"):
            if p.variants:
                avail = sum(available_license_count(db, p.id, v.id) for v in p.variants)
            else:
                avail = available_license_count(db, p.id, None)
            stock_info[p.id] = avail
        else:
            stock_info[p.id] = None

    return render(
        request,
        "admin/products.html",
        base_context(request, db, user, admin_tab="products", products=products, stock_info=stock_info, q=q),
    )


@router.get("/products/new")
def product_new(request: Request, db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    all_cats = db.query(Category).order_by(Category.sort_order.asc(), Category.id.asc()).all()
    return render(
        request,
        "admin/product_form.html",
        base_context(request, db, user, admin_tab="products", product=None, all_categories=all_cats, licenses=[]),
    )


@router.get("/products/{product_id}/edit")
def product_edit(product_id: int, request: Request, db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    product = db.get(Product, product_id)
    if not product:
        raise HTTPException(status_code=404, detail="محصول یافت نشد.")
    all_cats = db.query(Category).order_by(Category.sort_order.asc(), Category.id.asc()).all()
    licenses = (
        db.query(LicenseKey)
        .filter(LicenseKey.product_id == product.id)
        .order_by((LicenseKey.status == "available").desc(), LicenseKey.id.desc())
        .limit(200)
        .all()
    )
    return render(
        request,
        "admin/product_form.html",
        base_context(request, db, user, admin_tab="products", product=product, all_categories=all_cats, licenses=licenses),
    )


@router.post("/products/save")
async def product_save(
    request: Request,
    product_id: str = Form(""),
    title: str = Form(""),
    slug: str = Form(""),
    category_id: str = Form(""),
    product_type: str = Form("file"),
    price: str = Form("0"),
    sale_price: str = Form(""),
    short_description: str = Form(""),
    description: str = Form(""),
    features_text: str = Form(""),
    tags: str = Form(""),
    delivery_link: str = Form(""),
    delivery_note: str = Form(""),
    download_limit: str = Form("0"),
    meta_title: str = Form(""),
    meta_description: str = Form(""),
    cover_url: str = Form(""),
    is_featured: str = Form(""),
    is_active: str = Form(""),
    cover_file: Optional[UploadFile] = File(None),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)

    if len(title.strip()) < 2:
        return RedirectResponse("/admin/products?err=" + quote("عنوان محصول الزامی است."), status_code=303)

    pid = _parse_opt_int(product_id)
    product = db.get(Product, pid) if pid else Product()
    if pid and not product:
        raise HTTPException(status_code=404, detail="محصول یافت نشد.")

    product.title = title.strip()[:200]
    product.slug = _unique_slug(db, Product, slug.strip() or title.strip(), exclude_id=product.id)
    cid = _parse_opt_int(category_id)
    product.category_id = cid if cid and db.get(Category, cid) else None
    product.product_type = product_type if product_type in ("file", "license", "hybrid", "link") else "file"
    product.price = max(0, _parse_int(price, 0))
    sp = _parse_opt_int(sale_price)
    product.sale_price = sp if (sp is not None and 0 <= sp < product.price) else None
    product.short_description = short_description.strip()[:400]
    product.description = description.strip()
    feats = [line.strip() for line in (features_text or "").splitlines() if line.strip()]
    product.features_json = json.dumps(feats[:20], ensure_ascii=False)
    product.tags = tags.strip()[:300]
    product.delivery_link = delivery_link.strip()[:500] or None
    product.delivery_note = delivery_note.strip() or None
    product.download_limit = max(0, _parse_int(download_limit, 0))
    product.meta_title = meta_title.strip()[:200]
    product.meta_description = meta_description.strip()[:320]
    product.is_featured = (is_featured == "1")
    product.is_active = (is_active == "1")

    if cover_file and cover_file.filename:
        try:
            saved = await save_image(cover_file, IMAGES_DIR)
            product.cover_image = f"/uploads/images/{saved}"
        except HTTPException as exc:
            return RedirectResponse("/admin/products?err=" + quote(str(exc.detail)), status_code=303)
    elif cover_url.strip():
        product.cover_image = cover_url.strip()[:300]
    elif not product.cover_image:
        product.cover_image = "/static/img/cover-default.svg"

    if not pid:
        db.add(product)
    db.commit()
    db.refresh(product)
    return RedirectResponse(f"/admin/products/{product.id}/edit?msg=" + quote("محصول با موفقیت ذخیره شد."), status_code=303)


@router.post("/products/{product_id}/toggle")
def product_toggle(product_id: int, request: Request, csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    p = db.get(Product, product_id)
    if p:
        p.is_active = not p.is_active
        db.commit()
    return RedirectResponse("/admin/products", status_code=303)


@router.post("/products/{product_id}/duplicate")
def product_duplicate(product_id: int, request: Request, csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    src = db.get(Product, product_id)
    if not src:
        raise HTTPException(status_code=404)
    copy = Product(
        category_id=src.category_id,
        title=f"{src.title} (کپی)",
        slug=_unique_slug(db, Product, f"{src.slug}-copy"),
        short_description=src.short_description,
        description=src.description,
        product_type=src.product_type,
        delivery_link=src.delivery_link,
        delivery_note=src.delivery_note,
        price=src.price,
        sale_price=src.sale_price,
        cover_image=src.cover_image,
        features_json=src.features_json,
        tags=src.tags,
        is_featured=False,
        is_active=False,
        download_limit=src.download_limit,
    )
    db.add(copy)
    db.commit()
    db.refresh(copy)
    return RedirectResponse(f"/admin/products/{copy.id}/edit?msg=" + quote("نسخه کپی به‌صورت پیش‌نویس ساخته شد."), status_code=303)


@router.post("/products/{product_id}/delete")
def product_delete(product_id: int, request: Request, csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    p = db.get(Product, product_id)
    if p:
        for pf in p.files:
            if not pf.stored_name.startswith("demo_"):
                remove_file_safe(DIGITAL_FILES_DIR, pf.stored_name)
        db.delete(p)
        db.commit()
    return RedirectResponse("/admin/products?msg=" + quote("محصول حذف شد."), status_code=303)


@router.post("/products/{product_id}/variants/add")
def variant_add(
    product_id: int,
    request: Request,
    name: str = Form(""),
    price: str = Form("0"),
    sale_price: str = Form(""),
    delivery_link: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    p = db.get(Product, product_id)
    if not p or not name.strip():
        return RedirectResponse(f"/admin/products/{product_id}/edit?err=" + quote("نام تنوع الزامی است."), status_code=303)
    pr = max(0, _parse_int(price, 0))
    sp = _parse_opt_int(sale_price)
    db.add(ProductVariant(
        product_id=p.id,
        name=name.strip()[:120],
        price=pr,
        sale_price=sp if (sp is not None and 0 <= sp < pr) else None,
        delivery_link=delivery_link.strip()[:500] or None,
        sort_order=len(p.variants) + 1,
    ))
    db.commit()
    return RedirectResponse(f"/admin/products/{product_id}/edit?msg=" + quote("تنوع جدید اضافه شد."), status_code=303)


@router.post("/variants/{variant_id}/delete")
def variant_delete(variant_id: int, request: Request, csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    v = db.get(ProductVariant, variant_id)
    pid = v.product_id if v else None
    if v:
        db.delete(v)
        db.commit()
    return RedirectResponse(f"/admin/products/{pid}/edit" if pid else "/admin/products", status_code=303)


@router.post("/products/{product_id}/files/add")
async def file_add(
    product_id: int,
    request: Request,
    file: UploadFile = File(...),
    display_name: str = Form(""),
    version: str = Form("1.0"),
    variant_id: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    p = db.get(Product, product_id)
    if not p:
        raise HTTPException(status_code=404)
    try:
        safe_disp, stored, size = await save_digital_file(file)
    except HTTPException as exc:
        return RedirectResponse(f"/admin/products/{product_id}/edit?err=" + quote(str(exc.detail)), status_code=303)
    vid = _parse_opt_int(variant_id)
    db.add(ProductFile(
        product_id=p.id,
        variant_id=vid if vid else None,
        display_name=(display_name.strip() or safe_disp)[:200],
        stored_name=stored,
        file_size=size,
        version=(version.strip() or "1.0")[:30],
    ))
    db.commit()
    return RedirectResponse(f"/admin/products/{product_id}/edit?msg=" + quote("فایل محصول با موفقیت آپلود شد."), status_code=303)


@router.post("/files/{file_id}/delete")
def file_delete(file_id: int, request: Request, csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    pf = db.get(ProductFile, file_id)
    pid = pf.product_id if pf else None
    if pf:
        if not pf.stored_name.startswith("demo_"):
            remove_file_safe(DIGITAL_FILES_DIR, pf.stored_name)
        db.delete(pf)
        db.commit()
    return RedirectResponse(f"/admin/products/{pid}/edit" if pid else "/admin/products", status_code=303)


@router.post("/products/{product_id}/licenses/add")
def licenses_add(
    product_id: int,
    request: Request,
    keys_text: str = Form(""),
    variant_id: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    p = db.get(Product, product_id)
    if not p:
        raise HTTPException(status_code=404)
    vid = _parse_opt_int(variant_id)
    lines = [ln.strip() for ln in (keys_text or "").splitlines() if ln.strip()]
    for ln in lines:
        db.add(LicenseKey(product_id=p.id, variant_id=vid if vid else None, key_value=ln, status="available"))
    db.commit()
    return RedirectResponse(f"/admin/products/{product_id}/edit?msg=" + quote(f"{len(lines)} کلید/اکانت جدید اضافه شد."), status_code=303)


@router.post("/licenses/{license_id}/delete")
def license_delete(license_id: int, request: Request, csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    lk = db.get(LicenseKey, license_id)
    pid = lk.product_id if lk else None
    if lk and lk.status != "sold":
        db.delete(lk)
        db.commit()
    return RedirectResponse(f"/admin/products/{pid}/edit" if pid else "/admin/products", status_code=303)


# ---------- Categories ----------
@router.get("/categories")
def categories_page(request: Request, db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    cats = db.query(Category).order_by(Category.sort_order.asc(), Category.id.asc()).all()
    counts = dict(db.query(Product.category_id, func.count(Product.id)).group_by(Product.category_id).all())
    return render(request, "admin/categories.html", base_context(request, db, user, admin_tab="categories", all_categories=cats, counts=counts))


@router.post("/categories/save")
def category_save(
    request: Request,
    category_id: str = Form(""),
    name: str = Form(""),
    slug: str = Form(""),
    description: str = Form(""),
    icon: str = Form("layers"),
    color: str = Form("#4f46e5"),
    sort_order: str = Form("0"),
    is_active: str = Form("1"),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    if not name.strip():
        return RedirectResponse("/admin/categories?err=" + quote("نام دسته‌بندی الزامی است."), status_code=303)
    cid = _parse_opt_int(category_id)
    cat = db.get(Category, cid) if cid else Category()
    if cid and not cat:
        raise HTTPException(status_code=404)
    cat.name = name.strip()[:100]
    cat.slug = _unique_slug(db, Category, slug.strip() or name.strip(), exclude_id=cat.id)
    cat.description = description.strip()[:300]
    cat.icon = (icon.strip() or "layers")[:32]
    cat.color = (color.strip() if re.fullmatch(r"#[0-9a-fA-F]{6}", color.strip()) else "#4f46e5")
    cat.sort_order = _parse_int(sort_order, 0)
    cat.is_active = (is_active == "1")
    if not cid:
        db.add(cat)
    db.commit()
    return RedirectResponse("/admin/categories?msg=" + quote("دسته‌بندی ذخیره شد."), status_code=303)


@router.post("/categories/{category_id}/delete")
def category_delete(category_id: int, request: Request, csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    cat = db.get(Category, category_id)
    if cat:
        db.delete(cat)
        db.commit()
    return RedirectResponse("/admin/categories?msg=" + quote("دسته‌بندی حذف شد."), status_code=303)


# ---------- Orders ----------
@router.get("/orders")
def orders_list(request: Request, status: str = "", q: str = "", db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    query = db.query(Order).join(User, User.id == Order.user_id)
    if status in ("pending_payment", "awaiting_verification", "completed", "rejected", "cancelled", "expired"):
        query = query.filter(Order.status == status)
    if q.strip():
        term = to_english_digits(q.strip())
        like = f"%{term}%"
        num = _parse_opt_int(term)
        conds = [Order.code.ilike(like), User.name.ilike(f"%{q.strip()}%"), User.phone.ilike(like), User.email.ilike(like)]
        if num:
            conds.append(Order.payable_amount == num)
        query = query.filter(or_(*conds))
    orders = query.order_by(Order.created_at.desc()).limit(200).all()
    return render(request, "admin/orders.html", base_context(request, db, user, admin_tab="orders", orders=orders, status_filter=status, q=q))


@router.get("/orders/{code}")
def admin_order_detail(code: str, request: Request, db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    order = db.query(Order).filter(Order.code == code).first()
    if not order:
        raise HTTPException(status_code=404, detail="سفارش یافت نشد.")
    matched_sms = db.get(SmsLog, order.matched_sms_id) if order.matched_sms_id else None
    return render(request, "admin/order_detail.html", base_context(request, db, user, admin_tab="orders", order=order, matched_sms=matched_sms))


@router.post("/orders/{code}/approve")
def admin_order_approve(code: str, request: Request, csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    order = db.query(Order).filter(Order.code == code).first()
    if not order:
        raise HTTPException(status_code=404)
    ok, msg = approve_order(db, order, verified_by="manual")
    db.commit()
    param = "msg" if ok else "err"
    return RedirectResponse(f"/admin/orders/{code}?{param}=" + quote(msg), status_code=303)


@router.post("/orders/{code}/reject")
def admin_order_reject(code: str, request: Request, reason: str = Form(""), csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    order = db.query(Order).filter(Order.code == code).first()
    if not order:
        raise HTTPException(status_code=404)
    reject_order(db, order, reason=reason)
    db.commit()
    return RedirectResponse(f"/admin/orders/{code}?msg=" + quote("سفارش رد شد."), status_code=303)


@router.post("/orders/{code}/cancel")
def admin_order_cancel(code: str, request: Request, csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    order = db.query(Order).filter(Order.code == code).first()
    if not order:
        raise HTTPException(status_code=404)
    cancel_order(db, order)
    db.commit()
    return RedirectResponse(f"/admin/orders/{code}?msg=" + quote("سفارش لغو شد."), status_code=303)


@router.post("/orders/{code}/note")
def admin_order_note(code: str, request: Request, admin_note: str = Form(""), csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    order = db.query(Order).filter(Order.code == code).first()
    if order:
        order.admin_note = admin_note.strip()
        db.commit()
    return RedirectResponse(f"/admin/orders/{code}?msg=" + quote("یادداشت ذخیره شد."), status_code=303)


# ---------- Coupons ----------
@router.get("/coupons")
def coupons_page(request: Request, db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    coupons = db.query(Coupon).order_by(Coupon.id.desc()).all()
    return render(request, "admin/coupons.html", base_context(request, db, user, admin_tab="coupons", coupons=coupons))


@router.post("/coupons/save")
def coupon_save(
    request: Request,
    code: str = Form(""),
    discount_type: str = Form("percent"),
    value: str = Form("10"),
    max_discount: str = Form(""),
    min_order_amount: str = Form("0"),
    max_uses: str = Form("0"),
    max_uses_per_user: str = Form("1"),
    expires_at: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    cleaned = re.sub(r"\s+", "", code.strip().upper())[:50]
    if len(cleaned) < 2:
        return RedirectResponse("/admin/coupons?err=" + quote("کد تخفیف معتبر وارد کنید."), status_code=303)
    if db.query(Coupon.id).filter(func.upper(Coupon.code) == cleaned).first():
        return RedirectResponse("/admin/coupons?err=" + quote("این کد تخفیف قبلاً ثبت شده است."), status_code=303)

    db.add(Coupon(
        code=cleaned,
        discount_type="fixed" if discount_type == "fixed" else "percent",
        value=max(1, _parse_int(value, 10)),
        max_discount=_parse_opt_int(max_discount),
        min_order_amount=max(0, _parse_int(min_order_amount, 0)),
        max_uses=max(0, _parse_int(max_uses, 0)),
        max_uses_per_user=max(0, _parse_int(max_uses_per_user, 1)),
        expires_at=_parse_opt_dt(expires_at),
        is_active=True,
    ))
    db.commit()
    return RedirectResponse("/admin/coupons?msg=" + quote("کد تخفیف جدید ساخته شد."), status_code=303)


@router.post("/coupons/{coupon_id}/toggle")
def coupon_toggle(coupon_id: int, request: Request, csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    c = db.get(Coupon, coupon_id)
    if c:
        c.is_active = not c.is_active
        db.commit()
    return RedirectResponse("/admin/coupons", status_code=303)


@router.post("/coupons/{coupon_id}/delete")
def coupon_delete(coupon_id: int, request: Request, csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    c = db.get(Coupon, coupon_id)
    if c:
        db.delete(c)
        db.commit()
    return RedirectResponse("/admin/coupons?msg=" + quote("کد تخفیف حذف شد."), status_code=303)


# ---------- Users ----------
@router.get("/users")
def users_page(request: Request, q: str = "", db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    query = db.query(User)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(User.name.ilike(like), User.phone.ilike(like), User.email.ilike(like)))
    users = query.order_by(User.id.desc()).limit(300).all()
    stats = {}
    for u in users:
        comp = [o.total_amount for o in u.orders if o.status == "completed"]
        stats[u.id] = {"orders": len(u.orders), "spent": sum(comp)}
    return render(request, "admin/users.html", base_context(request, db, user, admin_tab="users", users=users, user_stats=stats, q=q))


@router.post("/users/{uid}/toggle-active")
def user_toggle_active(uid: int, request: Request, csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    if uid == user.id:
        return RedirectResponse("/admin/users?err=" + quote("نمی‌توانید حساب خودتان را مسدود کنید."), status_code=303)
    target = db.get(User, uid)
    if target:
        target.is_active = not target.is_active
        db.commit()
    return RedirectResponse("/admin/users", status_code=303)


@router.post("/users/{uid}/reset-password")
def user_reset_password(uid: int, request: Request, new_password: str = Form(""), csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    if len(new_password) < 6:
        return RedirectResponse("/admin/users?err=" + quote("رمز عبور جدید باید حداقل ۶ کاراکتر باشد."), status_code=303)
    target = db.get(User, uid)
    if target:
        target.password_hash = hash_password(new_password)
        db.commit()
    return RedirectResponse("/admin/users?msg=" + quote("رمز عبور کاربر تغییر یافت."), status_code=303)


# ---------- Payments & SMS ----------
@router.get("/payments")
def payments_page(request: Request, db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    cards = db.query(BankCard).order_by(BankCard.sort_order.asc(), BankCard.id.asc()).all()
    sms_logs = db.query(SmsLog).order_by(SmsLog.received_at.desc()).limit(80).all()
    base_url = get_setting(db, "site_url", str(request.base_url).rstrip("/")).rstrip("/")
    webhook_url = f"{base_url}/api/webhooks/sms"
    open_orders = (
        db.query(Order)
        .filter(Order.status.in_(("pending_payment", "awaiting_verification", "rejected")))
        .order_by(Order.created_at.desc())
        .limit(50)
        .all()
    )
    return render(
        request,
        "admin/payments.html",
        base_context(
            request,
            db,
            user,
            admin_tab="payments",
            cards=cards,
            sms_logs=sms_logs,
            webhook_url=webhook_url,
            open_orders=open_orders,
        ),
    )


@router.post("/cards/save")
def card_save(
    request: Request,
    bank_name: str = Form(""),
    holder_name: str = Form(""),
    card_number: str = Form(""),
    sheba: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    digits = re.sub(r"\D+", "", to_english_digits(card_number))
    if len(digits) != 16:
        return RedirectResponse("/admin/payments?err=" + quote("شماره کارت باید دقیقاً ۱۶ رقم باشد."), status_code=303)
    if not bank_name.strip() or not holder_name.strip():
        return RedirectResponse("/admin/payments?err=" + quote("نام بانک و صاحب کارت الزامی است."), status_code=303)
    db.add(BankCard(
        bank_name=bank_name.strip()[:80],
        holder_name=holder_name.strip()[:120],
        card_number=digits,
        sheba=re.sub(r"\s+", "", to_english_digits(sheba).upper())[:34],
        is_active=True,
    ))
    db.commit()
    return RedirectResponse("/admin/payments?msg=" + quote("کارت بانکی جدید اضافه شد."), status_code=303)


@router.post("/cards/{card_id}/toggle")
def card_toggle(card_id: int, request: Request, csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    c = db.get(BankCard, card_id)
    if c:
        c.is_active = not c.is_active
        db.commit()
    return RedirectResponse("/admin/payments", status_code=303)


@router.post("/cards/{card_id}/delete")
def card_delete(card_id: int, request: Request, csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    c = db.get(BankCard, card_id)
    if c:
        db.delete(c)
        db.commit()
    return RedirectResponse("/admin/payments?msg=" + quote("کارت حذف شد."), status_code=303)


@router.post("/payments/settings")
def payment_settings_save(
    request: Request,
    payment_expire_minutes: str = Form("20"),
    payment_grace_minutes: str = Form("60"),
    unique_offset_min: str = Form("1"),
    unique_offset_max: str = Form("499"),
    sms_default_currency: str = Form("rial"),
    sms_sender_whitelist: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    set_setting(db, "payment_expire_minutes", str(max(5, _parse_int(payment_expire_minutes, 20))))
    set_setting(db, "payment_grace_minutes", str(max(10, _parse_int(payment_grace_minutes, 60))))
    min_o = max(1, _parse_int(unique_offset_min, 1))
    max_o = max(min_o, _parse_int(unique_offset_max, 499))
    set_setting(db, "unique_offset_min", str(min_o))
    set_setting(db, "unique_offset_max", str(max_o))
    set_setting(db, "sms_default_currency", "toman" if sms_default_currency == "toman" else "rial")
    set_setting(db, "sms_sender_whitelist", sms_sender_whitelist.strip())
    db.commit()
    return RedirectResponse("/admin/payments?msg=" + quote("تنظیمات پرداخت و پیامک ذخیره شد."), status_code=303)


@router.post("/payments/regenerate-secret")
def regenerate_webhook_secret(request: Request, csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    set_setting(db, "sms_webhook_secret", secrets.token_urlsafe(24))
    db.commit()
    return RedirectResponse("/admin/payments?msg=" + quote("کلید محرمانه جدید تولید شد. حتماً در اپلیکیشن گوشی هم به‌روزرسانی کنید."), status_code=303)


@router.post("/payments/test-sms")
async def test_sms_parser(request: Request, db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    if not user or not user.is_admin:
        return JSONResponse({"error": "forbidden"}, status_code=403)
    data = await request.json()
    sender = str(data.get("sender", ""))
    body = str(data.get("body", ""))
    cur = get_setting(db, "sms_default_currency", "rial")
    res = parse_bank_sms(sender, body, default_currency=cur)
    return JSONResponse({
        "direction": res.direction,
        "amount_toman": res.amount_toman,
        "raw_amount": res.raw_amount,
        "currency": res.currency,
        "bank": res.bank,
        "reason": res.reason,
    })


@router.post("/payments/sms/{sms_id}/match")
def manual_match_sms(
    sms_id: int,
    request: Request,
    order_code: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    sms = db.get(SmsLog, sms_id)
    order = db.query(Order).filter(Order.code == order_code.strip().upper()).first()
    if not sms or not order:
        return RedirectResponse("/admin/payments?err=" + quote("پیامک یا سفارش یافت نشد."), status_code=303)
    ok, msg = approve_order(db, order, verified_by="manual", sms_id=sms.id)
    if ok:
        sms.status = "matched"
        sms.matched_order_id = order.id
        sms.note = f"اتصال دستی به سفارش {order.code}"
    db.commit()
    return RedirectResponse("/admin/payments?" + ("msg=" if ok else "err=") + quote(msg), status_code=303)


# ---------- Reviews & Messages ----------
@router.get("/reviews")
def reviews_page(request: Request, db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    reviews = db.query(Review).order_by(Review.is_approved.asc(), Review.created_at.desc()).limit(100).all()
    messages = db.query(SupportMessage).order_by(SupportMessage.is_read.asc(), SupportMessage.created_at.desc()).limit(100).all()
    return render(request, "admin/reviews.html", base_context(request, db, user, admin_tab="reviews", reviews=reviews, messages=messages))


@router.post("/reviews/{rid}/approve")
def review_approve(rid: int, request: Request, csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    r = db.get(Review, rid)
    if r:
        r.is_approved = not r.is_approved
        db.commit()
    return RedirectResponse("/admin/reviews", status_code=303)


@router.post("/reviews/{rid}/delete")
def review_delete(rid: int, request: Request, csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    r = db.get(Review, rid)
    if r:
        db.delete(r)
        db.commit()
    return RedirectResponse("/admin/reviews?msg=" + quote("دیدگاه حذف شد."), status_code=303)


@router.post("/messages/{mid}/read")
def message_read(mid: int, request: Request, csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    m = db.get(SupportMessage, mid)
    if m:
        m.is_read = not m.is_read
        db.commit()
    return RedirectResponse("/admin/reviews", status_code=303)


@router.post("/messages/{mid}/delete")
def message_delete(mid: int, request: Request, csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    m = db.get(SupportMessage, mid)
    if m:
        db.delete(m)
        db.commit()
    return RedirectResponse("/admin/reviews?msg=" + quote("پیام حذف شد."), status_code=303)


# ---------- Settings & Backup ----------
@router.get("/settings")
def settings_page(request: Request, db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    return render(request, "admin/settings.html", base_context(request, db, user, admin_tab="settings"))


@router.post("/settings/save")
async def settings_save(request: Request, logo_file: Optional[UploadFile] = File(None), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    form = await request.form()
    verify_csrf(request, str(form.get("csrf_token", "")))

    text_keys = [
        "site_name",
        "site_tagline",
        "site_description",
        "site_url",
        "accent_color",
        "hero_badge",
        "hero_title",
        "hero_subtitle",
        "hero_cta_primary",
        "hero_cta_secondary",
        "promo_title",
        "promo_subtitle",
        "contact_email",
        "contact_telegram",
        "contact_instagram",
        "contact_support_hours",
        "footer_text",
        "enamad_html",
        "telegram_bot_token",
        "telegram_chat_id",
        "faq_json",
    ]
    for k in text_keys:
        if k in form:
            val = str(form.get(k, "")).strip()
            if k == "accent_color" and not re.fullmatch(r"#[0-9a-fA-F]{6}", val):
                val = "#4f46e5"
            if k == "faq_json":
                try:
                    parsed = json.loads(val)
                    if not isinstance(parsed, list):
                        continue
                except Exception:
                    continue
            set_setting(db, k, val)

    for bk in ("maintenance_mode", "allow_reviews", "auto_approve_reviews", "telegram_enabled"):
        set_setting(db, bk, "true" if form.get(bk) == "1" else "false")

    if logo_file and logo_file.filename:
        try:
            saved = await save_image(logo_file, IMAGES_DIR)
            set_setting(db, "logo_url", f"/uploads/images/{saved}")
        except HTTPException as exc:
            return RedirectResponse("/admin/settings?err=" + quote(str(exc.detail)), status_code=303)

    db.commit()
    return RedirectResponse("/admin/settings?msg=" + quote("تنظیمات با موفقیت ذخیره شد."), status_code=303)


@router.post("/settings/test-telegram")
def telegram_test(request: Request, csrf_token: str = Form(""), db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    verify_csrf(request, csrf_token)
    ok, msg = send_telegram_test(get_setting(db, "telegram_bot_token", ""), get_setting(db, "telegram_chat_id", ""))
    return RedirectResponse("/admin/settings?" + ("msg=" if ok else "err=") + quote(msg), status_code=303)


@router.get("/export/{kind}.csv")
def export_csv(kind: str, request: Request, db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    if kind == "users":
        content = export_users_csv(db)
    elif kind == "orders":
        content = export_orders_csv(db)
    elif kind == "products":
        content = export_products_csv(db)
    else:
        raise HTTPException(status_code=404)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="sitebuilder-{kind}.csv"'},
    )


@router.get("/backup/download")
def download_backup(request: Request, db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    redir = _guard(request, user)
    if redir:
        return redir
    src_path = DATA_DIR / "sitebuilder.db"
    if not src_path.is_file():
        raise HTTPException(status_code=404, detail="فایل دیتابیس یافت نشد.")
    ts = utcnow().strftime("%Y%m%d-%H%M%S")
    dst_path = BACKUPS_DIR / f"sitebuilder-backup-{ts}.db"
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    src_conn = sqlite3.connect(str(src_path))
    dst_conn = sqlite3.connect(str(dst_path))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    return FileResponse(path=str(dst_path), filename=dst_path.name, media_type="application/octet-stream")
