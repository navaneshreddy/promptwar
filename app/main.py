"""FastAPI entry point with security headers, strict CORS, error handlers, and static UI."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import Settings, get_settings
from app.dependencies import AppServices
from app.routers import demo, health, items, matches

STATIC_DIR = Path(__file__).resolve().parent / "static"


def _friendly_error_html(status_code: int, title: str, message: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{status_code} - {title} | Lost &amp; Found Detective</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; background:#f8fafc; color:#0f172a; margin:0; padding:2rem; display:grid; place-items:center; min-height:90vh; }}
    main {{ max-width:34rem; background:#ffffff; border:1px solid #cbd5e1; border-radius:12px; padding:2rem; box-shadow:0 4px 16px rgba(15,23,42,.06); }}
    h1 {{ margin-top:0; font-size:1.5rem; color:#1e293b; }}
    a {{ display:inline-block; margin-top:1rem; padding:.6rem 1rem; background:#1d4ed8; color:#fff; text-decoration:none; border-radius:8px; font-weight:600; }}
    a:focus-visible {{ outline:3px solid #f59e0b; outline-offset:2px; }}
  </style>
</head>
<body>
  <main>
    <h1>{status_code} &mdash; {title}</h1>
    <p>{message}</p>
    <a href="/">Return to Lost &amp; Found Detective</a>
  </main>
</body>
</html>"""


def create_app(services: AppServices | None = None) -> FastAPI:
    """Create and configure the FastAPI application."""
    settings: Settings = services.settings if services else get_settings()

    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        docs_url="/api/docs",
        redoc_url=None,
    )
    app.state.services = services or AppServices(settings=settings)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next: Callable):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(self), camera=(), microphone=()"
        return response

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        if not request.url.path.startswith("/api") and "text/html" in request.headers.get("accept", ""):
            return HTMLResponse(
                content=_friendly_error_html(
                    exc.status_code,
                    "Page Unavailable" if exc.status_code == 404 else "Request Error",
                    "The page you requested was not found." if exc.status_code == 404 else str(exc.detail),
                ),
                status_code=exc.status_code,
            )
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(
            {
                "detail": "Input validation failed.",
                "errors": [
                    {"loc": err.get("loc"), "msg": err.get("msg")}
                    for err in exc.errors()
                ],
            },
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        if not request.url.path.startswith("/api") and "text/html" in request.headers.get("accept", ""):
            return HTMLResponse(
                content=_friendly_error_html(
                    500,
                    "Something Went Wrong",
                    "An unexpected error occurred. Please return to the dashboard and try again.",
                ),
                status_code=500,
            )
        return JSONResponse(
            {"detail": "An unexpected server error occurred. Please try again."},
            status_code=500,
        )

    app.include_router(health.router)
    app.include_router(items.router)
    app.include_router(matches.router)
    app.include_router(demo.router)

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def serve_index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    return app


app = create_app()
