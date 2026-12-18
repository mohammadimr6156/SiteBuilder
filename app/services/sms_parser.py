"""Intelligent parser for Iranian bank SMS notifications."""

import re
from dataclasses import dataclass
from typing import Optional

from app.security import to_english_digits

ARABIC_NORM = str.maketrans({
    "ي": "ی",
    "ى": "ی",
    "ئ": "ی",
    "ك": "ک",
    "ة": "ه",
    "ۀ": "ه",
    "أ": "ا",
    "إ": "ا",
    "آ": "آ",
    "\u200c": " ",  # ZWNJ -> space for cleaner matching
    "\u200f": "",
    "\u200e": "",
    "\xa0": " ",
})

BANK_SIGNATURES: list[tuple[str, tuple[str, ...]]] = [
    ("بانک ملت", ("ملت", "mellat", "bankmellat")),
    ("بانک ملی", ("ملی", "melli", "bmi")),
    ("بانک صادرات", ("صادرات", "saderat", "bsi")),
    ("بلوبانک", ("بلوبانک", "بلو", "blubank", "blu")),
    ("بانک سامان", ("سامان", "saman", "sb24")),
    ("بانک پاسارگاد", ("پاسارگاد", "pasargad", "bpi")),
    ("بانک تجارت", ("تجارت", "tejarat")),
    ("بانک سپه", ("سپه", "sepah")),
    ("بانک کشاورزی", ("کشاورزی", "keshavarzi", "bki")),
    ("بانک رفاه", ("رفاه", "refah")),
    ("بانک پارسیان", ("پارسیان", "parsian", "pec")),
    ("بانک آینده", ("آینده", "اینده", "ayandeh", "ba24")),
    ("بانک شهر", ("شهر", "shahr")),
    ("بانک مهر ایران", ("مهر ایران", "qmb", "mehreiran")),
    ("بانک رسالت", ("رسالت", "resalat", "rqbank")),
    ("ویپاد", ("ویپاد", "wepod")),
    ("بانک اقتصاد نوین", ("اقتصاد نوین", "enbank")),
    ("بانک مسکن", ("مسکن", "maskan")),
    ("بانک سینا", ("سینا", "sinabank")),
    ("بانک دی", ("بانک دی", "daybank")),
    ("بانک کارآفرین", ("کارآفرین", "کارافرین", "karafarin")),
    ("پست بانک", ("پست بانک", "postbank")),
    ("بانک گردشگری", ("گردشگری", "tourismbank")),
    ("بانک ایران زمین", ("ایران زمین", "izbank")),
    ("بانک سرمایه", ("سرمایه", "sbank")),
]

OTP_KEYWORDS = (
    "رمز پویا",
    "رمز دوم",
    "رمز یکبار",
    "یکبار مصرف",
    "کد تایید",
    "کد ورود",
    "otp",
    "محرمانه",
    "در اختیار دیگران",
)

CREDIT_PATTERNS = (
    r"واریز",
    r"واريز",
    r"بستانکار",
    r"به\s+حساب[\w\s]{0,20}(?:نشست|اضافه|منظور|واريز|واریز)",
    r"به\s+سپرده[\w\s]{0,20}(?:نشست|اضافه|منظور|واریز)",
    r"به\s+کارت[\w\s]{0,20}(?:نشست|اضافه|منظور|واریز)",
    r"دریافتی",
    r"دریافت\s+وجه",
    r"نشست",
    r"credit",
)

DEBIT_PATTERNS = (
    r"برداشت",
    r"بدهکار",
    r"کسر\s+شد",
    r"کسر\s+گردید",
    r"خرید\s*(?:اینترنتی|کالا|از)?",
    r"پرداخت\s*(?:قبض|شد|موفق|قسط|اینترنتی)",
    r"انتقال\s+از\s+حساب[\w\s]{0,18}(?:انجام|موفق|کسر|برداشت)",
    r"از\s+حساب[\w\s]{0,20}(?:برداشت|کسر|کم)",
    r"از\s+کارت[\w\s]{0,20}(?:برداشت|کسر|کم)",
    r"کارمزد\s*(?:پیامک|ارسال|سالانه|صدور)?",
    r"هزینه\s+پیامک",
    r"debit",
)

# Number with optional comma/Persian thousands separators
NUM_TOKEN = r"(\d{1,3}(?:[,٬٫،]\d{3})+|\d{3,10})"

