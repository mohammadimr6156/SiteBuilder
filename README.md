<div dir="rtl" align="center">

# SiteBuilder — فروشگاه آنلاین محصولات دیجیتالی

![Version](https://img.shields.io/badge/Version-v1.0-007AFF?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-10B981?style=flat-square)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square)
![FastAPI](https://img.shields.io/badge/FastAPI-RTL%20Persian-009688?style=flat-square)

**یک فروشگاه اینترنتی کامل، سبک، مدرن و خودمیزبان (Self-Hosted) برای فروش محصولات دیجیتالی با پرداخت کارت‌به‌کارت خودکار، تایید هوشمند پیامک بانکی و نصب یک‌خطی روی سرور لینوکس.**

</div>

---

## نصب سریع یک‌خطی روی سرور لینوکس (Ubuntu / Debian)

کافی است دستور زیر را با دسترسی `root` در سرور لینوکسی خود اجرا کنید تا کل وب‌سایت، محیط مجازی پایتون، سرویس `systemd`، دستور مدیریتی `sitebuilder` و (در صورت تمایل) دامنه با گواهی **SSL رایگان Let's Encrypt** به‌صورت خودکار نصب و راه‌اندازی شود:

```bash
bash <(curl -Ls https://raw.githubusercontent.com/mohammadimr6156/SiteBuilder/main/install.sh)
```

پس از نصب، هر زمان دستور زیر را اجرا کنید منوی مدیریتی تعاملی باز می‌شود:

```bash
sitebuilder
```

*(امکانات منو: شروع/توقف/ریستارت، مشاهده لاگ زنده، تغییر پورت، تنظیم دامنه و SSL، ریست رمز ادمین، مشاهده آدرس وب‌هوک پیامک، بکاپ دیتابیس، آپدیت از گیت‌هاب و حذف کامل)*

---

<div dir="rtl">

## امکانات کلیدی

- **طراحی حرفه‌ای و واکنش‌گرا (دسکتاپ + موبایل):** کاملاً راست‌چین با فونت لوکال **Vazirmatn** (بدون وابستگی به CDN خارجی)، پشتیبانی از **حالت روشن و تاریک (Light/Dark Mode)**، کشوی سبد خرید، جستجوی زنده و نوار ناوبری پایین صفحه در موبایل.
- **پشتیبانی از ۴ نوع محصول دیجیتالی:**
  - **فایل دانلودی:** آپلود امن خارج از پوشه عمومی؛ دانلود فقط پس از تایید سفارش و احراز مالکیت.
  - **لایسنس / اکانت / کد فعال‌سازی:** ورود دسته‌جمعی کلیدها، رزرو اتمی هنگام تسویه (جلوگیری از فروش همزمان یک کد) و تحویل آنی.
  - **ترکیبی:** فایل دانلودی + کلید لایسنس.
  - **لینک اختصاصی:** نمایش لینک مخفی و راهنما پس از پرداخت.
- **تنوع محصول (Variants):** مثلاً اشتراک ۱ ماهه، ۳ ماهه و ۱ ساله با قیمت و موجودی مجزا.
- **ورود و ثبت‌نام فوق‌ساده:** فرم یکپارچه با شماره موبایل یا ایمیل (بدون نیاز اجباری به پنل پیامکی پولی).
- **پرداخت کارت‌به‌کارت خودکار با مبلغ یکتا:**
  - اختصاص یک عدد کوچک و یکتا (مثلاً `+۲` تومان برای سفارش `۱,۰۰۰` تومانی ← **`۱,۰۰۲` تومان**) به هر سفارش باز با تایمر شمارش معکوس.
  - صفحه انتظار زنده که به‌محض دریافت پیامک بانکی (یا تایید دستی مدیر)، به‌طور خودکار وضعیت را به «تایید شده» تغییر می‌دهد و فایل‌ها/لایسنس‌ها را آزاد می‌کند.
  - **آپلود فیش واریزی** (تصویر + ۴ رقم آخر کارت + کد پیگیری) روی همان صفحه برای پیگیری دستی.
- **موتور هوشمند تحلیل پیامک بانک‌های ایرانی (`/api/webhooks/sms`):**
  - نرمال‌سازی ارقام فارسی/عربی و تبدیل خودکار **ریال به تومان** (با تفکیک مبلغ واریزی از **مانده/موجودی**).
  - تشخیص دقیق **واریز از برداشت و رمز پویا (OTP)** تا هرگز روی پیامک اشتباه تایید نزند.
  - جلوگیری از تایید تکراری، لیست مجاز سرشماره‌ها، گزارش کامل تمام پیامک‌ها، اتصال دستی پیامک نامطابق به سفارش و **تستر شبیه‌ساز پیامک** در پنل مدیریت.
- **کد تخفیف (کوپن):** درصدی (با سقف تخفیف) یا مبلغ ثابت، حداقل مبلغ سفارش، محدودیت تعداد کل و هر کاربر و تاریخ انقضا.
- **پنل مدیریت کامل (`/admin`):** داشبورد آماری با نمودار فروش ۱۴ روزه، مدیریت محصولات و دسته‌ها، مدیریت سفارش‌ها و تایید/رد با یک کلیک، بانک اطلاعاتی کاربران با **خروجی Excel/CSV (UTF-8 BOM فارسی)**، مدیریت دیدگاه‌ها و پیام‌های پشتیبانی، نوتیفیکیشن اختیاری ربات تلگرام و **دانلود بکاپ یک‌کلیکه دیتابیس (`.db`)**.

---

## راهنمای اتصال پیامک بانکی گوشی اندروید

۱. وارد **پنل مدیریت ← پرداخت و پیامک** شوید و آدرس وب‌هوک و کلید محرمانه خود را کپی کنید.  
۲. یکی از اپلیکیشن‌های فوروارد پیامک اندروید مانند **SMS Forwarder**، **MacroDroid** یا **Tasker** را نصب کنید.  
۳. یک قانون جدید برای پیامک‌های دریافتی از سرشماره بانک خود بسازید و مقصد را روی `HTTP POST` با یکی از دو روش زیر تنظیم کنید:

</div>

**روش ۱ (ارسال کلید در هدر — پیشنهادی):**
```http
POST https://your-domain.com/api/webhooks/sms
Content-Type: application/json
X-Webhook-Secret: YOUR_WEBHOOK_SECRET

{
  "sender": "{from}",
  "message": "{msg}"
}
```

**روش ۲ (ارسال کلید در آدرس URL — مناسب اپلیکیشن‌های ساده‌تر):**
```text
POST https://your-domain.com/api/webhooks/sms?secret=YOUR_WEBHOOK_SECRET
```
*(هر دو فرمت `application/json` و `application/x-www-form-urlencoded` و فیلدهای `text` / `message` / `body` پشتیبانی می‌شوند.)*

---

## اجرای محلی (توسعه و تست)

```bash
git clone https://github.com/mohammadimr6156/SiteBuilder.git
cd SiteBuilder
python -m venv .venv

# Linux / macOS:
source .venv/bin/activate
# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1

pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload
```

سپس مرورگر را روی `http://127.0.0.1:8000` باز کنید. در اولین اجرا (اگر در `.env` ادمین تعریف نکرده باشید)، اولین حسابی که در صفحه `/auth` بسازید به‌صورت خودکار **مدیر فروشگاه (Admin)** می‌شود.

### اجرای تست‌های خودکار

```bash
pytest -v
```

---

## پشته فناوری (Tech Stack)

- **Backend:** Python, FastAPI, Uvicorn, SQLAlchemy 2.0, SQLite (WAL mode)
- **Frontend:** Jinja2 SSR, Custom RTL CSS (Light/Dark), self-hosted Vazirmatn font, Vanilla JS
- **Security:** `bcrypt` password hashing, signed `HttpOnly` session cookies (`itsdangerous`), CSRF tokens, rate limiting, protected download routes, magic-byte image validation, SQLite atomic transactions.

---

## نویسنده و مجوز

- **Author:** Mohammadrasoul Mohammadi (محمدرسول محمدی)
- **GitHub:** [https://github.com/mohammadimr6156](https://github.com/mohammadimr6156)
- **Email:** `mohammadimr6156@gmail.com`
- **License:** [MIT](LICENSE)
