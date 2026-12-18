"""Order lifecycle, coupon validation, unique-amount allocation, and SMS matching."""

import random
import secrets
from datetime import timedelta
from typing import Optional

from sqlalchemy import and_, func, or_, text
from sqlalchemy.orm import Session

from app.models import (
    BankCard,
    Coupon,
    LicenseKey,
    Order,
    OrderItem,
    Product,
    ProductVariant,
    SmsLog,
    User,
    utcnow,
)
from app.security import sha256_hex
from app.services.settings_svc import get_setting, get_setting_int
from app.services.sms_parser import parse_bank_sms, sender_is_allowed


class CheckoutError(Exception):
    pass


def release_expired_reservations(db: Session) -> None:
    """Release expired pending_payment orders and expired license key reservations."""
    now = utcnow()
    # Release license keys whose reservation expired and order is not awaiting_verification/completed
    expired_keys = (
        db.query(LicenseKey)
        .filter(
            LicenseKey.status == "reserved",
            LicenseKey.reserved_until.isnot(None),
            LicenseKey.reserved_until < now,
        )
        .all()
    )
    for lk in expired_keys:
        if lk.order_item and lk.order_item.order and lk.order_item.order.status in ("completed", "awaiting_verification"):
            continue
        lk.status = "available"
        lk.order_item_id = None
        lk.reserved_until = None

    # Mark expired pending_payment orders (do NOT expire awaiting_verification so admin/SMS can still confirm)
    expired_orders = (
        db.query(Order)
        .filter(
            Order.status == "pending_payment",
            Order.expires_at.isnot(None),
            Order.expires_at < now,
        )
        .all()
    )
    for order in expired_orders:
        order.status = "expired"
        for item in order.items:
            for lk in item.licenses:
                if lk.status == "reserved":
                    lk.status = "available"
                    lk.order_item_id = None
                    lk.reserved_until = None
    db.flush()


def available_license_count(db: Session, product_id: int, variant_id: Optional[int] = None) -> int:
    q = db.query(func.count(LicenseKey.id)).filter(
        LicenseKey.product_id == product_id,
        LicenseKey.status == "available",
    )
    if variant_id is not None:
        q = q.filter(LicenseKey.variant_id == variant_id)
    else:
        q = q.filter(LicenseKey.variant_id.is_(None))
    return int(q.scalar() or 0)


def is_product_in_stock(db: Session, product: Product, variant: Optional[ProductVariant] = None, qty: int = 1) -> bool:
    if product.product_type not in ("license", "hybrid"):
        return True
    if variant is not None:
        return available_license_count(db, product.id, variant.id) >= qty
    active_variants = [v for v in product.variants if v.is_active]
    if active_variants:
        return any(available_license_count(db, product.id, v.id) >= qty for v in active_variants)
    return available_license_count(db, product.id, None) >= qty


def validate_coupon(db: Session, code: str, user_id: Optional[int], subtotal: int) -> tuple[Optional[Coupon], int, str]:
    """Returns (coupon, discount_amount, error_message)."""
    cleaned = (code or "").strip().upper()
    if not cleaned:
        return None, 0, ""
    coupon = db.query(Coupon).filter(func.upper(Coupon.code) == cleaned).first()
    if not coupon or not coupon.is_active:
        return None, 0, "کد تخفیف معتبر نیست یا غیرفعال شده است."
    now = utcnow()
    if coupon.starts_at and now < coupon.starts_at:
        return None, 0, "زمان استفاده از این کد تخفیف هنوز شروع نشده است."
    if coupon.expires_at and now > coupon.expires_at:
        return None, 0, "مهلت استفاده از این کد تخفیف به پایان رسیده است."
    if coupon.max_uses > 0 and coupon.used_count >= coupon.max_uses:
        return None, 0, "ظرفیت استفاده از این کد تخفیف تکمیل شده است."
    if coupon.min_order_amount > 0 and subtotal < coupon.min_order_amount:
        return None, 0, f"حداقل مبلغ سفارش برای این کد {coupon.min_order_amount:,} تومان است."
    if user_id and coupon.max_uses_per_user > 0:
        user_uses = (
            db.query(func.count(Order.id))
            .filter(
                Order.user_id == user_id,
                Order.coupon_id == coupon.id,
                Order.status.in_(("pending_payment", "awaiting_verification", "completed")),
            )
            .scalar()
            or 0
        )
        if user_uses >= coupon.max_uses_per_user:
            return None, 0, "شما قبلاً از این کد تخفیف استفاده کرده‌اید."

    if coupon.discount_type == "percent":
        discount = (subtotal * min(max(coupon.value, 0), 100)) // 100
        if coupon.max_discount is not None and coupon.max_discount > 0:
            discount = min(discount, coupon.max_discount)
    else:
        discount = max(coupon.value, 0)

    discount = min(discount, subtotal)
    return coupon, int(discount), ""


