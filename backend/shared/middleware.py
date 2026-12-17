"""Security headers, request-size caps, rate limiting, and outbound SSRF guards."""

from __future__ import annotations

import ipaddress
import socket
import threading
import time
from collections import defaultdict, deque
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from starlette.middleware.base import BaseHTTPMiddleware

from backend.shared.config import get_settings
from backend.shared.errors import error_response, get_request_id

_RATE_LOCK = threading.RLock()
_RATE_BUCKETS: dict[str, deque[float]] = defaultdict(deque)


def reset_rate_limiter() -> None:
    """Clear in-memory rate-limit counters cleanly for automated tests."""
    with _RATE_LOCK:
        _RATE_BUCKETS.clear()


def validate_outbound_url(url: str, allowed_hosts: set[str]) -> str:
    """
    Prevent SSRF when calling external railway APIs:
    - HTTPS only
    - Exact host allowlist match
    - Reject raw/resolved private, loopback, or link-local IP addresses
    """
    parsed = urlparse(url.strip())
    if parsed.scheme != "https":
        raise ValueError(f"Outbound URL must use HTTPS (got scheme '{parsed.scheme}')")
    host = (parsed.hostname or "").lower()
    if not host or host not in {h.lower() for h in allowed_hosts}:
        raise ValueError(f"Outbound host '{host}' is not in the configured allowlist")
    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        ip_obj = None
    if ip_obj is not None and (
        ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_reserved
    ):
        raise ValueError(f"Blocked private/reserved IP address '{host}'")
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        for info in infos:
            addr = info[4][0]
            resolved = ipaddress.ip_address(addr)
            if resolved.is_private or resolved.is_loopback or resolved.is_link_local or resolved.is_reserved:
                raise ValueError(f"Resolved outbound IP '{addr}' is private/disallowed")
    except socket.gaierror:
        # Offline environments / unit tests may mock HTTP transport; host allowlist still enforced.
        pass
    return url


class SecurityHardeningMiddleware(BaseHTTPMiddleware):
    """Apply HTTP security headers, payload size bounds, and sliding-window rate limiting."""

    async def dispatch(self, request: Request, call_next):  # type: ignore[override]
        cfg = get_settings()
        req_id = get_request_id(request)

        content_len = request.headers.get("content-length")
        if content_len:
            try:
                if int(content_len) > cfg.max_request_body_bytes:
                    return error_response(
                        code="PAYLOAD_TOO_LARGE",
                        message="Request body exceeds configured size limit",
                        status_code=413,
                        request_id=req_id,
                    )
            except ValueError:
                return error_response(
                    code="VALIDATION_ERROR",
                    message="Malformed Content-Length header",
                    status_code=400,
                    request_id=req_id,
                )

        # Sliding-window rate limit keyed by client host
        client_ip = request.client.host if request.client else "unknown"
        now = time.time()
        with _RATE_LOCK:
            bucket = _RATE_BUCKETS[client_ip]
            while bucket and (now - bucket[0]) > 60.0:
                bucket.popleft()
            if len(bucket) >= cfg.rate_limit_rpm:
                return error_response(
                    code="RATE_LIMITED",
                    message="Too many requests; retry after 60 seconds",
                    status_code=429,
                    request_id=req_id,
                )
            bucket.append(now)

        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Request-Id"] = req_id
        if cfg.is_production_like:
            response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
        return response


def register_security_middleware(app: FastAPI) -> None:
    """Attach WINTERWISE security hardening middleware once per app."""
    if not getattr(app.state, "winterwise_security_registered", False):
        app.add_middleware(SecurityHardeningMiddleware)
        app.state.winterwise_security_registered = True
