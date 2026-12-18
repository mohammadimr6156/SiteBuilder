import hashlib
import hmac
import re
import secrets
import time
from collections import defaultdict, deque
from typing import Optional
import bcrypt
from fastapi import HTTPException, Request, Response
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from app.config import COOKIE_SECURE, SECRET_KEY

SESSION_COOKIE = "sb_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 30  # 30 days
CSRF_COOKIE = "sb_csrf"

_serializer = URLSafeTimedSerializer(SECRET_KEY, salt="sitebuilder-session-v1")


def hash_password(password: str) -> str:
    raw = password.encode("utf-8")[:72]
    return bcrypt.hashpw(raw, bcrypt.gensalt(rounds=12)).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        raw = password.encode("utf-8")[:72]
        return bcrypt.checkpw(raw, password_hash.encode("utf-8"))
    except Exception:
        return False


def create_session_token(user_id: int) -> str:
    return _serializer.dumps({"uid": int(user_id)})


def read_session_token(token: Optional[str]) -> Optional[int]:
    if not token:
        return None
    try:
        data = _serializer.loads(token, max_age=SESSION_MAX_AGE)
        return int(data["uid"])
    except (BadSignature, SignatureExpired, KeyError, TypeError, ValueError):
        return None


def set_session_cookie(response: Response, user_id: int, remember: bool = True) -> None:
    token = create_session_token(user_id)
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=SESSION_MAX_AGE if remember else None,
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=SESSION_COOKIE, path="/")


def get_or_create_csrf(request: Request) -> str:
    token = getattr(request.state, "csrf_token", None) or request.cookies.get(CSRF_COOKIE)
    if not token or len(token) < 20:
        token = secrets.token_urlsafe(24)
    request.state.csrf_token = token
    return token


def verify_csrf(request: Request, submitted_token: Optional[str]) -> None:
    cookie_token = request.cookies.get(CSRF_COOKIE)
    header_token = request.headers.get("X-CSRF-Token")
    token = submitted_token or header_token
    if not cookie_token or not token or not hmac.compare_digest(cookie_token, token):
        raise HTTPException(status_code=403, detail="توکن امنیتی فرم نامعتبر است. لطفاً صفحه را رفرش کنید.")


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest((a or "").encode("utf-8"), (b or "").encode("utf-8"))


PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def to_english_digits(text: str) -> str:
    return (text or "").translate(PERSIAN_DIGITS)


def normalize_phone(raw: str) -> Optional[str]:
    digits = re.sub(r"\D+", "", to_english_digits(raw))
    if digits.startswith("0098"):
        digits = "0" + digits[4:]
    elif digits.startswith("98") and len(digits) == 12:
        digits = "0" + digits[2:]
    elif digits.startswith("9") and len(digits) == 10:
        digits = "0" + digits
    if re.fullmatch(r"09\d{9}", digits):
        return digits
    return None


def normalize_email(raw: str) -> Optional[str]:
    val = (raw or "").strip().lower()
    if re.fullmatch(r"[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}", val):
        return val
    return None


def parse_identifier(raw: str) -> tuple[Optional[str], Optional[str]]:
    """Returns (phone, email)."""
    cleaned = (raw or "").strip()
    if not cleaned:
        return None, None
    phone = normalize_phone(cleaned)
    if phone:
        return phone, None
    email = normalize_email(cleaned)
    if email:
        return None, email
    return None, None


def slugify(text: str, fallback: str = "item") -> str:
    t = to_english_digits(text or "").strip().lower()
    t = re.sub(r"[\u200c\s_]+", "-", t)
    t = re.sub(r"[^\w\u0600-\u06FF\-]", "", t)
    t = re.sub(r"-{2,}", "-", t).strip("-")
    return t[:180] if t else fallback


def safe_redirect_path(path: Optional[str], default: str = "/") -> str:
    if not path:
        return default
    p = path.strip()
    if p.startswith("/") and not p.startswith("//") and "\\" not in p:
        return p
    return default


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class RateLimiter:
    def __init__(self):
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, limit: int, window_seconds: int) -> None:
        now = time.monotonic()
        bucket = self._hits[key]
        while bucket and now - bucket[0] > window_seconds:
            bucket.popleft()
        if len(bucket) >= limit:
            raise HTTPException(status_code=429, detail="تعداد درخواست‌های شما بیش از حد مجاز است. لطفاً کمی صبر کنید.")
        bucket.append(now)

    def reset(self) -> None:
        self._hits.clear()


rate_limiter = RateLimiter()


def client_ip(request: Request) -> str:
    fwd = request.headers.get("X-Forwarded-For")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"
