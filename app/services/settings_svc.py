from sqlalchemy.orm import Session
from app.config import APP_URL, WEBHOOK_SECRET_DEFAULT
from app.models import Setting

DEFAULT_SETTINGS: dict[str, str] = {
    "site_name": "سایت‌بیلدر شاپ",
    "site_tagline": "فروشگاه مدرن محصولات دیجیتالی با تحویل آنی و خودکار",
    "site_description": "خرید آنلاین فایل‌ها، دوره‌ها، قالب‌ها و لایسنس‌های اورجینال با پرداخت کارت‌به‌کارت خودکار و تحویل لحظه‌ای.",
    "site_url": APP_URL,
    "accent_color": "#4f46e5",
    "logo_url": "",
    "hero_badge": "تحویل آنی و ۱۰۰٪ خودکار پس از واریز",
    "hero_title": "بهترین محصولات دیجیتالی، در یک لحظه در دستان شما",
    "hero_subtitle": "از لایسنس‌ها و اشتراک‌های اورجینال تا قالب‌ها، سورس‌کدها و دوره‌های تخصصی — با تایید هوشمند پیامک بانکی و دسترسی فوری به دانلود.",
    "hero_cta_primary": "مشاهده محصولات",
    "hero_cta_secondary": "پیشنهادهای ویژه",
    "promo_title": "پرداخت کارت‌به‌کارت هوشمند بدون نیاز به درگاه بانکی",
    "promo_subtitle": "مبلغ یکتای اختصاصی را واریز کنید تا سیستم از طریق پیامک بانکی ظرف چند ثانیه سفارش شما را تایید و فایل یا لایسنس را آزاد کند.",
    "contact_email": "mohammadimr6156@gmail.com",
    "contact_telegram": "",
    "contact_instagram": "",
    "contact_support_hours": "همه‌روزه از ۹ تا ۲۳",
    "footer_text": "تمامی حقوق این فروشگاه محفوظ است.",
    "enamad_html": "",
    "maintenance_mode": "false",
    "allow_reviews": "true",
    "auto_approve_reviews": "false",
    "payment_expire_minutes": "20",
    "payment_grace_minutes": "60",
    "unique_offset_min": "1",
    "unique_offset_max": "499",
    "sms_webhook_secret": WEBHOOK_SECRET_DEFAULT,
    "sms_default_currency": "rial",
    "sms_sender_whitelist": "",
    "telegram_bot_token": "",
    "telegram_chat_id": "",
    "telegram_enabled": "false",
    "faq_json": '[{"q":"چگونه پس از پرداخت محصول را دریافت می‌کنم؟","a":"به محض واریز دقیق مبلغ یکتا، پیامک بانکی توسط سیستم بررسی و سفارش شما ظرف چند ثانیه تایید می‌شود. لینک دانلود فایل یا کد لایسنس بلافاصله در صفحه سفارش و بخش «دانلودها و لایسنس‌های من» فعال می‌گردد."},{"q":"چرا مبلغ نهایی چند تومان بیشتر از قیمت محصول است؟","a":"برای تشخیص دقیق و خودکار واریز شما از سایر مشتریان بدون نیاز به درگاه بانکی، یک عدد کوچک و یکتا (مثلاً ۲ تا ۵۰ تومان) به صورت موقت به مبلغ اضافه می‌شود. حتماً دقیقاً همان مبلغ را واریز کنید."},{"q":"اگر اشتباهی مبلغ دیگری واریز کردم یا پیامک دیر رسید چه کنم؟","a":"در صفحه انتظار تایید می‌توانید تصویر فیش واریزی و ۴ رقم آخر کارت خود را آپلود کنید تا مدیر فروشگاه به سرعت آن را بررسی و به صورت دستی تایید کند."},{"q":"آیا برای خرید حتماً باید ثبت‌نام کنم؟","a":"ساخت حساب کاربری در کمتر از ۱۰ ثانیه با شماره موبایل یا ایمیل انجام می‌شود تا همیشه به فایل‌های خریداری‌شده و لایسنس‌های خود دسترسی دائمی داشته باشید."}]',
}


def ensure_default_settings(db: Session) -> None:
    existing = {row.key for row in db.query(Setting.key).all()}
    for k, v in DEFAULT_SETTINGS.items():
        if k not in existing:
            db.add(Setting(key=k, value=v))
    db.flush()


def get_all_settings(db: Session) -> dict[str, str]:
    merged = dict(DEFAULT_SETTINGS)
    for row in db.query(Setting).all():
        merged[row.key] = row.value
    return merged


def get_setting(db: Session, key: str, default: str = "") -> str:
    row = db.get(Setting, key)
    if row is not None:
        return row.value
    return DEFAULT_SETTINGS.get(key, default)


def get_setting_int(db: Session, key: str, default: int) -> int:
    try:
        return int(get_setting(db, key, str(default)).strip())
    except (ValueError, TypeError):
        return default


def get_setting_bool(db: Session, key: str, default: bool = False) -> bool:
    val = get_setting(db, key, "true" if default else "false").strip().lower()
    return val in ("1", "true", "yes", "on")


def set_setting(db: Session, key: str, value: str) -> None:
    row = db.get(Setting, key)
    if row is None:
        db.add(Setting(key=key, value=str(value)))
    else:
        row.value = str(value)
    db.flush()