IGNORE_LINE_KEYWORDS = (
    "مانده",
    "موجودی",
    "موجودي",
    "قابل برداشت",
    "شماره حساب",
    "حساب:",
    "سپرده:",
    "کارت:",
    "کد پیگیری",
    "پیگیری",
    "ارجاع",
    "مرجع",
    "سریال",
    "تلفن",
    "ساعت",
    "تاریخ",
    "balance",
    "rem",
)


@dataclass
class ParsedSms:
    direction: str  # credit | debit | unknown
    amount_toman: Optional[int]
    raw_amount: Optional[int]
    currency: str  # rial | toman | unknown
    bank: str
    reason: str = ""
    normalized_text: str = ""


def normalize_sms_text(text: str) -> str:
    t = to_english_digits(text or "").translate(ARABIC_NORM)
    t = re.sub(r"[ \t]+", " ", t)
    return t.strip()


def detect_bank(sender: str, text: str) -> str:
    haystack = f"{normalize_sms_text(sender)} {text}".lower()
    for name, keys in BANK_SIGNATURES:
        for k in keys:
            if k in haystack:
                return name
    return ""


def _parse_num(token: str) -> Optional[int]:
    has_sep = any(ch in token for ch in ",٬٫،")
    digits = re.sub(r"\D+", "", token)
    if not digits:
        return None
    # Leading zero on unformatted numbers indicates account/card/phone numbers (e.g. 010123)
    if not has_sep and digits.startswith("0"):
        return None
    # Unformatted >= 11 digits is almost certainly an account/card/trace/phone number
    if not has_sep and len(digits) >= 11:
        return None
    # Reject 4-digit Iranian years like 1405 or 1404 if unformatted
    if not has_sep and len(digits) == 4 and digits.startswith(("13", "14", "20")):
        return None
    try:
        val = int(digits)
    except ValueError:
        return None
    if val <= 0:
        return None
    return val


def _detect_currency_near(text: str, start: int, end: int, default_currency: str) -> str:
    window = text[max(0, start - 20):min(len(text), end + 20)].lower()
    if re.search(r"تومان|تومن|toman", window):
        return "toman"
    if re.search(r"ریال|ريال|irr|rial|rls", window):
        return "rial"
    # Fallback to whole text
    low = text.lower()
    if "تومان" in low or "تومن" in low or "toman" in low:
        return "toman"
    if "ریال" in low or "irr" in low or "rial" in low:
        return "rial"
    return "toman" if default_currency == "toman" else "rial"


def _to_toman(raw_amount: int, currency: str) -> int:
    if currency == "rial":
        return raw_amount // 10 if raw_amount >= 10 else 0
    return raw_amount


def _extract_amount(text: str, default_currency: str) -> tuple[Optional[int], str]:
    # 1. Explicit signed plus: "+1,002,000" or "+ 10020"
    m = re.search(rf"(?<!\d)\+\s*{NUM_TOKEN}(?!\d)", text)
    if m:
        val = _parse_num(m.group(1))
        if val:
            return val, _detect_currency_near(text, m.start(), m.end(), default_currency)

    # 2. Explicit labeled credit/deposit amount (prioritize مبلغ over واریز)
    labeled_patterns = [
        rf"مبلغ(?:\s+واریز(?:ی)?)?\s*[:=\-+]?\s*\+?\s*{NUM_TOKEN}(?!\d)",
        rf"{NUM_TOKEN}\s*(?:ریال|تومان|تومن|irr|rial)\s*(?:به\s+(?:حساب|سپرده|کارت)[\w\s]{{0,24}})?(?:واریز|نشست|منظور|اضافه)",
        rf"(?:واریز(?:\s+وجه|\s+پول)?|بستانکار|دریافتی)\s*[:=\-+]?\s*\+?\s*{NUM_TOKEN}(?!\d)",
    ]
    for pat in labeled_patterns:
        for m in re.finditer(pat, text, flags=re.IGNORECASE):
            # Ensure we didn't match right after "مانده" or "موجودی"
            prefix = text[max(0, m.start() - 12):m.start()]
            if "مانده" in prefix or "موجودی" in prefix:
                continue
            val = _parse_num(m.group(1))
            if val:
                return val, _detect_currency_near(text, m.start(), m.end(), default_currency)

    # 3. Line-by-line scan skipping balance/account/date lines
    for line in re.split(r"[\r\n]+", text):
        low = line.strip().lower()
        if not low:
            continue
        if any(kw in low for kw in IGNORE_LINE_KEYWORDS):
            # Still allow if the line explicitly has "واریز" before "مانده"
            if "واریز" in low:
                before_bal = re.split(r"مانده|موجودی", line)[0]
                m = re.search(NUM_TOKEN, before_bal)
                if m:
                    val = _parse_num(m.group(1))
                    if val:
                        return val, _detect_currency_near(before_bal, m.start(), m.end(), default_currency)
            continue
        # Remove dates (1405/09/27) and times (12:34)
        cleaned_line = re.sub(r"\b\d{2,4}[/\-]\d{1,2}[/\-]\d{1,4}\b", " ", line)
        cleaned_line = re.sub(r"\b\d{1,2}:\d{2}(?::\d{2})?\b", " ", cleaned_line)
        m = re.search(rf"{NUM_TOKEN}\s*(?:ریال|تومان|تومن|irr|rial)?", cleaned_line, flags=re.IGNORECASE)
        if m:
            val = _parse_num(m.group(1))
            if val and val >= (1000 if default_currency == "rial" else 100):
                return val, _detect_currency_near(cleaned_line, m.start(), m.end(), default_currency)

    return None, "unknown"


