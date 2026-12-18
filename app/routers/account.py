from pathlib import Path
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.config import DIGITAL_FILES_DIR, RECEIPTS_DIR
from app.database import get_db
from app.models import Order, OrderItem, ProductFile, User, Wishlist
from app.security import hash_password, normalize_email, normalize_phone, verify_csrf, verify_password
from app.web import base_context, get_current_user, product_stock_map, render

router = APIRouter()


@router.get("/account")
def account_page(request: Request, tab: str = "orders", db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    if not user:
        return RedirectResponse("/auth?next=/account", status_code=303)

    orders = db.query(Order).filter(Order.user_id == user.id).order_by(Order.created_at.desc()).all()
    completed_items = [item for o in orders if o.status == "completed" for item in o.items]
    wish_rows = db.query(Wishlist).filter(Wishlist.user_id == user.id).order_by(Wishlist.created_at.desc()).all()
    wish_products = [w.product for w in wish_rows if w.product and w.product.is_active]
    stocks = product_stock_map(db, wish_products)

    ctx = base_context(
        request,
        db,
        user,
        tab=tab if tab in ("orders", "downloads", "wishlist", "profile") else "orders",
        orders=orders,
        completed_items=completed_items,
        wish_products=wish_products,
        stocks=stocks,
        active_nav="account",
    )
    return render(request, "account.html", ctx)


@router.post("/account/profile")
def account_update_profile(
    request: Request,
    name: str = Form(""),
    phone: str = Form(""),
    email: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
):
    verify_csrf(request, csrf_token)
    if not user:
        return RedirectResponse("/auth?next=/account", status_code=303)

    if len(name.strip()) < 2:
        return RedirectResponse("/account?tab=profile&err=" + quote("نام معتبر وارد کنید."), status_code=303)

    new_phone = normalize_phone(phone) if phone.strip() else None
    new_email = normalize_email(email) if email.strip() else None
    if phone.strip() and not new_phone:
        return RedirectResponse("/account?tab=profile&err=" + quote("فرمت شماره موبایل صحیح نیست."), status_code=303)
    if email.strip() and not new_email:
        return RedirectResponse("/account?tab=profile&err=" + quote("فرمت ایمیل صحیح نیست."), status_code=303)
    if not new_phone and not new_email:
        return RedirectResponse("/account?tab=profile&err=" + quote("حداقل یکی از شماره موبایل یا ایمیل باید ثبت باشد."), status_code=303)

    if new_phone and new_phone != user.phone:
        if db.query(User.id).filter(User.phone == new_phone, User.id != user.id).first():
            return RedirectResponse("/account?tab=profile&err=" + quote("این شماره موبایل توسط حساب دیگری استفاده شده است."), status_code=303)
    if new_email and new_email != user.email:
        if db.query(User.id).filter(User.email == new_email, User.id != user.id).first():
            return RedirectResponse("/account?tab=profile&err=" + quote("این ایمیل توسط حساب دیگری استفاده شده است."), status_code=303)

    user.name = name.strip()[:120]
    user.phone = new_phone
    user.email = new_email
    db.commit()
    return RedirectResponse("/account?tab=profile&msg=" + quote("اطلاعات پروفایل به‌روزرسانی شد."), status_code=303)


@router.post("/account/password")
def account_change_password(
    request: Request,
    current_password: str = Form(""),
    new_password: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
):
    verify_csrf(request, csrf_token)
    if not user:
        return RedirectResponse("/auth?next=/account", status_code=303)
    if not verify_password(current_password, user.password_hash):
        return RedirectResponse("/account?tab=profile&err=" + quote("رمز عبور فعلی نادرست است."), status_code=303)
    if len(new_password) < 6:
        return RedirectResponse("/account?tab=profile&err=" + quote("رمز عبور جدید باید حداقل ۶ کاراکتر باشد."), status_code=303)

    user.password_hash = hash_password(new_password)
    db.commit()
    return RedirectResponse("/account?tab=profile&msg=" + quote("رمز عبور با موفقیت تغییر یافت."), status_code=303)


@router.get("/downloads/{item_id}/{file_id}")
def download_digital_file(item_id: int, file_id: int, db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    if not user:
        return RedirectResponse("/auth?next=/account?tab=downloads", status_code=303)

    item = db.get(OrderItem, item_id)
    if not item or not item.order:
        raise HTTPException(status_code=404, detail="آیتم سفارش یافت نشد.")
    if item.order.user_id != user.id and not user.is_admin:
        raise HTTPException(status_code=403, detail="دسترسی به این فایل مجاز نیست.")
    if item.order.status != "completed" and not user.is_admin:
        raise HTTPException(status_code=403, detail="ابتدا باید پرداخت سفارش تایید شود.")

    pf = db.get(ProductFile, file_id)
    if not pf or pf.product_id != item.product_id:
        raise HTTPException(status_code=404, detail="فایل مورد نظر یافت نشد.")
    if pf.variant_id and item.variant_id and pf.variant_id != item.variant_id:
        raise HTTPException(status_code=403, detail="این فایل متعلق به تنوع خریداری‌شده نیست.")

    if item.product and item.product.download_limit > 0 and item.download_count >= item.product.download_limit and not user.is_admin:
        raise HTTPException(status_code=403, detail="سقف تعداد مجاز دانلود برای این سفارش تکمیل شده است.")

    clean = Path(pf.stored_name).name
    path = (DIGITAL_FILES_DIR / clean).resolve()
    try:
        path.relative_to(DIGITAL_FILES_DIR.resolve())
    except ValueError:
        raise HTTPException(status_code=403, detail="مسیر فایل نامعتبر است.")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="فایل روی سرور موجود نیست.")

    item.download_count += 1
    db.commit()
    return FileResponse(path=str(path), filename=pf.display_name, media_type="application/octet-stream")


@router.get("/media/receipts/{order_code}")
def view_receipt_file(order_code: str, db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    if not user:
        raise HTTPException(status_code=401, detail="نیاز به ورود")
    order = db.query(Order).filter(Order.code == order_code).first()
    if not order or not order.receipt_image:
        raise HTTPException(status_code=404, detail="فیش یافت نشد.")
    if order.user_id != user.id and not user.is_admin:
        raise HTTPException(status_code=403, detail="دسترسی غیرمجاز")

    clean = Path(order.receipt_image).name
    path = (RECEIPTS_DIR / clean).resolve()
    try:
        path.relative_to(RECEIPTS_DIR.resolve())
    except ValueError:
        raise HTTPException(status_code=403, detail="مسیر نامعتبر")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="فایل فیش موجود نیست.")
    return FileResponse(path=str(path))
