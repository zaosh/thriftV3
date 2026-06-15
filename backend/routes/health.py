"""
/health — per-dependency status endpoint (Phase 7).

Each component returns its own status string. The aggregate `status` is:
  - "ok"        if every component is "ok"
  - "degraded"  if any optional component is down (printer, cv_api, worker)
  - "error"     if a hard dependency is down (db, redis)

Returning a per-component map (rather than binary up/down) lets oncall see
exactly what is failing without grepping logs. HTTP code:
  - 200 when status is "ok" or "degraded"
  - 503 when status is "error"
"""
import asyncio
import socket
from typing import Dict

from fastapi import APIRouter, Request, Response

from config import settings
from database import check_db_connection
from services.queue_worker import WORKER_HEARTBEAT_KEY

router = APIRouter()


async def _check_db() -> str:
    try:
        return "ok" if await check_db_connection() else "error"
    except Exception:
        return "error"


async def _check_redis(redis_client) -> str:
    try:
        if redis_client is None:
            return "error"
        await redis_client.ping()
        return "ok"
    except Exception:
        return "error"


async def _check_worker(redis_client) -> str:
    """Worker writes WORKER_HEARTBEAT_KEY with a 90s TTL. Missing key = no worker."""
    try:
        if redis_client is None:
            return "error"
        v = await redis_client.get(WORKER_HEARTBEAT_KEY)
        return "ok" if v else "error"
    except Exception:
        return "error"


async def _check_printer() -> str:
    """TCP connect with short timeout. Printer is optional — degraded, not error."""
    def _connect():
        try:
            with socket.create_connection(
                (settings.PRINTER_HOST, settings.PRINTER_PORT),
                timeout=min(settings.PRINTER_TIMEOUT, 2.0),
            ):
                return True
        except OSError:
            return False

    try:
        ok = await asyncio.get_event_loop().run_in_executor(None, _connect)
        return "ok" if ok else "error"
    except Exception:
        return "error"


def _check_cv_api() -> str:
    """CV is optional — presence of an API key is the cheap readiness signal."""
    return "ok" if settings.OPENAI_API_KEY else "error"


HARD_DEPENDENCIES = ("db", "redis")
OPTIONAL_DEPENDENCIES = ("printer", "cv_api", "worker")


@router.get("/health")
async def health_check(request: Request, response: Response) -> Dict[str, str]:
    redis_client = getattr(request.app.state, "redis", None)

    db_status, redis_status, worker_status, printer_status = await asyncio.gather(
        _check_db(),
        _check_redis(redis_client),
        _check_worker(redis_client),
        _check_printer(),
    )
    cv_status = _check_cv_api()

    components = {
        "db": db_status,
        "redis": redis_status,
        "printer": printer_status,
        "cv_api": cv_status,
        "worker": worker_status,
    }

    if any(components[k] != "ok" for k in HARD_DEPENDENCIES):
        agg = "error"
        response.status_code = 503
    elif any(components[k] != "ok" for k in OPTIONAL_DEPENDENCIES):
        agg = "degraded"
    else:
        agg = "ok"

    return {"status": agg, **components}
