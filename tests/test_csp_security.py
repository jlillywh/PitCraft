"""Automated enforcement tests for strict Content-Security-Policy (Quality Gap #1)."""
from __future__ import annotations

import os
import re

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pitcraft.settings")
django.setup()

from django.test import Client


def _parse_csp(header: str) -> dict[str, list[str]]:
    directives: dict[str, list[str]] = {}
    for part in header.split(";"):
        part = part.strip()
        if not part:
            continue
        tokens = part.split()
        directives[tokens[0].lower()] = tokens[1:]
    return directives


def test_strict_csp_header_on_html_and_api():
    client = Client()
    for path in ("/", "/api/state"):
        resp = client.get(path)
        assert resp.status_code == 200
        assert "Content-Security-Policy" in resp, f"Missing CSP header on {path}"
        csp = _parse_csp(resp["Content-Security-Policy"])
        assert csp.get("default-src") == ["'self'"]
        script_src = csp.get("script-src", [])
        assert "'self'" in script_src
        assert "'unsafe-inline'" not in script_src
        assert "'unsafe-eval'" not in script_src
        assert any(t.startswith("'nonce-") and t.endswith("'") for t in script_src)
        assert csp.get("object-src") == ["'none'"]
        assert csp.get("base-uri") == ["'self'"]
        assert csp.get("frame-ancestors") == ["'none'"]
        assert resp.get("X-Content-Type-Options") == "nosniff"


def test_csp_nonce_rotates_per_request_and_no_unauthenticated_inline_scripts():
    client = Client()
    r1 = client.get("/")
    r2 = client.get("/")
    assert r1.status_code == 200 and r2.status_code == 200

    m1 = re.search(r"'nonce-([^']+)'", r1["Content-Security-Policy"])
    m2 = re.search(r"'nonce-([^']+)'", r2["Content-Security-Policy"])
    assert m1 and m2
    nonce1, nonce2 = m1.group(1), m2.group(1)
    assert len(nonce1) >= 16
    assert nonce1 != nonce2

    html = r1.content.decode("utf-8")
    # Every inline <script> (without src=) must carry the exact response CSP nonce
    for tag in re.findall(r"<script\b[^>]*>", html, flags=re.IGNORECASE):
        if re.search(r"\bsrc\s*=", tag, flags=re.IGNORECASE):
            continue
        assert f'nonce="{nonce1}"' in tag, f"Inline <script> missing matching CSP nonce: {tag}"

    # Zero inline DOM event handlers (onclick=, onchange=, etc.)
    inline_handlers = re.findall(r"\bon[a-z]+\s*=", html, flags=re.IGNORECASE)
    assert inline_handlers == [], f"Forbidden inline event handlers found: {inline_handlers}"
