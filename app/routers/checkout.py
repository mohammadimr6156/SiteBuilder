import json
import re
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Order, User, utcnow
from app.security import client_ip, rate_limiter, to_english_digits, verify_csrf
from app.services.payment import (
    CheckoutError,
    cancel_order,
    create_order_from_cart,
    extend_expired_order,
    release_expired_reservations,
)
from app.services.storage import save_receipt
from app.services.telegram import send_telegram_notice
from app.web import base_context, get_current_user, render, status_badge, status_label

router = APIRouter()


@router.get("/checkout")
def checkout_page(request: Request, db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    return render(request, "checkout.html", base_context(request, db, user, active_nav="cart"))


@router.post("/checkout/create")
def checkout_create(
    request: Request,
    cart_json: str = Form("[]"),
    coupon_code: str = Form(""),
    customer_note: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
):
    verify_csrf(request, csrf_token)
    if not user:
        return RedirectResponse("/auth?next=/checkout", status_code=303)
    rate_limiter.check(f"checkout:{user.id}:{client_ip(request)}", 12, 300)

    try:
        items = json.loads(cart_json or "[]")
        if not isinstance(items, list):
            items = []
    except Exception:
        items = []

    try:
        order = create_order_from_cart(db, user, items, coupon_code=coupon_code, customer_note=customer_note)
    except CheckoutError as exc:
        db.rollback()
        return RedirectResponse("/checkout?err=" + quote(str(exc)), status_code=303)

    if order.status == "completed":
        send_telegram_notice(db, f"🎁 سفارش رایگان ثبت و تکمیل شد\nکد: {order.code}\nکاربر: {user.name} ({user.identifier})")
        return RedirectResponse(f"/orders/{order.code}?cleared=1&msg=" + quote("سفارش شما با موفقیت تکمیل شد!"), status_code=303)

    send_telegram_notice(
        db,
        f"🛒 سفارش جدید ثبت شد\nکد: {order.code}\nمشتری: {user.name} ({user.identifier})\n"
        f"مبلغ یکتا: {order.payable_amount:,} تومان (اصل: {order.total_amount:,} + {order.unique_offset})",
    )
    return RedirectResponse(f"/orders/{order.code}?cleared=1", status_code=303)


def _get_user_order(db: Session, code: str, user: User) -> Order:
    order = db.query(Order).filter(Order.code == code).first()
    if not order:
        raise HTTPException(status_code=404, detail="سفارش مورد نظر یافت نشد.")
    if order.user_id != user.id and not user.is_admin:
        raise HTTPException(status_code=403, detail="دسترسی به این سفارش مجاز نیست.")
    return order


@router.get("/orders/{code}")
def order_detail_page(code: str, request: Request, db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    if not user:
        return RedirectResponse(f"/auth?next=/orders/{quote(code)}", status_code=303)

    release_expired_reservations(db)
    db.commit()

    order = _get_user_order(db, code, user)
    remaining_seconds = 0
    if order.status == "pending_payment" and order.expires_at:
        remaining_seconds = max(0, int((order.expires_at - utcnow()).total_seconds()))

    ctx = base_context(
        request,
        db,
        user,
        order=order,
        remaining_seconds=remaining_seconds,
        clear_cart=(request.query_params.get("cleared") == "1"),
        active_nav="orders",
    )
    return render(request, "order_detail.html", ctx)


@router.post("/orders/{code}/mark-paid")
def order_mark_paid(
    code: str,
    request: Request,
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
):
    verify_csrf(request, csrf_token)
    if not user:
        return RedirectResponse(f"/auth?next=/orders/{quote(code)}", status_code=303)

    order = _get_user_order(db, code, user)
    if order.status == "completed":
        return RedirectResponse(f"/orders/{code}", status_code=303)
    if order.status in ("cancelled", "expired"):
        return RedirectResponse(f"/orders/{code}?err=" + quote("این سفارش منقضی یا لغو شده است. برای ادامه زمان را تمدید کنید."), status_code=303)

    order.status = "awaiting_verification"
    order.submitted_at = utcnow()
    db.commit()

    send_telegram_notice(
        db,
        f"⏳ مشتری اعلام پرداخت کرد!\nکد سفارش: {order.code}\nمشتری: {order.user.name}\nمبلغ مورد انتظار: {order.payable_amount:,} تومان",
    )
    return RedirectResponse(f"/orders/{code}?msg=" + quote("اعلام پرداخت ثبت شد. سیستم در حال انتظار برای تایید پیامک بانکی است..."), status_code=303)


@router.post("/orders/{code}/receipt")
async def order_upload_receipt(
    code: str,
    request: Request,
    receipt: Optional[UploadFile] = File(None),
    payer_card_last4: str = Form(""),
    tracking_code: str = Form(""),
    customer_note: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
):
    verify_csrf(request, csrf_token)
    if not user:
        return RedirectResponse(f"/auth?next=/orders/{quote(code)}", status_code=303)

    order = _get_user_order(db, code, user)
    if order.status == "completed":
        return RedirectResponse(f"/orders/{code}", status_code=303)

    last4 = re.sub(r"\D+", "", to_english_digits(payer_card_last4))[-4:]
    if receipt and receipt.filename:
        try:
            saved_name = await save_receipt(receipt)
            order.receipt_image = saved_name
        except HTTPException as exc:
            return RedirectResponse(f"/orders/{code}?err=" + quote(str(exc.detail)), status_code=303)

    if last4:
        order.payer_card_last4 = last4
    if tracking_code.strip():
        order.tracking_code = to_english_digits(tracking_code.strip())[:64]
    if customer_note.strip():
        order.customer_note = customer_note.strip()[:400]

    if order.status in ("pending_payment", "rejected"):
        order.status = "awaiting_verification"
        order.submitted_at = order.submitted_at or utcnow()

    db.commit()
    send_telegram_notice(
        db,
        f"🧾 فیش واریزی برای سفارش {order.code} آپلود شد!\nمشتری: {order.user.name}\nمبلغ: {order.payable_amount:,} تومان\n۴ رقم آخر: {order.payer_card_last4 or '—'}\nکد پیگیری: {order.tracking_code or '—'}",
    )
    return RedirectResponse(f"/orders/{code}?msg=" + quote("فیش و اطلاعات پیگیری با موفقیت ثبت شد."), status_code=303)


@router.post("/orders/{code}/extend")
def order_extend(
    code: str,
    request: Request,
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
):
    verify_csrf(request, csrf_token)
    if not user:
        return RedirectResponse(f"/auth?next=/orders/{quote(code)}", status_code=303)
    order = _get_user_order(db, code, user)
    if order.status != "expired":
        return RedirectResponse(f"/orders/{code}", status_code=303)
    try:
        extend_expired_order(db, order)
        db.commit()
    except CheckoutError as exc:
        db.rollback()
        return RedirectResponse(f"/orders/{code}?err=" + quote(str(exc)), status_code=303)
    return RedirectResponse(f"/orders/{code}?msg=" + quote("مهلت پرداخت تمدید و مبلغ یکتای جدید رزرو شد."), status_code=303)


@router.post("/orders/{code}/cancel")
def order_cancel(
    code: str,
    request: Request,
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
):
    verify_csrf(request, csrf_token)
    if not user:
        return RedirectResponse(f"/auth?next=/orders/{quote(code)}", status_code=303)
    order = _get_user_order(db, code, user)
    if order.status in ("pending_payment", "awaiting_verification"):
        cancel_order(db, order)
        db.commit()
    return RedirectResponse(f"/orders/{code}?msg=" + quote("سفارش لغو شد."), status_code=303)


@router.get("/api/orders/{code}/status")
def order_status_api(code: str, db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    if not user:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    order = db.query(Order).filter(Order.code == code).first()
    if not order or (order.user_id != user.id and not user.is_admin):
        return JSONResponse({"error": "not_found"}, status_code=404)

    remaining = 0
    if order.status == "pending_payment" and order.expires_at:
        remaining = max(0, int((order.expires_at - utcnow()).total_seconds()))
        if remaining == 0:
            release_expired_reservations(db)
            db.commit()
            db.refresh(order)

    return JSONResponse({
        "code": order.code,
        "status": order.status,
        "status_label": status_label(order.status),
        "status_badge": status_badge(order.status),
        "verified_by": order.verified_by,
        "rejection_reason": order.rejection_reason,
        "remaining_seconds": remaining,
    })
