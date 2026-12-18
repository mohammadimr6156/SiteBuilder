from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import asc, desc, func, or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Category, Order, OrderItem, Product, Review, SupportMessage, User
from app.security import client_ip, rate_limiter, verify_csrf
from app.services.payment import available_license_count
from app.services.settings_svc import get_setting_bool
from app.services.telegram import send_telegram_notice
from app.web import base_context, get_current_user, product_stock_map, product_type_label, render

router = APIRouter()


def _check_maintenance(db: Session, user: Optional[User]) -> bool:
    if user and user.is_admin:
        return False
    return get_setting_bool(db, "maintenance_mode", False)


@router.get("/")
def home(request: Request, db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    if _check_maintenance(db, user):
        return render(request, "maintenance.html", base_context(request, db, user), status_code=503)

    featured = (
        db.query(Product)
        .filter(Product.is_active.is_(True), Product.is_featured.is_(True))
        .order_by(Product.sales_count.desc(), Product.id.desc())
        .limit(8)
        .all()
    )
    latest = (
        db.query(Product)
        .filter(Product.is_active.is_(True))
        .order_by(Product.created_at.desc(), Product.id.desc())
        .limit(8)
        .all()
    )
    bestsellers = (
        db.query(Product)
        .filter(Product.is_active.is_(True))
        .order_by(Product.sales_count.desc(), Product.views_count.desc())
        .limit(4)
        .all()
    )
    all_shown = list({p.id: p for p in (featured + latest + bestsellers)}.values())
    stocks = product_stock_map(db, all_shown)

    # Category product counts
    cat_counts = dict(
        db.query(Product.category_id, func.count(Product.id))
        .filter(Product.is_active.is_(True), Product.category_id.isnot(None))
        .group_by(Product.category_id)
        .all()
    )

    total_products = db.query(func.count(Product.id)).filter(Product.is_active.is_(True)).scalar() or 0
    total_sales = db.query(func.coalesce(func.sum(Product.sales_count), 0)).scalar() or 0
    total_users = db.query(func.count(User.id)).scalar() or 0

    ctx = base_context(
        request,
        db,
        user,
        featured_products=featured,
        latest_products=latest,
        bestsellers=bestsellers,
        stocks=stocks,
        cat_counts=cat_counts,
        stats={"products": total_products, "sales": total_sales, "users": total_users},
        active_nav="home",
    )
    return render(request, "home.html", ctx)


@router.get("/shop")
def shop(
    request: Request,
    q: str = "",
    category: str = "",
    ptype: str = "",
    sale: str = "",
    in_stock: str = "",
    sort: str = "newest",
    min_price: str = "",
    max_price: str = "",
    page: int = 1,
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
):
    if _check_maintenance(db, user):
        return render(request, "maintenance.html", base_context(request, db, user), status_code=503)

    query = db.query(Product).filter(Product.is_active.is_(True))
    active_category: Optional[Category] = None

    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(
                Product.title.ilike(like),
                Product.short_description.ilike(like),
                Product.tags.ilike(like),
            )
        )
    if category.strip():
        active_category = db.query(Category).filter(Category.slug == category.strip()).first()
        if active_category:
            query = query.filter(Product.category_id == active_category.id)
    if ptype in ("file", "license", "hybrid", "link"):
        query = query.filter(Product.product_type == ptype)
    if sale == "1":
        query = query.filter(Product.sale_price.isnot(None), Product.sale_price < Product.price)

    eff_price = func.coalesce(Product.sale_price, Product.price)
    try:
        if min_price.strip():
            query = query.filter(eff_price >= int(min_price.strip()))
    except ValueError:
        pass
    try:
        if max_price.strip():
            query = query.filter(eff_price <= int(max_price.strip()))
    except ValueError:
        pass

    if sort == "popular":
        query = query.order_by(desc(Product.sales_count), desc(Product.views_count))
    elif sort == "price_asc":
        query = query.order_by(asc(eff_price), desc(Product.id))
    elif sort == "price_desc":
        query = query.order_by(desc(eff_price), desc(Product.id))
    else:
        sort = "newest"
        query = query.order_by(desc(Product.created_at), desc(Product.id))

    all_products = query.all()
    stocks = product_stock_map(db, all_products)

    if in_stock == "1":
        all_products = [p for p in all_products if stocks.get(p.id) is None or (stocks.get(p.id) or 0) > 0]

    per_page = 12
    page = max(1, page)
    total = len(all_products)
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = min(page, total_pages)
    products = all_products[(page - 1) * per_page : page * per_page]

    ctx = base_context(
        request,
        db,
        user,
        products=products,
        stocks=stocks,
        total=total,
        page=page,
        total_pages=total_pages,
        active_category=active_category,
        filters={
            "q": q,
            "category": category,
            "ptype": ptype,
            "sale": sale,
            "in_stock": in_stock,
            "sort": sort,
            "min_price": min_price,
            "max_price": max_price,
        },
        active_nav="shop",
    )
    return render(request, "shop.html", ctx)


