"""Initial database seeding: settings, optional env admin, and Persian demo catalog."""

import json
import secrets
from datetime import timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import ADMIN_IDENTIFIER, ADMIN_NAME, ADMIN_PASSWORD, DIGITAL_FILES_DIR, SEED_DEMO_DATA
from app.models import (
    BankCard,
    Category,
    Coupon,
    LicenseKey,
    Product,
    ProductFile,
    ProductVariant,
    Review,
    User,
    utcnow,
)
from app.security import hash_password, parse_identifier
from app.services.settings_svc import ensure_default_settings


def _ensure_sample_files() -> dict[str, tuple[str, int]]:
    samples = {
        "starter-kit.txt": (
            "SiteBuilder Sample Digital Product\n"
            "==================================\n"
            "سپاس از خرید شما! این یک فایل نمونه جهت تست تحویل آنی و دانلود امن است.\n"
            "شما می‌توانید از پنل مدیریت فایل واقعی محصول (ZIP/PDF/...) را جایگزین کنید.\n"
        ),
        "ui-guide.txt": (
            "راهنمای استفاده از کیت طراحی UI\n"
            "نسخه ۱.۰ — شامل چک‌لیست طراحی ریسپانسیو، پالت رنگ و تایپوگرافی فارسی.\n"
        ),
        "python-ebook.txt": (
            "فصل نمونه: راهنمای کاربردی ساخت اپلیکیشن‌های مدرن با FastAPI\n"
            "۱. معماری تمیز  ۲. امنیت  ۳. استقرار روی لینوکس\n"
        ),
    }
    DIGITAL_FILES_DIR.mkdir(parents=True, exist_ok=True)
    result = {}
    for fname, content in samples.items():
        path = DIGITAL_FILES_DIR / f"demo_{fname}"
        if not path.exists():
            path.write_text(content, encoding="utf-8")
        result[fname] = (path.name, path.stat().st_size)
    return result


