from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User, utcnow
from app.security import (
    clear_session_cookie,
    client_ip,
    hash_password,
    parse_identifier,
    rate_limiter,
    safe_redirect_path,
    set_session_cookie,
    verify_csrf,
    verify_password,
)
from app.web import base_context, get_current_user, render

router = APIRouter()


@router.get("/auth")
def auth_page(request: Request, next: str = "/account", db: Session = Depends(get_db), user: Optional[User] = Depends(get_current_user)):
    if user:
        return RedirectResponse(safe_redirect_path(next, "/account"), status_code=303)
    return render(
        request,
        "auth.html",
        base_context(request, db, user, next_url=safe_redirect_path(next, "/account"), active_nav="account"),
    )


@router.post("/api/auth/check")
async def auth_check(request: Request, db: Session = Depends(get_db)):
    rate_limiter.check(f"authchk:{client_ip(request)}", 30, 60)
    data = await request.json()
    raw = str(data.get("identifier", "")).strip()
    phone, email = parse_identifier(raw)
    if not phone and not email:
        return JSONResponse({"ok": False, "error": "لطفاً یک شماره موبایل معتبر (09...) یا ایمیل وارد کنید."}, status_code=400)
    user = (
        db.query(User).filter(User.phone == phone).first()
        if phone
        else db.query(User).filter(User.email == email).first()
    )
    return JSONResponse({
        "ok": True,
        "exists": user is not None,
        "normalized": phone or email,
        "kind": "phone" if phone else "email",
    })


@router.post("/auth/login")
def auth_login(
    request: Request,
    identifier: str = Form(""),
    password: str = Form(""),
    remember: str = Form("1"),
    next: str = Form("/account"),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    rate_limiter.check(f"login:{client_ip(request)}", 15, 300)
    dest = safe_redirect_path(next, "/account")

    phone, email = parse_identifier(identifier)
    user: Optional[User] = None
    if phone:
        user = db.query(User).filter(User.phone == phone).first()
    elif email:
        user = db.query(User).filter(User.email == email).first()
    else:
        # Allow fallback for custom admin email/username if configured via env
        cleaned = identifier.strip().lower()
        if cleaned:
            user = db.query(User).filter(User.email == cleaned).first()

    if not user or not verify_password(password, user.password_hash):
        return RedirectResponse(f"/auth?next={quote(dest)}&err=" + quote("اطلاعات ورود یا رمز عبور نادرست است."), status_code=303)
    if not user.is_active:
        return RedirectResponse(f"/auth?next={quote(dest)}&err=" + quote("حساب کاربری شما مسدود شده است."), status_code=303)

    user.last_login_at = utcnow()
    db.commit()

    resp = RedirectResponse(dest if dest != "/account" or not user.is_admin else "/admin", status_code=303)
    set_session_cookie(resp, user.id, remember=(remember == "1"))
    return resp


@router.post("/auth/register")
def auth_register(
    request: Request,
    identifier: str = Form(""),
    name: str = Form(""),
    password: str = Form(""),
    next: str = Form("/account"),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    rate_limiter.check(f"register:{client_ip(request)}", 10, 300)
    dest = safe_redirect_path(next, "/account")

    phone, email = parse_identifier(identifier)
    if not phone and not email:
        return RedirectResponse(f"/auth?next={quote(dest)}&err=" + quote("شماره موبایل یا ایمیل معتبر وارد کنید."), status_code=303)
    if len(name.strip()) < 2:
        return RedirectResponse(f"/auth?next={quote(dest)}&err=" + quote("لطفاً نام خود را وارد کنید (حداقل ۲ حرف)."), status_code=303)
    if len(password) < 6:
        return RedirectResponse(f"/auth?next={quote(dest)}&err=" + quote("رمز عبور باید حداقل ۶ کاراکتر باشد."), status_code=303)

    exists = (
        db.query(User.id).filter(User.phone == phone).first()
        if phone
        else db.query(User.id).filter(User.email == email).first()
    )
    if exists:
        return RedirectResponse(f"/auth?next={quote(dest)}&err=" + quote("این شماره یا ایمیل قبلاً ثبت شده است. لطفاً وارد شوید."), status_code=303)

    # First user created when no admin exists automatically becomes admin (initial setup convenience)
    has_admin = db.query(User.id).filter(User.is_admin.is_(True)).first() is not None
    user = User(
        name=name.strip()[:120],
        phone=phone,
        email=email,
        password_hash=hash_password(password),
        is_admin=(not has_admin),
        is_active=True,
        last_login_at=utcnow(),
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    target = "/admin?msg=" + quote("حساب مدیر فروشگاه با موفقیت ایجاد شد!") if user.is_admin else dest
    resp = RedirectResponse(target, status_code=303)
    set_session_cookie(resp, user.id, remember=True)
    return resp


@router.post("/auth/logout")
@router.get("/auth/logout")
def auth_logout():
    resp = RedirectResponse("/?msg=" + quote("با موفقیت از حساب خود خارج شدید."), status_code=303)
    clear_session_cookie(resp)
    return resp