def _allocate_unique_offset(db: Session, base_amount: int) -> int:
    min_off = max(1, get_setting_int(db, "unique_offset_min", 1))
    max_off = max(min_off, get_setting_int(db, "unique_offset_max", 499))
    grace_minutes = max(10, get_setting_int(db, "payment_grace_minutes", 60))
    now = utcnow()
    grace_cutoff = now - timedelta(minutes=grace_minutes)

    active_amounts = {
        row[0]
        for row in db.query(Order.payable_amount)
        .filter(
            or_(
                and_(Order.status == "pending_payment", or_(Order.expires_at.is_(None), Order.expires_at >= now)),
                and_(Order.status == "awaiting_verification", Order.created_at >= grace_cutoff),
            ),
            Order.payable_amount >= base_amount + min_off,
            Order.payable_amount <= base_amount + max_off + 200,
        )
        .all()
    }

    candidates = [off for off in range(min_off, max_off + 1) if (base_amount + off) not in active_amounts]
    if candidates:
        return random.choice(candidates)

    # Expand search if busy
    for off in range(max_off + 1, max_off + 5000):
        if (base_amount + off) not in active_amounts:
            return off
    raise CheckoutError("در حال حاضر امکان رزرو مبلغ یکتا وجود ندارد. لطفاً چند لحظه بعد تلاش کنید.")


def _generate_order_code(db: Session) -> str:
    for _ in range(20):
        code = f"SB-{secrets.randbelow(900000) + 100000}"
        if not db.query(Order.id).filter(Order.code == code).first():
            return code
    return f"SB-{secrets.token_hex(4).upper()}"


def _select_active_card(db: Session) -> Optional[BankCard]:
    cards = (
        db.query(BankCard)
        .filter(BankCard.is_active.is_(True))
        .order_by(BankCard.sort_order.asc(), BankCard.id.asc())
        .all()
    )
    return cards[0] if cards else None


