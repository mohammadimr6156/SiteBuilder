"""Shared Jinja2 helpers, formatting filters, auth dependencies, and cart utilities."""

import html
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from fastapi import Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from markupsafe import Markup
from sqlalchemy.orm import Session

from app import __version__
from app.database import get_db
from app.models import Category, Order, Product, ProductVariant, User, Wishlist
from app.security import SESSION_COOKIE, get_or_create_csrf, read_session_token
from app.services.payment import available_license_count
from app.services.settings_svc import get_all_settings

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

EN_TO_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")

ORDER_STATUS_META: dict[str, tuple[str, str]] = {
    "pending_payment": ("در انتظار پرداخت", "warning"),
    "awaiting_verification": ("در انتظار تایید", "info"),
    "completed": ("تایید و تحویل‌شده", "success"),
    "rejected": ("رد شده", "danger"),
    "cancelled": ("لغو شده", "muted"),
    "expired": ("منقضی شده", "muted"),
}

PRODUCT_TYPE_LABELS: dict[str, str] = {
    "file": "فایل دانلودی",
    "license": "لایسنس آنی",
    "hybrid": "فایل + لایسنس",
    "link": "لینک اختصاصی",
}


def fa_digits(value) -> str:
    return str(value if value is not None else "").translate(EN_TO_FA)


def format_toman(value, suffix: bool = True) -> str:
    try:
        n = int(value or 0)
    except (TypeError, ValueError):
        n = 0
    if n == 0 and suffix:
        return "رایگان"
    formatted = f"{n:,}".replace(",", "٬")
    return f"{formatted} تومان" if suffix else formatted


def format_num(value) -> str:
    try:
        return f"{int(value or 0):,}".replace(",", "٬")
    except (TypeError, ValueError):
        return "0"


def format_card(card: str) -> str:
    digits = re.sub(r"\D+", "", card or "")
    return " - ".join(digits[i:i + 4] for i in range(0, len(digits), 4)) if digits else ""


def format_filesize(size: int) -> str:
    try:
        b = float(size or 0)
    except (TypeError, ValueError):
        return "0 B"
    for unit in ("B", "KB", "MB", "GB"):
        if b < 1024.0 or unit == "GB":
            return f"{b:.1f} {unit}" if unit != "B" else f"{int(b)} B"
        b /= 1024.0
    return f"{b:.1f} GB"


