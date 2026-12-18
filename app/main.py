"""SiteBuilder — FastAPI application entry point."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from app import __version__
from app.config import COOKIE_SECURE, IMAGES_DIR
from app.database import Base, SessionLocal, engine
from app.routers import account, admin, auth, cart, checkout, storefront, webhook
from app.security import CSRF_COOKIE, get_or_create_csrf
from app.services.seed import seed_initial_data
from app.web import base_context, get_current_user, render


class CsrfAndSecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        token = get_or_create_csrf(request)
        response = await call_next(request)
        if request.cookies.get(CSRF_COOKIE) != token:
            response.set_cookie(
                key=CSRF_COOKIE,
                value=token,
                httponly=False,
                samesite="lax",
                secure=COOKIE_SECURE,
                path="/",
                max_age=60 * 60 * 24 * 7,
            )
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_initial_data(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title="SiteBuilder",
    version=__version__,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)

app.add_middleware(CsrfAndSecurityHeadersMiddleware)

STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
IMAGES_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/uploads/images", StaticFiles(directory=str(IMAGES_DIR)), name="uploaded_images")

app.include_router(storefront.router)
app.include_router(auth.router)
app.include_router(cart.router)
app.include_router(checkout.router)
app.include_router(account.router)
app.include_router(webhook.router)
app.include_router(admin.router)


@app.get("/health")
def health():
    return JSONResponse({"status": "ok", "version": __version__})


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    if exc.status_code in (301, 302, 303, 307, 308) and exc.headers and "Location" in exc.headers:
        return RedirectResponse(exc.headers["Location"], status_code=exc.status_code)
    if request.url.path.startswith("/api/"):
        return JSONResponse({"ok": False, "error": exc.detail}, status_code=exc.status_code)
    db = SessionLocal()
    try:
        user = get_current_user(request, db)
        return render(
            request,
            "error.html",
            base_context(request, db, user, status_code=exc.status_code, detail=exc.detail),
            status_code=exc.status_code,
        )
    except Exception:
        return HTMLResponse(f"<h1>{exc.status_code}</h1><p>{exc.detail}</p>", status_code=exc.status_code)
    finally:
        db.close()