def create_order_from_cart(
    db: Session,
    user: User,
    cart_items: list[dict],
    coupon_code: str = "",
    customer_note: str = "",
) -> Order:
    """Atomically creates an order, validates stock/coupon, reserves licenses & unique amount."""
    if not cart_items:
        raise CheckoutError("سبد خرید شما خالی است.")

    # Use BEGIN IMMEDIATE on SQLite for atomic unique amount & license reservation
    if db.bind and db.bind.dialect.name == "sqlite" and not db.in_transaction():
        db.execute(text("BEGIN IMMEDIATE"))

    release_expired_reservations(db)

    resolved: list[tuple[Product, Optional[ProductVariant], int, int]] = []
    subtotal = 0

    for entry in cart_items:
        pid = int(entry.get("product_id", 0))
        vid = entry.get("variant_id")
        vid = int(vid) if vid not in (None, "", 0, "0") else None
        qty = max(1, min(int(entry.get("quantity", 1)), 20))

        product = db.get(Product, pid)
        if not product or not product.is_active:
            raise CheckoutError("یکی از محصولات سبد خرید دیگر در دسترس نیست.")

        variant: Optional[ProductVariant] = None
        if vid is not None:
            variant = db.get(ProductVariant, vid)
            if not variant or variant.product_id != product.id or not variant.is_active:
                raise CheckoutError(f"تنوع انتخاب‌شده برای «{product.title}» معتبر نیست.")
            unit_price = variant.effective_price
        else:
            active_variants = [v for v in product.variants if v.is_active]
            if active_variants:
                variant = active_variants[0]
                unit_price = variant.effective_price
            else:
                unit_price = product.effective_price

        if product.product_type in ("license", "hybrid"):
            avail = available_license_count(db, product.id, variant.id if variant else None)
            if avail < qty:
                raise CheckoutError(f"موجودی لایسنس برای «{product.title}» کافی نیست (موجود: {avail}).")
        else:
            # Non-license digital files/links don't need qty > 1
            qty = 1

        resolved.append((product, variant, qty, unit_price))
        subtotal += unit_price * qty

    coupon, discount_amount, coupon_err = validate_coupon(db, coupon_code, user.id, subtotal)
    if coupon_code.strip() and coupon_err:
        raise CheckoutError(coupon_err)

    total_amount = max(0, subtotal - discount_amount)
    expire_minutes = max(5, get_setting_int(db, "payment_expire_minutes", 20))
    now = utcnow()

    if total_amount == 0:
        card = None
        offset = 0
        payable = 0
        status = "completed"
        expires_at = None
    else:
        card = _select_active_card(db)
        if not card:
            raise CheckoutError("هنوز شماره کارتی توسط مدیر فروشگاه برای پرداخت ثبت نشده است.")
        offset = _allocate_unique_offset(db, total_amount)
        payable = total_amount + offset
        status = "pending_payment"
        expires_at = now + timedelta(minutes=expire_minutes)

    order = Order(
        code=_generate_order_code(db),
        user_id=user.id,
        status=status,
        subtotal=subtotal,
        discount_amount=discount_amount,
        coupon_id=coupon.id if coupon else None,
        coupon_code=coupon.code if coupon else None,
        total_amount=total_amount,
        unique_offset=offset,
        payable_amount=payable,
        bank_card_id=card.id if card else None,
        card_number_snapshot=card.card_number if card else "",
        card_holder_snapshot=card.holder_name if card else "",
        bank_name_snapshot=card.bank_name if card else "",
        sheba_snapshot=card.sheba if card else "",
        customer_note=(customer_note or "").strip()[:400],
        expires_at=expires_at,
        paid_at=now if total_amount == 0 else None,
        verified_by="free" if total_amount == 0 else None,
    )
    db.add(order)
    db.flush()

    for product, variant, qty, unit_price in resolved:
        oi = OrderItem(
            order_id=order.id,
            product_id=product.id,
            variant_id=variant.id if variant else None,
            title_snapshot=product.title,
            variant_snapshot=variant.name if variant else None,
            product_type=product.product_type,
            unit_price=unit_price,
            quantity=qty,
            line_total=unit_price * qty,
        )
        db.add(oi)
        db.flush()

        if product.product_type in ("license", "hybrid"):
            keys_q = db.query(LicenseKey).filter(
                LicenseKey.product_id == product.id,
                LicenseKey.status == "available",
            )
            if variant is not None:
                keys_q = keys_q.filter(LicenseKey.variant_id == variant.id)
            else:
                keys_q = keys_q.filter(LicenseKey.variant_id.is_(None))
            keys = keys_q.order_by(LicenseKey.id.asc()).limit(qty).all()
            if len(keys) < qty:
                raise CheckoutError(f"موجودی لایسنس برای «{product.title}» کافی نیست.")
            for lk in keys:
                lk.order_item_id = oi.id
                if total_amount == 0:
                    lk.status = "sold"
                    lk.sold_at = now
                    lk.reserved_until = None
                else:
                    lk.status = "reserved"
                    lk.reserved_until = expires_at + timedelta(minutes=10)

        if total_amount == 0:
            product.sales_count += qty

    if coupon:
        coupon.used_count += 1

    db.commit()
    db.refresh(order)
    return order


