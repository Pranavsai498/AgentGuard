"""Short-lived HMAC-signed tokens for authenticating browser SSE streams."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass

STREAM_TOKEN_TTL_SECONDS = 60


@dataclass(frozen=True)
class StreamTokenClaims:
    """Verified scope embedded inside a short-lived SSE stream token."""

    org_id: str
    user_id: str
    execution_id: str
    exp: int


class StreamTokenError(ValueError):
    """Raised when an SSE stream token is invalid, tampered, or expired."""


class StreamTokenService:
    """Issue and verify short-lived single-purpose SSE tokens (never long-lived JWTs)."""

    def __init__(self, secret_bytes: bytes | None = None) -> None:
        # Use configured shared secret across serverless instances; fall back to CSPRNG locally.
        self._secret = secret_bytes if secret_bytes else secrets.token_bytes(32)

    @classmethod
    def from_secret_string(cls, secret: str | None) -> StreamTokenService:
        """Derive a 32-byte HMAC key deterministically from an environment secret."""
        if not secret or not secret.strip():
            return cls(None)
        derived = hmac.new(
            secret.strip().encode("utf-8"),
            b"agentguard-stream-token-v1",
            hashlib.sha256,
        ).digest()
        return cls(derived)

    def issue(
        self,
        *,
        org_id: str,
        user_id: str,
        execution_id: str,
        ttl_seconds: int = STREAM_TOKEN_TTL_SECONDS,
    ) -> tuple[str, int]:
        """Issue a signed URL-safe token scoped strictly to (org_id, user_id, execution_id)."""
        exp = int(time.time()) + ttl_seconds
        payload = json.dumps(
            {
                "org_id": org_id,
                "user_id": user_id,
                "execution_id": execution_id,
                "exp": exp,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        encoded = base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")
        sig = hmac.new(self._secret, encoded.encode("ascii"), hashlib.sha256).hexdigest()
        return f"{encoded}.{sig}", ttl_seconds

    def verify(self, token: str, *, expected_execution_id: str) -> StreamTokenClaims:
        """Verify HMAC signature, expiry, and execution_id binding."""
        parts = token.split(".")
        if len(parts) != 2:
            raise StreamTokenError("Malformed stream token.")
        encoded, provided_sig = parts
        expected_sig = hmac.new(self._secret, encoded.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected_sig, provided_sig):
            raise StreamTokenError("Invalid stream token signature.")

        padding = "=" * (-len(encoded) % 4)
        try:
            raw = base64.urlsafe_b64decode((encoded + padding).encode("ascii"))
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, json.JSONDecodeError) as exc:
            raise StreamTokenError("Malformed stream token payload.") from exc

        exp = data.get("exp")
        org_id = data.get("org_id")
        user_id = data.get("user_id")
        exec_id = data.get("execution_id")
        if (
            not isinstance(exp, int)
            or not isinstance(org_id, str)
            or not isinstance(user_id, str)
            or not isinstance(exec_id, str)
        ):
            raise StreamTokenError("Stream token missing required claims.")
        if int(time.time()) >= exp:
            raise StreamTokenError("Stream token has expired.")
        if exec_id != expected_execution_id:
            raise StreamTokenError("Stream token does not match execution ID.")
        return StreamTokenClaims(org_id=org_id, user_id=user_id, execution_id=exec_id, exp=exp)