def _gregorian_to_jalali(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    gy2 = gy + 1 if gm > 2 else gy
    days = (
        355666
        + (365 * gy)
        + ((gy2 + 3) // 4)
        - ((gy2 + 99) // 100)
        + ((gy2 + 399) // 400)
        + gd
        + g_d_m[gm - 1]
    )
    jy = -1595 + (33 * (days // 12053))
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + (days // 31)
        jd = 1 + (days % 31)
    else:
        jm = 7 + ((days - 186) // 30)
        jd = 1 + ((days - 186) % 30)
    return jy, jm, jd


def format_jalali(dt: Optional[datetime], with_time: bool = True) -> str:
    if not dt:
        return "—"
    tehran = dt + timedelta(hours=3, minutes=30)
    jy, jm, jd = _gregorian_to_jalali(tehran.year, tehran.month, tehran.day)
    if with_time:
        return f"{jy:04d}/{jm:02d}/{jd:02d} - {tehran.hour:02d}:{tehran.minute:02d}"
    return f"{jy:04d}/{jm:02d}/{jd:02d}"


def render_markdown_lite(text: str) -> Markup:
    """Safe, XSS-proof minimal Markdown renderer (headings, bold, bullets, paragraphs)."""
    if not text:
        return Markup("")
    escaped = html.escape(text.strip())
    lines = escaped.splitlines()
    out: list[str] = []
    in_list = False
    for raw in lines:
        line = raw.strip()
        if not line:
            if in_list:
                out.append("</ul>")
                in_list = False
            continue
        # Bold **text**
        line = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", line)
        # Inline code `text`
        line = re.sub(r"`([^`]+)`", r"<code>\1</code>", line)
        if line.startswith("### "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<h4>{line[4:]}</h4>")
        elif line.startswith("## "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<h3>{line[3:]}</h3>")
        elif line.startswith(("- ", "* ")):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{line[2:]}</li>")
        else:
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<p>{line}</p>")
    if in_list:
        out.append("</ul>")
    return Markup("\n".join(out))


def status_label(status: str) -> str:
    return ORDER_STATUS_META.get(status, (status, "muted"))[0]


def status_badge(status: str) -> str:
    return ORDER_STATUS_META.get(status, (status, "muted"))[1]


def product_type_label(ptype: str) -> str:
    return PRODUCT_TYPE_LABELS.get(ptype, ptype)


def from_json_safe(raw: str, default=None):
    try:
        return json.loads(raw or "")
    except Exception:
        return default if default is not None else []


templates.env.filters["toman"] = format_toman
templates.env.filters["num"] = format_num
templates.env.filters["fa"] = fa_digits
templates.env.filters["card"] = format_card
templates.env.filters["filesize"] = format_filesize
templates.env.filters["jalali"] = format_jalali
templates.env.filters["md"] = render_markdown_lite
templates.env.filters["status_label"] = status_label
templates.env.filters["status_badge"] = status_badge
templates.env.filters["ptype"] = product_type_label
templates.env.filters["from_json"] = from_json_safe
templates.env.globals["app_version"] = __version__


def get_current_user(request: Request, db: Session = Depends(get_db)) -> Optional[User]:
    token = request.cookies.get(SESSION_COOKIE)
    uid = read_session_token(token)
    if not uid:
        return None
    user = db.get(User, uid)
    if not user or not user.is_active:
        return None
    return user


def require_user(request: Request, user: Optional[User] = Depends(get_current_user)) -> User:
    if not user:
        nxt = request.url.path
        if request.url.query:
            nxt += "?" + request.url.query
        raise HTTPException(status_code=303, headers={"Location": f"/auth?next={nxt}"})
    return user


def require_admin(request: Request, user: Optional[User] = Depends(get_current_user)) -> User:
    if not user:
        raise HTTPException(status_code=303, headers={"Location": f"/auth?next={request.url.path}"})
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="شما دسترسی به پنل مدیریت ندارید.")
    return user


def product_stock_map(db: Session, products: list[Product]) -> dict[int, Optional[int]]:
    """Returns dict[product_id -> available count or None if unlimited]."""
    out: dict[int, Optional[int]] = {}
    for p in products:
        if p.product_type not in ("license", "hybrid"):
            out[p.id] = None
            continue
        active_vars = [v for v in p.variants if v.is_active]
        if active_vars:
            out[p.id] = sum(available_license_count(db, p.id, v.id) for v in active_vars)
        else:
            out[p.id] = available_license_count(db, p.id, None)
    return out


def base_context(request: Request, db: Session, user: Optional[User] = None, **extra) -> dict:
    settings = get_all_settings(db)
    categories = (
        db.query(Category)
        .filter(Category.is_active.is_(True))
        .order_by(Category.sort_order.asc(), Category.id.asc())
        .all()
    )
    wishlist_ids: set[int] = set()
    if user:
        wishlist_ids = {row[0] for row in db.query(Wishlist.product_id).filter(Wishlist.user_id == user.id).all()}

    has_admin = db.query(User.id).filter(User.is_admin.is_(True)).first() is not None
    pending_count = 0
    if user and user.is_admin:
        pending_count = db.query(Order.id).filter(Order.status == "awaiting_verification").count()

    ctx = {
        "request": request,
        "settings": settings,
        "categories": categories,
        "user": user,
        "wishlist_ids": wishlist_ids,
        "csrf_token": get_or_create_csrf(request),
        "has_admin": has_admin,
        "pending_orders_count": pending_count,
        "app_version": __version__,
        "flash_msg": request.query_params.get("msg", ""),
        "flash_err": request.query_params.get("err", ""),
    }
    ctx.update(extra)
    return ctx


def render(request: Request, template_name: str, context: dict, status_code: int = 200):
    return templates.TemplateResponse(request, template_name, context, status_code=status_code)


def resolve_cart_details(db: Session, raw_items: list[dict]) -> dict:
    items = []
    subtotal = 0
    for entry in raw_items or []:
        try:
            pid = int(entry.get("product_id", 0))
            vid_raw = entry.get("variant_id")
            vid = int(vid_raw) if vid_raw not in (None, "", 0, "0") else None
            qty = max(1, min(int(entry.get("quantity", 1)), 20))
        except (TypeError, ValueError):
            continue
        product = db.get(Product, pid)
        if not product or not product.is_active:
            continue
        variant: Optional[ProductVariant] = None
        if vid:
            variant = db.get(ProductVariant, vid)
            if not variant or variant.product_id != product.id or not variant.is_active:
                variant = None
        if not variant:
            active_vars = [v for v in product.variants if v.is_active]
            if active_vars:
                variant = active_vars[0]

        if product.product_type not in ("license", "hybrid"):
            qty = 1
            stock = None
        else:
            stock = available_license_count(db, product.id, variant.id if variant else None)

        unit_price = variant.effective_price if variant else product.effective_price
        line_total = unit_price * qty
        subtotal += line_total
        items.append({
            "product_id": product.id,
            "variant_id": variant.id if variant else None,
            "slug": product.slug,
            "title": product.title,
            "variant_name": variant.name if variant else "",
            "cover_image": product.cover_image or "/static/img/cover-default.svg",
            "product_type": product.product_type,
            "product_type_label": product_type_label(product.product_type),
            "unit_price": unit_price,
            "quantity": qty,
            "line_total": line_total,
            "stock": stock,
            "can_qty": product.product_type in ("license", "hybrid"),
        })
    return {"items": items, "subtotal": subtotal, "count": sum(i["quantity"] for i in items)}