def approve_order(db: Session, order: Order, verified_by: str = "manual", sms_id: Optional[int] = None) -> tuple[bool, str]:
    if order.status == "completed":
        return True, "این سفارش قبلاً تایید شده است."
    if order.status == "cancelled":
        return False, "سفارش لغوشده قابل تایید نیست."

    now = utcnow()
    # Ensure every license item has enough keys assigned
    for item in order.items:
        if item.product_type in ("license", "hybrid") and item.product_id:
            assigned = [lk for lk in item.licenses if lk.status in ("reserved", "sold")]
            needed = item.quantity - len(assigned)
            if needed > 0:
                extra_q = db.query(LicenseKey).filter(
                    LicenseKey.product_id == item.product_id,
                    LicenseKey.status == "available",
                )
                if item.variant_id is not None:
                    extra_q = extra_q.filter(LicenseKey.variant_id == item.variant_id)
                else:
                    extra_q = extra_q.filter(LicenseKey.variant_id.is_(None))
                extras = extra_q.order_by(LicenseKey.id.asc()).limit(needed).all()
                if len(extras) < needed:
                    return False, f"موجودی لایسنس برای «{item.title_snapshot}» جهت تکمیل سفارش کافی نیست."
                for lk in extras:
                    lk.order_item_id = item.id
                    assigned.append(lk)
            for lk in assigned:
                lk.status = "sold"
                lk.sold_at = now
                lk.reserved_until = None

        if item.product:
            item.product.sales_count += item.quantity

    order.status = "completed"
    order.verified_by = verified_by
    order.paid_at = now
    order.rejection_reason = ""
    if sms_id:
        order.matched_sms_id = sms_id
    db.flush()
    return True, "سفارش با موفقیت تایید و محصولات تحویل داده شدند."


def reject_order(db: Session, order: Order, reason: str = "") -> None:
    if order.status == "completed":
        return
    order.status = "rejected"
    order.rejection_reason = (reason or "تراکنش توسط مدیر تایید نشد.").strip()[:400]
    for item in order.items:
        for lk in item.licenses:
            if lk.status == "reserved":
                lk.status = "available"
                lk.order_item_id = None
                lk.reserved_until = None
    db.flush()


def cancel_order(db: Session, order: Order) -> None:
    if order.status == "completed":
        return
    order.status = "cancelled"
    for item in order.items:
        for lk in item.licenses:
            if lk.status == "reserved":
                lk.status = "available"
                lk.order_item_id = None
                lk.reserved_until = None
    db.flush()


def extend_expired_order(db: Session, order: Order) -> None:
    """Re-activate an expired order with a fresh unique offset and reservation."""
    expire_minutes = max(5, get_setting_int(db, "payment_expire_minutes", 20))
    now = utcnow()
    release_expired_reservations(db)

    offset = _allocate_unique_offset(db, order.total_amount)
    order.unique_offset = offset
    order.payable_amount = order.total_amount + offset
    order.status = "pending_payment"
    order.expires_at = now + timedelta(minutes=expire_minutes)

    for item in order.items:
        if item.product_type in ("license", "hybrid") and item.product_id:
            assigned = [lk for lk in item.licenses if lk.status == "reserved"]
            needed = item.quantity - len(assigned)
            if needed > 0:
                q = db.query(LicenseKey).filter(
                    LicenseKey.product_id == item.product_id,
                    LicenseKey.status == "available",
                )
                if item.variant_id is not None:
                    q = q.filter(LicenseKey.variant_id == item.variant_id)
                else:
                    q = q.filter(LicenseKey.variant_id.is_(None))
                extras = q.order_by(LicenseKey.id.asc()).limit(needed).all()
                if len(extras) < needed:
                    raise CheckoutError(f"موجودی لایسنس برای «{item.title_snapshot}» تمام شده است.")
                for lk in extras:
                    lk.order_item_id = item.id
                    lk.status = "reserved"
                    lk.reserved_until = order.expires_at + timedelta(minutes=10)
    db.flush()