@router.get("/product/{slug}")
def product_detail(slug: str, request: Request, db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    if _check_maintenance(db, user):
        return render(request, "maintenance.html", base_context(request, db, user), status_code=503)

    product = db.query(Product).filter(Product.slug == slug, Product.is_active.is_(True)).first()
    if not product:
        raise HTTPException(status_code=404, detail="محصول مورد نظر یافت نشد.")

    product.views_count += 1
    db.commit()

    active_variants = [v for v in product.variants if v.is_active]
    variant_stocks = {}
    for v in active_variants:
        if product.product_type in ("license", "hybrid"):
            variant_stocks[v.id] = available_license_count(db, product.id, v.id)
        else:
            variant_stocks[v.id] = None

    base_stock = None
    if product.product_type in ("license", "hybrid") and not active_variants:
        base_stock = available_license_count(db, product.id, None)

    approved_reviews = [r for r in product.reviews if r.is_approved]
    avg_rating = round(sum(r.rating for r in approved_reviews) / len(approved_reviews), 1) if approved_reviews else 0

    related = (
        db.query(Product)
        .filter(Product.is_active.is_(True), Product.id != product.id)
        .order_by((Product.category_id == product.category_id).desc(), Product.sales_count.desc())
        .limit(4)
        .all()
    )
    related_stocks = product_stock_map(db, related)

    has_purchased = False
    if user:
        has_purchased = (
            db.query(OrderItem.id)
            .join(Order, Order.id == OrderItem.order_id)
            .filter(Order.user_id == user.id, Order.status == "completed", OrderItem.product_id == product.id)
            .first()
            is not None
        )

    ctx = base_context(
        request,
        db,
        user,
        product=product,
        active_variants=active_variants,
        variant_stocks=variant_stocks,
        base_stock=base_stock,
        reviews=approved_reviews,
        avg_rating=avg_rating,
        has_purchased=has_purchased,
        related_products=related,
        stocks=related_stocks,
        active_nav="shop",
    )
    return render(request, "product.html", ctx)


@router.post("/product/{slug}/review")
def submit_review(
    slug: str,
    request: Request,
    rating: int = Form(5),
    comment: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
):
    verify_csrf(request, csrf_token)
    if not user:
        return RedirectResponse(f"/auth?next=/product/{quote(slug)}", status_code=303)
    rate_limiter.check(f"review:{user.id}", 5, 300)

    if not get_setting_bool(db, "allow_reviews", True):
        return RedirectResponse(f"/product/{quote(slug)}?err=" + quote("ثبت دیدگاه غیرفعال است."), status_code=303)

    product = db.query(Product).filter(Product.slug == slug, Product.is_active.is_(True)).first()
    if not product:
        raise HTTPException(status_code=404, detail="محصول یافت نشد.")

    text = comment.strip()
    if len(text) < 4:
        return RedirectResponse(f"/product/{quote(slug)}?err=" + quote("متن دیدگاه بسیار کوتاه است."), status_code=303)

    auto_approve = get_setting_bool(db, "auto_approve_reviews", False) or user.is_admin
    db.add(
        Review(
            product_id=product.id,
            user_id=user.id,
            rating=max(1, min(5, int(rating))),
            comment=text[:1000],
            is_approved=auto_approve,
        )
    )
    db.commit()
    msg = "دیدگاه شما ثبت شد." if auto_approve else "دیدگاه شما ثبت شد و پس از تایید مدیر نمایش داده می‌شود."
    return RedirectResponse(f"/product/{quote(slug)}?msg=" + quote(msg), status_code=303)


@router.get("/api/search")
def api_search(q: str = "", db: Session = Depends(get_db)):
    term = q.strip()
    if len(term) < 2:
        return JSONResponse({"results": []})
    like = f"%{term}%"
    products = (
        db.query(Product)
        .filter(
            Product.is_active.is_(True),
            or_(Product.title.ilike(like), Product.short_description.ilike(like), Product.tags.ilike(like)),
        )
        .order_by(Product.sales_count.desc())
        .limit(6)
        .all()
    )
    return JSONResponse({
        "results": [
            {
                "id": p.id,
                "title": p.title,
                "slug": p.slug,
                "price": p.effective_price,
                "cover_image": p.cover_image or "/static/img/cover-default.svg",
                "type_label": product_type_label(p.product_type),
            }
            for p in products
        ]
    })


@router.get("/contact")
def contact_page(request: Request, db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    return render(request, "contact.html", base_context(request, db, user, active_nav="contact"))


@router.post("/contact")
def contact_submit(
    request: Request,
    name: str = Form(""),
    contact: str = Form(""),
    subject: str = Form(""),
    message: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
):
    verify_csrf(request, csrf_token)
    rate_limiter.check(f"contact:{client_ip(request)}", 5, 300)

    if len(name.strip()) < 2 or len(contact.strip()) < 4 or len(message.strip()) < 5:
        return RedirectResponse("/contact?err=" + quote("لطفاً تمام فیلدها را با دقت تکمیل کنید."), status_code=303)

    db.add(
        SupportMessage(
            user_id=user.id if user else None,
            name=name.strip()[:120],
            contact=contact.strip()[:160],
            subject=(subject.strip() or "پیام پشتیبانی")[:200],
            message=message.strip()[:2000],
        )
    )
    db.commit()
    send_telegram_notice(db, f"📩 پیام پشتیبانی جدید\nاز: {name.strip()} ({contact.strip()})\nموضوع: {subject.strip()}\n\n{message.strip()[:400]}")
    return RedirectResponse("/contact?msg=" + quote("پیام شما با موفقیت ارسال شد. به‌زودی پاسخ خواهیم داد."), status_code=303)