def seed_initial_data(db: Session, force_demo: bool = False) -> None:
    ensure_default_settings(db)

    # Create admin from env only if no admin exists yet
    has_admin = db.query(User.id).filter(User.is_admin.is_(True)).first() is not None
    if not has_admin and ADMIN_IDENTIFIER and ADMIN_PASSWORD:
        phone, email = parse_identifier(ADMIN_IDENTIFIER)
        if not phone and not email:
            email = ADMIN_IDENTIFIER.lower()
        admin = User(
            name=ADMIN_NAME,
            phone=phone,
            email=email,
            password_hash=hash_password(ADMIN_PASSWORD),
            is_admin=True,
            is_active=True,
        )
        db.add(admin)
        db.flush()

    if not SEED_DEMO_DATA and not force_demo:
        db.commit()
        return

    # Only seed demo catalog when no categories/products exist
    if db.query(Category.id).first() is not None or db.query(Product.id).first() is not None:
        db.commit()
        return

    # Add a placeholder sample bank card if none exists (clearly marked to replace!)
    if db.query(BankCard.id).first() is None:
        db.add(
            BankCard(
                bank_name="بانک نمونه (ویرایش کنید)",
                holder_name="نام صاحب کارت (از پنل ادمین تغییر دهید)",
                card_number="6037990000000000",
                sheba="IR000170000000000000000000",
                is_active=True,
                sort_order=1,
            )
        )

    categories_data = [
        ("لایسنس و اشتراک", "licenses", "کلیدهای اورجینال نرم‌افزارها و اشتراک‌های پرکاربرد", "key", "#4f46e5", 1),
        ("قالب و کیت طراحی", "ui-kits", "قالب‌های وب، رابط کاربری فیگما و فایل‌های گرافیکی", "palette", "#0ea5e9", 2),
        ("دوره و کتاب الکترونیک", "courses", "آموزش‌های پروژه‌محور و کتاب‌های تخصصی PDF", "book", "#10b981", 3),
        ("ابزار و اسکریپت", "scripts", "سورس‌کدهای آماده، ابزارهای اتوماسیون و افزونه‌ها", "code", "#f59e0b", 4),
    ]
    cats: dict[str, Category] = {}
    for name, slug, desc, icon, color, order in categories_data:
        c = Category(name=name, slug=slug, description=desc, icon=icon, color=color, sort_order=order, is_active=True)
        db.add(c)
        cats[slug] = c
    db.flush()

    sample_files = _ensure_sample_files()

    # Product 1: License with variants (shows instant key delivery!)
    p1 = Product(
        category_id=cats["licenses"].id,
        title="لایسنس اورجینال نرم‌افزار هوشمند Pro",
        slug="pro-software-license",
        short_description="فعال‌سازی رسمی و آنی روی ویندوز و مک به همراه پشتیبانی و آپدیت دائمی در دوره اشتراک.",
        description=(
            "این لایسنس بلافاصله پس از تایید خودکار پیامک بانکی به صورت اختصاصی در پنل کاربری شما نمایش داده می‌شود.\n\n"
            "### چرا این نسخه را انتخاب کنیم؟\n"
            "- فعال‌سازی قانونی بدون نیاز به کرک\n"
            "- تحویل لحظه‌ای ۲۴ ساعته در ۷ روز هفته\n"
            "- قابل استفاده روی دو دستگاه همزمان\n"
            "- ضمانت کامل تا آخرین روز اشتراک"
        ),
        product_type="license",
        delivery_note="پس از دریافت کلید، وارد بخش Settings → Activate در نرم‌افزار شوید و کد را وارد کنید.",
        price=490000,
        sale_price=389000,
        cover_image="/static/img/cover-license.svg",
        features_json=json.dumps([
            "تحویل آنی و خودکار کد لایسنس",
            "گارانتی کامل تا پایان دوره",
            "آپدیت مستقیم از سرور اصلی",
            "سازگار با ویندوز و macOS",
        ], ensure_ascii=False),
        tags="لایسنس,اورجینال,اشتراک,نرم‌افزار",
        is_featured=True,
        sales_count=148,
        views_count=920,
    )
    db.add(p1)
    db.flush()
    v1_1m = ProductVariant(product_id=p1.id, name="اشتراک ۱ ماهه", price=190000, sale_price=149000, sort_order=1)
    v1_3m = ProductVariant(product_id=p1.id, name="اشتراک ۳ ماهه (پرفروش)", price=490000, sale_price=389000, sort_order=2)
    v1_1y = ProductVariant(product_id=p1.id, name="اشتراک ۱ ساله", price=1650000, sale_price=1290000, sort_order=3)
    db.add_all([v1_1m, v1_3m, v1_1y])
    db.flush()
    for v, prefix in ((v1_1m, "PRO1M"), (v1_3m, "PRO3M"), (v1_1y, "PRO1Y")):
        for i in range(1, 6):
            db.add(LicenseKey(product_id=p1.id, variant_id=v.id, key_value=f"{prefix}-{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}-0{i}"))

    # Product 2: File download - UI Kit
    p2 = Product(
        category_id=cats["ui-kits"].id,
        title="کیت طراحی رابط کاربری داشبورد مدیریت فارسی",
        slug="persian-admin-ui-kit",
        short_description="بیش از ۱۲۰ صفحه آماده در Figma با پشتیبانی کامل از حالت شب و روز، Auto Layout و فونت وزیرمتن.",
        description=(
            "اگر می‌خواهید در کمترین زمان یک پنل مدیریت، داشبورد SaaS یا فروشگاه حرفه‌ای طراحی کنید، این کیت تمام نیازهای شما را پوشش می‌دهد.\n\n"
            "### محتویات بسته\n"
            "- بیش از ۱۲۰ صفحه ریسپانسیو دسکتاپ و موبایل\n"
            "- ۵۰۰ کامپوننت استاندارد و قابل شخصی‌سازی\n"
            "- نسخه کامل Light و Dark Mode\n"
            "- فایل راهنمای فارسی و راهنمای سیستم رنگ"
        ),
        product_type="file",
        delivery_note="فایل‌ها آماده دانلود هستند. برای بهترین نتیجه فونت Vazirmatn را نصب کنید.",
        price=650000,
        sale_price=490000,
        cover_image="/static/img/cover-uikit.svg",
        features_json=json.dumps([
            "۱۲۰+ صفحه آماده و راست‌چین",
            "حالت روشن و تاریک کامل",
            "آپدیت‌های رایگان مادام‌العمر",
            "ساختار لایه‌بندی کاملاً تمیز",
        ], ensure_ascii=False),
        tags="فیگما,UI Kit,طراحی سایت,داشبورد",
        is_featured=True,
        sales_count=96,
        views_count=640,
    )
    db.add(p2)
    db.flush()
    stored, size = sample_files["ui-guide.txt"]
    db.add(ProductFile(product_id=p2.id, display_name="Persian-Admin-UI-Kit-Guide.txt", stored_name=stored, file_size=size, version="2.1"))

    # Product 3: Ebook / Course
    p3 = Product(
        category_id=cats["courses"].id,
        title="کتاب جامع ساخت سرویس‌های وب سریع با پایتون",
        slug="python-web-ebook",
        short_description="آموزش عملی و گام‌به‌گام از طراحی معماری و دیتابیس تا امنیت و استقرار روی سرور لینوکس.",
        description=(
            "این کتاب الکترونیک بر اساس تجربه پروژه‌های واقعی نوشته شده و به شما یاد می‌دهد چگونه در چند روز وب‌سایت و API سریع، امن و مقیاس‌پذیر بسازید.\n\n"
            "### سرفصل‌های اصلی\n"
            "- شروع سریع و ساختار استاندارد پروژه\n"
            "- کار با SQLAlchemy 2.0 و SQLite/PostgreSQL\n"
            "- احراز هویت امن، سشن‌ها و مقابله با حملات رایج\n"
            "- راه‌اندازی خودکار روی لینوکس با systemd و Nginx"
        ),
        product_type="file",
        price=280000,
        sale_price=None,
        cover_image="/static/img/cover-ebook.svg",
        features_json=json.dumps([
            "۲۴۰ صفحه مصور با مثال‌های واقعی",
            "شامل سورس‌کد کامل فصل‌ها",
            "فرمت PDF باکیفیت مناسب موبایل و تبلت",
        ], ensure_ascii=False),
        tags="پایتون,FastAPI,کتاب,آموزش",
        is_featured=True,
        sales_count=215,
        views_count=1180,
    )
    db.add(p3)
    db.flush()
    stored, size = sample_files["python-ebook.txt"]
    db.add(ProductFile(product_id=p3.id, display_name="FastAPI-Persian-Guide-Sample.txt", stored_name=stored, file_size=size, version="1.0"))

    # Product 4: Script / Hybrid (File + License)
    p4 = Product(
        category_id=cats["scripts"].id,
        title="پکیج ابزار اتوماسیون و ربات مدیریت تلگرام",
        slug="telegram-automation-pack",
        short_description="مجموعه ۵ اسکریپت آماده و قابل تنظیم برای مدیریت کانال، پشتیبان‌گیری خودکار و ارسال گزارش.",
        description=(
            "مناسب مدیران کانال‌ها و کسب‌وکارهای آنلاین که می‌خواهند کارهای تکراری را کاملاً خودکار کنند.\n\n"
            "### ویژگی‌ها\n"
            "- نصب آسان روی سرور لینوکس\n"
            "- فایل تنظیمات ساده و بدون نیاز به کدنویسی پیچیده\n"
            "- شامل کد فعال‌سازی اختصاصی و فایل راهنمای نصب"
        ),
        product_type="hybrid",
        price=790000,
        sale_price=590000,
        cover_image="/static/img/cover-script.svg",
        features_json=json.dumps([
            "۵ اسکریپت آماده و تست‌شده",
            "شامل فایل پروژه + کلید لایسنس",
            "مصرف منابع بسیار کم",
        ], ensure_ascii=False),
        tags="تلگرام,ربات,اسکریپت,اتوماسیون",
        is_featured=True,
        sales_count=64,
        views_count=510,
    )
    db.add(p4)
    db.flush()
    stored, size = sample_files["starter-kit.txt"]
    db.add(ProductFile(product_id=p4.id, display_name="Telegram-Automation-Pack-Sample.txt", stored_name=stored, file_size=size, version="1.4"))
    for i in range(1, 5):
        db.add(LicenseKey(product_id=p4.id, key_value=f"TG-AUTO-{secrets.token_hex(3).upper()}-0{i}"))

    # Product 5: Secret link / Course access
    p5 = Product(
        category_id=cats["courses"].id,
        title="مینی‌دوره کاربردی سئو و افزایش فروش آنلاین",
        slug="seo-growth-course",
        short_description="دسترسی اختصاصی به ۱۲ ویدیوی کوتاه و چک‌لیست اجرایی برای رشد سریع فروشگاه‌های اینترنتی.",
        description=(
            "بدون حاشیه و کاملاً عملی یاد بگیرید چگونه صفحات محصول خود را برای موتورهای جستجو بهینه کنید و نرخ تبدیل بازدیدکننده به خریدار را افزایش دهید."
        ),
        product_type="link",
        delivery_link="https://example.com/private-course-access-demo",
        delivery_note="لینک بالا نمونه است. از پنل مدیریت می‌توانید لینک واقعی دوره یا کانال خصوصی را قرار دهید.",
        price=350000,
        sale_price=245000,
        cover_image="/static/img/cover-course.svg",
        features_json=json.dumps([
            "۱۲ درس ویدیویی فشرده و عملی",
            "دسترسی دائمی به لینک اختصاصی",
            "چک‌لیست آماده بهینه‌سازی محصول",
        ], ensure_ascii=False),
        tags="سئو,فروش,دیجیتال مارکتینگ,دوره",
        is_featured=False,
        sales_count=83,
        views_count=430,
    )
    db.add(p5)

    # Product 6: Low-price test license (great for testing automated card-to-card!)
    p6 = Product(
        category_id=cats["licenses"].id,
        title="بسته تست خرید و پرداخت خودکار (۱,۰۰۰ تومان)",
        slug="test-digital-item",
        short_description="محصول نمونه با قیمت پایین برای آزمایش پرداخت کارت‌به‌کارت خودکار و پیامک بانکی قبل از شروع فروش.",
        description=(
            "از این محصول می‌توانید برای تست واقعی سیستم مبلغ یکتا (مثلاً ۱,۰۰۲ تومان) و تایید خودکار از طریق پیامک بانکی استفاده کنید.\n\n"
            "پس از اطمینان از عملکرد صحیح، می‌توانید آن را از پنل مدیریت حذف کنید."
        ),
        product_type="license",
        price=1000,
        sale_price=None,
        cover_image="/static/img/cover-test.svg",
        features_json=json.dumps([
            "مناسب تست اتصال پیامک بانکی",
            "تحویل کد لایسنس نمونه پس از تایید",
            "قابل حذف از پنل مدیریت",
        ], ensure_ascii=False),
        tags="تست,نمونه,کارت به کارت",
        is_featured=False,
        sales_count=12,
        views_count=150,
    )
    db.add(p6)
    db.flush()
    for i in range(1, 21):
        db.add(LicenseKey(product_id=p6.id, key_value=f"TEST-OK-{i:04d}"))

    # Sample coupon: WELCOME10 (10% off)
    if db.query(Coupon.id).first() is None:
        db.add(
            Coupon(
                code="WELCOME10",
                discount_type="percent",
                value=10,
                max_discount=200000,
                min_order_amount=50000,
                max_uses=500,
                max_uses_per_user=1,
                expires_at=utcnow() + timedelta(days=365),
                is_active=True,
            )
        )

    db.commit()