def process_incoming_sms(db: Session, sender: str, body: str) -> tuple[SmsLog, Optional[Order]]:
    """Parses an incoming bank SMS, deduplicates it, logs it, and matches against active orders."""
    default_currency = get_setting(db, "sms_default_currency", "rial")
    whitelist = get_setting(db, "sms_sender_whitelist", "")
    grace_minutes = max(10, get_setting_int(db, "payment_grace_minutes", 60))

    parsed = parse_bank_sms(sender, body, default_currency=default_currency)

    # Deduplication across 12-hour buckets
    now = utcnow()
    bucket = int(now.timestamp() // (60 * 60 * 12))
    dedup_key = sha256_hex(f"{sender.strip().lower()}|{parsed.normalized_text}|{bucket}")

    if db.query(SmsLog.id).filter(SmsLog.dedup_hash == dedup_key).first():
        dup = SmsLog(
            sender=sender[:120],
            body=body[:2000],
            dedup_hash=None,
            direction=parsed.direction,
            parsed_amount_toman=parsed.amount_toman,
            raw_amount=parsed.raw_amount,
            currency=parsed.currency,
            bank_detected=parsed.bank,
            status="duplicate",
            note="پیامک تکراری نادیده گرفته شد",
        )
        db.add(dup)
        db.commit()
        return dup, None

    log = SmsLog(
        sender=sender[:120],
        body=body[:2000],
        dedup_hash=dedup_key,
        direction=parsed.direction,
        parsed_amount_toman=parsed.amount_toman,
        raw_amount=parsed.raw_amount,
        currency=parsed.currency,
        bank_detected=parsed.bank,
        status="unmatched",
        note=parsed.reason,
    )

    if not sender_is_allowed(sender, whitelist):
        log.status = "ignored_sender"
        log.note = "فرستنده در لیست مجاز نیست"
        db.add(log)
        db.commit()
        return log, None

    if parsed.direction != "credit" or not parsed.amount_toman:
        log.status = "ignored_debit" if parsed.direction == "debit" else "unmatched"
        db.add(log)
        db.commit()
        return log, None

    grace_cutoff = now - timedelta(minutes=grace_minutes)

    # Match awaiting_verification first, then pending_payment, most recent first
    candidate = (
        db.query(Order)
        .filter(
            Order.payable_amount == parsed.amount_toman,
            or_(
                and_(Order.status == "awaiting_verification", Order.created_at >= grace_cutoff),
                and_(Order.status == "pending_payment", or_(Order.expires_at.is_(None), Order.expires_at >= grace_cutoff)),
            ),
        )
        .order_by(
            (Order.status == "awaiting_verification").desc(),
            Order.created_at.desc(),
        )
        .first()
    )

    if not candidate:
        log.status = "unmatched"
        log.note = f"سفارش فعالی با مبلغ {parsed.amount_toman:,} تومان یافت نشد"
        db.add(log)
        db.commit()
        return log, None

    db.add(log)
    db.flush()
    ok, msg = approve_order(db, candidate, verified_by="sms", sms_id=log.id)
    if ok:
        log.status = "matched"
        log.matched_order_id = candidate.id
        log.note = f"تایید خودکار سفارش {candidate.code}"
        db.commit()
        return log, candidate
    else:
        log.status = "error"
        log.matched_order_id = candidate.id
        log.note = msg
        db.commit()
        return log, None