def parse_bank_sms(sender: str, body: str, default_currency: str = "rial") -> ParsedSms:
    norm = normalize_sms_text(body)
    low = norm.lower()
    bank = detect_bank(sender, norm)

    if not norm:
        return ParsedSms("unknown", None, None, "unknown", bank, "متن پیامک خالی است", norm)

    # Ignore OTP / verification SMS immediately
    if any(kw in low for kw in OTP_KEYWORDS):
        return ParsedSms("unknown", None, None, "unknown", bank, "پیامک رمز پویا / کد تایید", norm)

    # Remove "مانده/موجودی" tails before checking "قابل برداشت" so it doesn't trigger debit!
    text_for_dir = re.sub(r"(?:مانده\s*)?قابل\s+برداشت", "", low)

    has_credit = any(re.search(p, text_for_dir) for p in CREDIT_PATTERNS) or bool(
        re.search(rf"(?<!\d)\+\s*{NUM_TOKEN}", norm)
    )
    has_debit = any(re.search(p, text_for_dir) for p in DEBIT_PATTERNS) or bool(
        re.search(rf"(?:^|[\s:])-\s*{NUM_TOKEN}", norm)
    )

    if has_credit and not has_debit:
        direction = "credit"
    elif has_debit and not has_credit:
        direction = "debit"
    elif has_credit and has_debit:
        # Both words present (rare): prefer whichever is NOT just "انتقال از"
        if re.search(r"واریز\s*(?:شد|گردید|وجه|پول|:|\+)|بستانکار|نشست", text_for_dir) and not re.search(
            r"برداشت\s*(?:شد|گردید|:|-)|بدهکار|کسر\s+شد", text_for_dir
        ):
            direction = "credit"
        else:
            direction = "debit"
    else:
        direction = "unknown"

    raw_amount, currency = _extract_amount(norm, default_currency)
    amount_toman = _to_toman(raw_amount, currency) if raw_amount is not None else None

    if direction == "debit":
        return ParsedSms("debit", amount_toman, raw_amount, currency, bank, "تراکنش برداشت/خرید", norm)
    if direction != "credit":
        return ParsedSms("unknown", amount_toman, raw_amount, currency, bank, "نوع تراکنش (واریز) تشخیص داده نشد", norm)
    if amount_toman is None or amount_toman <= 0:
        return ParsedSms("credit", None, raw_amount, currency, bank, "مبلغ معتبر در پیامک یافت نشد", norm)

    return ParsedSms("credit", amount_toman, raw_amount, currency, bank, "واریز معتبر شناسایی شد", norm)


def sender_is_allowed(sender: str, whitelist_raw: str) -> bool:
    entries = [e.strip().lower() for e in re.split(r"[,،\n;]+", whitelist_raw or "") if e.strip()]
    if not entries:
        return True
    s = normalize_sms_text(sender).lower()
    s_digits = re.sub(r"\D+", "", s)
    for e in entries:
        e_norm = normalize_sms_text(e).lower()
        e_digits = re.sub(r"\D+", "", e_norm)
        if e_norm in s:
            return True
        if e_digits and len(e_digits) >= 4 and e_digits in s_digits:
            return True
    return False
