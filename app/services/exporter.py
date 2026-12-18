"""UTF-8 BOM CSV exports (Excel-friendly for Persian text)."""

import csv
import io
from sqlalchemy.orm import Session
from app.models import Order, Product, User


def _build_csv(headers: list[str], rows: list[list]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def export_users_csv(db: Session) -> bytes:
    users = db.query(User).order_by(User.id.desc()).all()
    rows = []
    for u in users:
        completed = [o for o in u.orders if o.status == "completed"]
        spent = sum(o.total_amount for o in completed)
        rows.append([
            u.id,
            u.name,
            u.phone or "",
            u.email or "",
            "ادمین" if u.is_admin else "کاربر",
            "فعال" if u.is_active else "مسدود",
            len(u.orders),
            spent,
            u.created_at.strftime("%Y-%m-%d %H:%M"),
        ])
    return _build_csv(
        ["شناسه", "نام", "موبایل", "ایمیل", "نقش", "وضعیت", "تعداد سفارش", "مجموع خرید (تومان)", "تاریخ عضویت"],
        rows,
    )


def export_orders_csv(db: Session) -> bytes:
    orders = db.query(Order).order_by(Order.id.desc()).all()
    rows = []
    for o in orders:
        rows.append([
            o.code,
            o.user.name if o.user else "",
            o.user.identifier if o.user else "",
            o.status,
            o.subtotal,
            o.discount_amount,
            o.coupon_code or "",
            o.total_amount,
            o.payable_amount,
            o.verified_by or "",
            o.tracking_code,
            o.created_at.strftime("%Y-%m-%d %H:%M"),
            o.paid_at.strftime("%Y-%m-%d %H:%M") if o.paid_at else "",
        ])
    return _build_csv(
        [
            "کد سفارش",
            "مشتری",
            "تماس",
            "وضعیت",
            "جمع کل",
            "تخفیف",
            "کد تخفیف",
            "مبلغ سفارش",
            "مبلغ یکتا (واریزی)",
            "روش تایید",
            "کد پیگیری",
            "تاریخ ثبت",
            "تاریخ تایید",
        ],
        rows,
    )


def export_products_csv(db: Session) -> bytes:
    products = db.query(Product).order_by(Product.id.desc()).all()
    rows = []
    for p in products:
        rows.append([
            p.id,
            p.title,
            p.slug,
            p.category.name if p.category else "",
            p.product_type,
            p.price,
            p.sale_price if p.sale_price is not None else "",
            p.sales_count,
            "فعال" if p.is_active else "پیش‌نویس",
            "ویژه" if p.is_featured else "",
            p.created_at.strftime("%Y-%m-%d"),
        ])
    return _build_csv(
        ["شناسه", "عنوان", "اسلاگ", "دسته‌بندی", "نوع", "قیمت (تومان)", "قیمت تخفیف", "تعداد فروش", "وضعیت", "ویژه", "تاریخ ایجاد"],
        rows,
    )
