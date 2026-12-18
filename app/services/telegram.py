"""Optional Telegram Bot notification sender (best-effort, non-blocking)."""

import httpx
from sqlalchemy.orm import Session
from app.services.settings_svc import get_setting, get_setting_bool


def send_telegram_notice(db: Session, message: str) -> tuple[bool, str]:
    if not get_setting_bool(db, "telegram_enabled", False):
        return False, "غیرفعال"
    token = get_setting(db, "telegram_bot_token", "").strip()
    chat_id = get_setting(db, "telegram_chat_id", "").strip()
    if not token or not chat_id:
        return False, "توکن یا شناسه چت تنظیم نشده است"
    return _send_raw(token, chat_id, message)


def send_telegram_test(token: str, chat_id: str) -> tuple[bool, str]:
    if not token.strip() or not chat_id.strip():
        return False, "لطفاً توکن ربات و شناسه چت را وارد کنید."
    return _send_raw(token.strip(), chat_id.strip(), "✅ اتصال ربات تلگرام به فروشگاه SiteBuilder با موفقیت برقرار شد!")


def _send_raw(token: str, chat_id: str, text: str) -> tuple[bool, str]:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        with httpx.Client(timeout=6.0) as client:
            resp = client.post(url, json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True})
        if resp.status_code == 200:
            return True, "ارسال شد"
        return False, f"خطای تلگرام ({resp.status_code})"
    except Exception as exc:
        return False, f"عدم دسترسی به تلگرام: {exc}"
