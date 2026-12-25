from fastapi import APIRouter, status
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.deps import DbSession
from app.core.logging import get_logger

router = APIRouter(prefix="/health", tags=["health"])
log = get_logger("app")


@router.get("/live")
async def live() -> dict[str, str]:
    """O processo está de pé (não verifica dependências)."""
    return {"status": "ok"}


@router.get("/ready", response_model=None)
async def ready(session: DbSession) -> dict[str, object] | JSONResponse:
    """O processo consegue atender requisições (banco interno acessível)."""
    try:
        await session.execute(text("SELECT 1"))
    except Exception as exc:
        log.warning("readiness_check_failed", dependency="database", exc_type=type(exc).__name__)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "unavailable", "checks": {"database": "error"}},
        )
    return {"status": "ok", "checks": {"database": "ok"}}
