from typing import Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Product, User, Wishlist
from app.services.payment import validate_coupon
from app.web import get_current_user, resolve_cart_details

router = APIRouter(prefix="/api")


@router.post("/cart/preview")
async def cart_preview(request: Request, db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    items = payload.get("items", []) if isinstance(payload, dict) else []
    coupon_code = str(payload.get("coupon_code", "") or "").strip() if isinstance(payload, dict) else ""

    details = resolve_cart_details(db, items)
    discount = 0
    coupon_error = ""
    coupon_applied = None

    if coupon_code:
        coupon, discount, coupon_error = validate_coupon(db, coupon_code, user.id if user else None, details["subtotal"])
        if coupon and not coupon_error:
            coupon_applied = {
                "code": coupon.code,
                "discount_type": coupon.discount_type,
                "value": coupon.value,
                "discount_amount": discount,
            }

    details["discount"] = discount
    details["total"] = max(0, details["subtotal"] - discount)
    details["coupon"] = coupon_applied
    details["coupon_error"] = coupon_error
    return JSONResponse(details)


@router.post("/wishlist/toggle")
async def wishlist_toggle(request: Request, db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    if not user:
        return JSONResponse({"ok": False, "auth_required": True, "error": "برای افزودن به علاقه‌مندی‌ها وارد شوید."}, status_code=401)
    data = await request.json()
    try:
        pid = int(data.get("product_id", 0))
    except (TypeError, ValueError):
        return JSONResponse({"ok": False, "error": "شناسه نامعتبر است."}, status_code=400)

    product = db.get(Product, pid)
    if not product:
        return JSONResponse({"ok": False, "error": "محصول یافت نشد."}, status_code=404)

    existing = db.query(Wishlist).filter(Wishlist.user_id == user.id, Wishlist.product_id == pid).first()
    if existing:
        db.delete(existing)
        db.commit()
        return JSONResponse({"ok": True, "saved": False})
    db.add(Wishlist(user_id=user.id, product_id=pid))
    db.commit()
    return JSONResponse({"ok": True, "saved": True})
