"""Health and readiness endpoints."""

from fastapi import APIRouter, Depends

from app.dependencies import AppServices, get_services

router = APIRouter(tags=["health"])


@router.get("/healthz")
def healthz(services: AppServices = Depends(get_services)) -> dict[str, str]:
    """Liveness and service diagnostics endpoint for Cloud Run."""
    return {
        "status": "ok",
        "service": "lost-found-detective",
        "storage": services.store.backend_name,
        "gemini_mode": "live" if services.gemini.is_live else "fallback",
        "model": services.settings.gemini_model,
    }
