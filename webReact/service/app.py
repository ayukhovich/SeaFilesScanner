"""Flask BFF service: browser auth + proxy to REST core."""
from __future__ import annotations

import hmac
import logging
import secrets
import threading
import time
from functools import wraps
from pathlib import Path

import httpx
from flask import Flask, Response, g, jsonify, request, send_from_directory, stream_with_context

from settings import settings

logger = logging.getLogger(__name__)

_sessions: dict[str, float] = {}
_lock = threading.Lock()


def _expected_credentials() -> tuple[str, str]:
    return (
        settings.rest_api_user or settings.web_ui_user,
        settings.rest_api_password or settings.web_ui_password,
    )


def _tokens_equal(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def _session_ttl() -> int:
    return max(1, int(getattr(settings, "rest_api_session_ttl_minutes", 480) or 480)) * 60


def _issue_token() -> tuple[str, int]:
    token = secrets.token_urlsafe(32)
    ttl = _session_ttl()
    with _lock:
        _sessions[token] = time.monotonic() + ttl
    return token, ttl


def _provided_token() -> str | None:
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    x = request.headers.get("X-API-Token")
    if x:
        return x.strip()
    q = request.args.get("token")
    if q and request.method == "GET":
        return q.strip()
    return None


def _session_valid(token: str | None) -> bool:
    if not token:
        return False
    now = time.monotonic()
    with _lock:
        exp = _sessions.get(token)
        if exp is None:
            return False
        if exp <= now:
            _sessions.pop(token, None)
            return False
        return True


def _revoke(token: str | None) -> None:
    if not token:
        return
    with _lock:
        _sessions.pop(token, None)


def require_browser_auth(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not _session_valid(_provided_token()):
            return jsonify({"error": "unauthorized"}), 401
        return view(*args, **kwargs)
    return wrapper


def create_app() -> Flask:
    app = Flask(__name__)
    app.config["JSON_AS_ASCII"] = False

    upstream_base = (settings.rest_api_url or "http://127.0.0.1:8001").rstrip("/")
    upstream_token = settings.rest_api_token or ""
    timeout = httpx.Timeout(60.0, read=300.0)

    @app.before_request
    def log_request_from_react():
        g.request_started_at = time.perf_counter()
        args = []
        for key in request.args.keys():
            values = request.args.getlist(key)
            for value in values:
                if key.lower() == "token":
                    args.append(f"{key}=<redacted>")
                else:
                    text = str(value)
                    if len(text) > 80:
                        text = text[:80] + "..."
                    args.append(f"{key}={text}")
        qs = "&".join(args)
        if len(qs) > 300:
            qs = qs[:300] + "..."
        logger.info(
            "REACT -> BFF %s %s%s from=%s ua=%s",
            request.method,
            request.path,
            f"?{qs}" if qs else "",
            request.headers.get("X-Forwarded-For", request.remote_addr),
            (request.headers.get("User-Agent") or "")[:120],
        )

    @app.after_request
    def finalize_response(resp):
        # Dev-friendly CORS; tighten in production as needed.
        origin = request.headers.get("Origin", "*")
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers["Vary"] = "Origin"
        resp.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type, X-API-Token"
        resp.headers["Access-Control-Allow-Methods"] = "GET,POST,PUT,PATCH,DELETE,OPTIONS"

        started = getattr(g, "request_started_at", None)
        duration_ms = (time.perf_counter() - started) * 1000 if started else -1.0
        logger.info(
            "BFF -> REACT %s %s status=%s duration_ms=%.1f bytes=%s",
            request.method,
            request.path,
            resp.status_code,
            duration_ms,
            resp.calculate_content_length(),
        )
        return resp

    @app.route("/api/<path:_any>", methods=["OPTIONS"])
    @app.route("/api", methods=["OPTIONS"])
    def options(_any=None):
        return ("", 204)

    @app.post("/api/auth/login")
    def login():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "invalid JSON"}), 400
        username = str(payload.get("username") or "")
        password = str(payload.get("password") or "")
        eu, ep = _expected_credentials()
        if not eu or not ep:
            return jsonify({"error": "login is not configured"}), 503
        if not (_tokens_equal(username, eu) and _tokens_equal(password, ep)):
            return jsonify({"error": "invalid credentials"}), 401
        token, ttl = _issue_token()
        return jsonify({"access_token": token, "token_type": "Bearer", "expires_in": ttl})

    @app.post("/api/auth/logout")
    @require_browser_auth
    def logout():
        _revoke(_provided_token())
        return jsonify({"ok": True})

    @app.get("/api/auth/me")
    @require_browser_auth
    def me():
        return jsonify({"authenticated": True})

    @app.route("/api/<path:subpath>", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    @require_browser_auth
    def proxy(subpath: str):
        # Browser session already checked; upstream auth uses service REST token.
        url = f"{upstream_base}/api/{subpath}"
        headers = {"Authorization": f"Bearer {upstream_token}"}
        # forward content-type/json body as-is
        data = request.get_data(cache=False)
        fwd_headers = {}
        ct = request.headers.get("Content-Type")
        if ct:
            fwd_headers["Content-Type"] = ct
        accept = request.headers.get("Accept")
        if accept:
            fwd_headers["Accept"] = accept
        fwd_headers.update(headers)

        req = httpx.Request(
            request.method,
            url,
            params=request.args.to_dict(flat=False),
            content=data if data else None,
            headers=fwd_headers,
        )
        client = httpx.Client(timeout=timeout, follow_redirects=False)
        try:
            upstream = client.send(req, stream=True)
        except httpx.HTTPError as exc:
            client.close()
            return jsonify({"error": f"REST unavailable: {exc}"}), 502

        def generate():
            try:
                for chunk in upstream.iter_bytes():
                    yield chunk
            finally:
                upstream.close()
                client.close()

        hop_by_hop = {
            "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
            "te", "trailers", "transfer-encoding", "upgrade", "content-encoding", "content-length",
        }
        resp_headers = [
            (k, v) for k, v in upstream.headers.multi_items()
            if k.lower() not in hop_by_hop
        ]
        return Response(
            stream_with_context(generate()),
            status=upstream.status_code,
            headers=resp_headers,
        )

    @app.get("/api")
    @require_browser_auth
    def api_root():
        return jsonify({"service": "webReact-bff", "upstream": upstream_base})

    @app.get("/health")
    def health():
        return jsonify({"status": "ok", "service": "webReact-bff"})

    dist_dir = Path(__file__).resolve().parents[1] / "frontend" / "dist"

    @app.get("/")
    def spa_index():
        if not (dist_dir / "index.html").is_file():
            return jsonify({"error": "frontend build missing; run npm run build"}), 404
        return send_from_directory(dist_dir, "index.html")

    @app.get("/<path:asset>")
    def spa_asset(asset: str):
        root = dist_dir.resolve()
        target = (root / asset).resolve()
        index = root / "index.html"
        if target.is_file() and (target == root or root in target.parents):
            return send_from_directory(root, asset)
        if index.is_file():
            return send_from_directory(root, "index.html")
        return jsonify({"error": "frontend build missing; run npm run build"}), 404

    @app.errorhandler(404)

    def not_found(_e):
        return jsonify({"error": "not found"}), 404

    @app.errorhandler(Exception)
    def internal(_e):
        return jsonify({"error": "internal error"}), 500

    return app
