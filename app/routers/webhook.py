from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import SmsLog
from app.security import client_ip, constant_time_equals, rate_limiter
from app.services.payment import process_incoming_sms
from app.services.settings_svc import get_setting
from app.services.telegram import send_telegram_notice

router = APIRouter(prefix="/api/webhooks")


def _extract_secret(request: Request, data: dict[str, Any]) -> str:
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    for header in ("X-Webhook-Secret", "X-API-Key", "X-Secret", "X-Token"):
        val = request.headers.get(header)
        if val:
            return val.strip()
    for qk in ("secret", "token", "key"):
        val = request.query_params.get(qk)
        if val:
            return val.strip()
    for bk in ("secret", "token", "key"):
        val = data.get(bk)
        if val:
            return str(val).strip()
    return ""


def _pick_field(data: dict[str, Any], keys: tuple[str, ...]) -> str:
    for k in keys:
        val = data.get(k)
        if val is not None and str(val).strip():
            return str(val).strip()
    return ""


@router.post("/sms")
async def receive_sms_webhook(request: Request, db: Session = Depends(get_db)):
    rate_limiter.check(f"sms_wh:{client_ip(request)}", 90, 60)

    data: dict[str, Any] = {}
    ctype = (request.headers.get("content-type") or "").lower()
    if "application/json" in ctype:
        try:
            parsed = await request.json()
            if isinstance(parsed, dict):
                data = parsed
        except Exception:
            data = {}
    elif "application/x-www-form-urlencoded" in ctype or "multipart/form-data" in ctype:
        try:
            form = await request.form()
            data = {k: str(v) for k, v in form.items()}
        except Exception:
            data = {}
    else:
        raw = (await request.body()).decode("utf-8", errors="replace").strip()
        if raw.startswith("{"):
            import json
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    data = parsed
            except Exception:
                data = {"body": raw}
        else:
            data = {"body": raw}

    expected_secret = get_setting(db, "sms_webhook_secret", "").strip()
    provided_secret = _extract_secret(request, data)
    if not expected_secret or not provided_secret or not constant_time_equals(provided_secret, expected_secret):
        db.add(
            SmsLog(
                sender=_pick_field(data, ("sender", "from", "address", "phone", "number"))[:120] or client_ip(request),
                body="(مسدودشده به دلیل نامعتبر بودن کلید محرمانه)",
                status="auth_failed",
                note="کلید وب‌هوک نامعتبر یا غایب بود",
            )
        )
        db.commit()
        return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)

    sender = _pick_field(data, ("sender", "from", "address", "phone", "number", "in-number", "originator")) or "unknown"
    body = _pick_field(data, ("text", "message", "body", "sms", "content", "msg", "plain"))
    if not body:
        body = request.query_params.get("text", "") or request.query_params.get("message", "")

    if not body.strip():
        return JSONResponse({"ok": False, "error": "empty_message"}, status_code=400)

    log, matched_order = process_incoming_sms(db, sender=sender, body=body)

    if matched_order:
        send_telegram_notice(
            db,
            f"✅ پرداخت خودکار تایید شد!\n"
            f"سفارش: {matched_order.code}\n"
            f"مشتری: {matched_order.user.name if matched_order.user else '—'}\n"
            f"مبلغ: {matched_order.payable_amount:,} تومان\n"
            f"بانک: {log.bank_detected or log.sender}\n"
            f"محصولات به‌صورت آنی تحویل شدند.",
        )
    elif log.status == "unmatched" and log.direction == "credit" and log.parsed_amount_toman:
        send_telegram_notice(
            db,
            f"⚠️ واریزی بانکی بدون سفارش منطبق!\n"
            f"مبلغ: {log.parsed_amount_toman:,} تومان\n"
            f"فرستنده: {log.sender} ({log.bank_detected or 'نامشخص'})\n"
            f"از پنل مدیریت → پرداخت‌ها می‌توانید به صورت دستی به سفارش متصل کنید.",
        )
    elif log.status == "error":
        send_telegram_notice(
            db,
            f"❗ خطا در تکمیل خودکار سفارش\nمبلغ: {log.parsed_amount_toman:,} تومان\nعلت: {log.note}",
        )

    return JSONResponse({
        "ok": True,
        "status": log.status,
        "direction": log.direction,
        "amount_toman": log.parsed_amount_toman,
        "matched_order": matched_order.code if matched_order else None,
        "note": log.note,
    })
