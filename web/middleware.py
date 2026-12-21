"""Security & reliability response middleware (Quality Gaps #1 & #5 — WEB_APP_STANDARDS.md)."""
from __future__ import annotations

import os
import secrets
import threading
import time
from collections import deque

from django.http import JsonResponse

_RL_LOCK = threading.Lock()
_RL_BUCKETS: dict[tuple[str, str], deque[float]] = {}


def reset_rate_limits() -> None:
    """Clear in-memory rate-limit windows (used by tests and clean restarts)."""
    with _RL_LOCK:
        _RL_BUCKETS.clear()


def _rate_limits_per_min() -> dict[str, int]:
    return {
        "/api/say": int(os.environ.get("PITCRAFT_RL_SAY_PER_MIN", "30")),
        "/api/command": int(os.environ.get("PITCRAFT_RL_CMD_PER_MIN", "180")),
        "/api/tool": int(os.environ.get("PITCRAFT_RL_TOOL_PER_MIN", "240")),
        "/api/dem/upload": int(os.environ.get("PITCRAFT_RL_UPLOAD_PER_MIN", "15")),
    }


class EndpointRateLimitMiddleware:
    """Sliding-window per-client rate limiter for expensive AI, simulation, and upload endpoints."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path
        limits = _rate_limits_per_min()
        limit = limits.get(path)
        if limit is not None and limit > 0 and request.method == "POST":
            ip = (request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip()
                  or request.META.get("REMOTE_ADDR")
                  or "local")
            now = time.monotonic()
            cutoff = now - 60.0
            key = (ip, path)
            with _RL_LOCK:
                dq = _RL_BUCKETS.setdefault(key, deque())
                while dq and dq[0] < cutoff:
                    dq.popleft()
                if len(dq) >= limit:
                    retry_after = max(1, int(60.0 - (now - dq[0])) + 1)
                    resp = JsonResponse(
                        {
                            "ok": False,
                            "error": (
                                f"Rate limit exceeded on {path} ({limit} requests/min). "
                                f"Please wait {retry_after}s and try again."
                            ),
                        },
                        status=429,
                    )
                    resp["Retry-After"] = str(retry_after)
                    return resp
                dq.append(now)
        return self.get_response(request)


class ContentSecurityPolicyMiddleware:
    """Attach a strict per-request nonce Content-Security-Policy to every response."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        nonce = secrets.token_urlsafe(16)
        request.csp_nonce = nonce
        response = self.get_response(request)
        if "Content-Security-Policy" not in response:
            response["Content-Security-Policy"] = (
                "default-src 'self'; "
                f"script-src 'self' 'nonce-{nonce}'; "
                "style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data: blob:; "
                "font-src 'self' data:; "
                "connect-src 'self'; "
                "object-src 'none'; "
                "base-uri 'self'; "
                "frame-ancestors 'none'; "
                "form-action 'self'"
            )
        response.setdefault("X-Content-Type-Options", "nosniff")
        response.setdefault("Referrer-Policy", "same-origin")
        return response
