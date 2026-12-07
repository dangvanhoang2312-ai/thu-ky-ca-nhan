"""Local security module: 127.0.0.1 client guard and local PIN/Password authentication."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from typing import Callable

from fastapi import HTTPException, Request, Response, status
from starlette.middleware.base import BaseHTTPMiddleware

from core.config import ALLOWED_CLIENT_HOSTS
from core.database import DatabaseManager

SESSION_COOKIE_NAME = "lpa_session"
SESSION_TTL_SECONDS = 12 * 3600
PBKDF2_ITERATIONS = 200_000


class SecurityManager:
    """Manages local PIN hashing, verification, and HMAC session cookies."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db
        # Ephemeral per-process boot nonce: restarting the app invalidates prior sessions so PIN is always required
        self.boot_nonce = secrets.token_hex(8)
        self._ensure_session_secret()

    def _ensure_session_secret(self) -> str:
        secret = self.db.get_setting("session_secret")
        if not secret:
            secret = secrets.token_hex(32)
            self.db.set_setting("session_secret", secret)
        return secret

    def is_pin_enabled(self) -> bool:
        """Return True if local PIN lock is enabled."""
        return self.db.get_setting("pin_enabled", "0") == "1"

    def set_pin(self, pin: str) -> None:
        """Hash and store a local PIN/password using PBKDF2-HMAC-SHA256."""
        cleaned = pin.strip()
        if len(cleaned) < 4:
            raise ValueError("Mã PIN hoặc mật khẩu phải có ít nhất 4 ký tự.")
        salt = secrets.token_hex(16)
        digest = hashlib.pbkdf2_hmac(
            "sha256",
            cleaned.encode("utf-8"),
            bytes.fromhex(salt),
            PBKDF2_ITERATIONS,
        ).hex()
        self.db.set_setting("pin_salt", salt)
        self.db.set_setting("pin_hash", digest)
        self.db.set_setting("pin_enabled", "1")

    def verify_pin(self, pin: str) -> bool:
        """Constant-time verification of the provided PIN/password."""
        if not self.is_pin_enabled():
            return True
        salt = self.db.get_setting("pin_salt", "")
        expected = self.db.get_setting("pin_hash", "")
        if not salt or not expected:
            return False
        candidate = hashlib.pbkdf2_hmac(
            "sha256",
            pin.strip().encode("utf-8"),
            bytes.fromhex(salt),
            PBKDF2_ITERATIONS,
        ).hex()
        return hmac.compare_digest(candidate, expected)

    def disable_pin(self, current_pin: str) -> bool:
        """Disable PIN lock after verifying the current PIN."""
        if not self.verify_pin(current_pin):
            return False
        self.db.set_setting("pin_enabled", "0")
        self.db.set_setting("pin_hash", "")
        self.db.set_setting("pin_salt", "")
        return True

    def issue_session_token(self) -> str:
        """Create a signed local session token bound to this process boot."""
        secret = self._ensure_session_secret().encode("utf-8")
        expires_at = str(int(time.time()) + SESSION_TTL_SECONDS)
        nonce = secrets.token_hex(12)
        payload = f"{expires_at}.{nonce}.{self.boot_nonce}"
        sig = hmac.new(secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()
        return f"{payload}.{sig}"

    def verify_session_token(self, token: str | None) -> bool:
        """Validate HMAC signature, boot_nonce, and expiration of a session token."""
        if not token:
            return False
        parts = token.split(".")
        if len(parts) != 4:
            return False
        expires_str, nonce, token_boot, sig = parts
        if not hmac.compare_digest(token_boot, self.boot_nonce):
            return False
        try:
            expires_at = int(expires_str)
        except ValueError:
            return False
        if time.time() > expires_at:
            return False
        secret = self._ensure_session_secret().encode("utf-8")
        payload = f"{expires_str}.{nonce}.{token_boot}"
        expected_sig = hmac.new(secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()
        return hmac.compare_digest(sig, expected_sig)

    def is_request_authenticated(self, request: Request) -> bool:
        """Return True if PIN is disabled or the request carries a valid session cookie/header."""
        if not self.is_pin_enabled():
            return True
        token = request.cookies.get(SESSION_COOKIE_NAME) or request.headers.get("X-Session-Token")
        if not token and request.url.path == "/api/proactive/toast-action":
            token = request.query_params.get("token")
        return self.verify_session_token(token)


class LocalhostAndAuthMiddleware(BaseHTTPMiddleware):
    """Enforces 127.0.0.1-only access, security headers, and optional local PIN auth."""

    PUBLIC_API_PATHS = {
        "/api/health",
        "/api/auth/status",
        "/api/auth/login",
        "/api/auth/lock",
    }

    def __init__(self, app, security: SecurityManager) -> None:
        super().__init__(app)
        self.security = security

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        client_host = request.client.host if request.client else "127.0.0.1"
        if client_host not in ALLOWED_CLIENT_HOSTS:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: local loopback connections only.",
            )

        path = request.url.path
        if path.startswith("/api/") and path not in self.PUBLIC_API_PATHS:
            # Allow initial PIN setup only when PIN is not yet enabled
            allow_initial_setup = path == "/api/auth/setup" and not self.security.is_pin_enabled()
            if not allow_initial_setup and not self.security.is_request_authenticated(request):
                return Response(
                    content='{"detail":"Ứng dụng đang khóa. Vui lòng nhập mã PIN."}',
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    media_type="application/json",
                )

        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Cache-Control"] = "no-store"
        return response
