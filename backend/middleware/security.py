"""
Security middleware — rate limiting, CORS, security headers.
DO NOT MODIFY without explicit instruction.
"""
import logging
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response, JSONResponse

from config import settings

logger = logging.getLogger(__name__)

_RATE_LIMIT_RULES = {
    ("POST", "/auth/login"): ("login", 5, 900),
    ("POST", "/items/capture"): ("capture", 100, 60),
    ("GET", "/analytics/"): ("analytics", 60, 60),
}


class SecurityMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, allowed_origins: list[str], is_production: bool):
        super().__init__(app)
        self.allowed_origins = allowed_origins
        self.is_production = is_production

    async def dispatch(self, request: Request, call_next) -> Response:
        origin = request.headers.get("origin", "")

        # Short-circuit CORS preflight — browsers send OPTIONS before real requests
        if request.method == "OPTIONS":
            response = Response(status_code=200)
            if origin in self.allowed_origins or (not self.is_production and origin):
                response.headers["Access-Control-Allow-Origin"] = origin
                response.headers["Access-Control-Allow-Credentials"] = "true"
                response.headers["Access-Control-Allow-Methods"] = "GET, POST, PATCH, DELETE, OPTIONS"
                response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
                response.headers["Access-Control-Max-Age"] = "600"
            return response

        rate_limit_result = await self._check_rate_limit(request)
        if rate_limit_result is not None:
            return rate_limit_result

        response = await call_next(request)

        if origin in self.allowed_origins or (not self.is_production and origin):
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Credentials"] = "true"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, PATCH, DELETE, OPTIONS"
            response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"

        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"

        return response

    async def _check_rate_limit(self, request: Request) -> Response | None:
        method = request.method
        path = request.url.path
        is_login = method == "POST" and path == "/auth/login"

        # Login rate limiting is disabled for now (ops request). Skip it entirely
        # — including the Redis-down fail-closed branch — so logins never get
        # throttled or 503'd on rate-limit grounds. Re-enable via config.
        if is_login and not settings.LOGIN_RATE_LIMIT_ENABLED:
            return None

        redis_client = getattr(request.app.state, "redis", None)
        if redis_client is None:
            # I-7: login must fail closed — no Redis means no rate limiting possible
            if is_login:
                return JSONResponse(
                    status_code=503,
                    content={"detail": "Service temporarily unavailable"},
                    headers={"Retry-After": "30"},
                )
            return None

        key_prefix = None
        limit = None
        window = None

        # Resolve client IP using headers if proxied (Nginx)
        client_ip = (
            request.headers.get("x-real-ip")
            or request.headers.get("x-forwarded-for")
            or (request.client.host if request.client else "unknown")
        )

        if is_login:
            key_prefix = f"rl:login:{client_ip}"
            limit, window = settings.LOGIN_RATE_LIMIT_ATTEMPTS, settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS
        elif method == "POST" and path == "/items/capture":
            auth = request.headers.get("Authorization", "")
            identifier = auth[-20:] if auth else client_ip
            key_prefix = f"rl:capture:{identifier}"
            limit, window = 100, 60
        elif method == "GET" and path.startswith("/analytics/"):
            auth = request.headers.get("Authorization", "")
            identifier = auth[-20:] if auth else client_ip
            key_prefix = f"rl:analytics:{identifier}"
            limit, window = 60, 60

        if key_prefix is None:
            return None

        try:
            current = await redis_client.incr(key_prefix)
            if current == 1:
                await redis_client.expire(key_prefix, window)
            if current > limit:
                ttl = await redis_client.ttl(key_prefix)
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Too many requests"},
                    headers={"Retry-After": str(max(ttl, 1))},
                )
        except Exception as e:
            # I-7: login must fail closed on any Redis error (no rate-limit = open gate)
            logger.warning("Rate limit check failed: %s", e)
            if is_login:
                return JSONResponse(
                    status_code=503,
                    content={"detail": "Service temporarily unavailable"},
                    headers={"Retry-After": "30"},
                )

        return None
