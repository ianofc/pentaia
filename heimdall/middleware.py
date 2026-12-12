from __future__ import annotations

import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from .audit import AuditLogger, SecurityEvent
from .config import HeimdallSettings
from .network import extract_client_ip
from .rate_limit import SlidingWindowRateLimiter
from .threats import ThreatDetector, ThreatVerdict

_LOOPBACK_ALIASES = {"testclient", "localhost"}


class HeimdallMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, settings: HeimdallSettings):
        super().__init__(app)
        self.settings = settings
        self.detector = ThreatDetector.from_cidrs(settings.blocked_networks)
        self.limiter = SlidingWindowRateLimiter(
            requests=settings.rate_limit.requests,
            window_seconds=settings.rate_limit.window_seconds,
        )
        self.audit = AuditLogger(settings.sensitive_fields)

    @staticmethod
    def _attach_chronos_headers(
        response: Response,
        correlation_id: str,
        start_time: float,
    ) -> Response:
        elapsed_ms = (time.perf_counter() - start_time) * 1000.0
        response.headers["X-Correlation-ID"] = correlation_id
        response.headers["X-Process-Time-Ms"] = f"{elapsed_ms:.2f}"
        return response

    def _evaluate_client_ip(self, client_ip: str) -> tuple[str, ThreatVerdict]:
        normalized_ip = "127.0.0.1" if client_ip.lower() in _LOOPBACK_ALIASES else client_ip
        try:
            verdict = self.detector.evaluate_ip(normalized_ip)
        except ValueError:
            return normalized_ip, ThreatVerdict(False, "IP de origem inválido")
        return normalized_ip, verdict

    async def dispatch(self, request: Request, call_next):
        start_time = time.perf_counter()
        incoming_correlation_id = request.headers.get("x-correlation-id", "").strip()
        correlation_id = incoming_correlation_id or uuid.uuid4().hex
        request.state.correlation_id = correlation_id

        client_ip = extract_client_ip(
            headers={k.lower(): v for k, v in request.headers.items()},
            remote_addr=request.client.host if request.client else "0.0.0.0",
            trusted_proxies=self.settings.trusted_proxies,
        )

        client_ip, verdict = self._evaluate_client_ip(client_ip)
        if not verdict.allowed:
            self.audit.log(
                SecurityEvent(
                    event_type="blocked_request",
                    actor_id=None,
                    source_ip=client_ip,
                    outcome="blocked",
                    details={
                        "path": request.url.path,
                        "reason": verdict.reason,
                        "correlation_id": correlation_id,
                    },
                )
            )
            response = JSONResponse({"detail": verdict.reason}, status_code=403)
            return self._attach_chronos_headers(response, correlation_id, start_time)

        limit_key = f"{client_ip}:{request.url.path}"
        limit_result = self.limiter.check(limit_key)
        if not limit_result.allowed:
            response = JSONResponse(
                {
                    "detail": "Muitas requisições",
                    "reset_seconds": limit_result.reset_seconds,
                },
                status_code=429,
            )
            return self._attach_chronos_headers(response, correlation_id, start_time)

        response = await call_next(request)
        response.headers["X-RateLimit-Remaining"] = str(limit_result.remaining)
        return self._attach_chronos_headers(response, correlation_id, start_time)
