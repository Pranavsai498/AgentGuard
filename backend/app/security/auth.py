"""Supabase JWT verification, RBAC, and backend tenant-isolation dependencies."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Any

import jwt
from fastapi import Depends, HTTPException, Path, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.database.session import get_db
from app.models.entities import OrganizationMember, UserProfile

logger = logging.getLogger(__name__)

_bearer_scheme = HTTPBearer(auto_error=False)
_ASYMMETRIC_ALGS = ("ES256", "RS256")
_SYMMETRIC_ALGS = ("HS256",)


class OrgRole(StrEnum):
    """Server-side RBAC roles stored in organization_members."""

    ADMIN = "admin"
    ANALYST = "analyst"
    VIEWER = "viewer"
    CUSTOMER = "customer"


@dataclass(frozen=True)
class AuthenticatedUser:
    """Verified identity derived strictly from a validated JWT."""

    user_id: str
    email: str
    display_name: str | None = None


@dataclass(frozen=True)
class OrgPrincipal:
    """Authenticated user bound to a verified DB-backed organization role."""

    user: AuthenticatedUser
    org_id: str
    role: OrgRole


class AuthConfigError(RuntimeError):
    """Raised when JWT verification is attempted without auth configuration."""


class JwtVerificationError(ValueError):
    """Raised when a bearer token fails signature, algorithm, or claim checks."""


class SupabaseJwtVerifier:
    """Validate Supabase Auth JWTs via JWKS (ES256/RS256) or legacy HS256 secret."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._jwks_client: PyJWKClient | None = None
        self._issuer: str | None = None
        if settings.supabase_url and "your-project-ref" not in settings.supabase_url:
            base_url = settings.supabase_url.rstrip("/")
            self._issuer = f"{base_url}/auth/v1"
            if settings.supabase_use_jwks:
                self._jwks_client = PyJWKClient(
                    f"{self._issuer}/.well-known/jwks.json",
                    cache_keys=True,
                    timeout=5,
                )

    def _hs256_secret(self) -> str | None:
        secret = self._settings.supabase_jwt_secret
        if secret is None:
            return None
        raw = secret.get_secret_value().strip()
        if len(raw) < 16 or raw.startswith("your-"):
            return None
        return raw

    def verify(self, token: str) -> AuthenticatedUser:
        """Verify token signature and claims; reject alg=none and untrusted algorithms."""
        hs256_secret = self._hs256_secret()
        if self._jwks_client is None and hs256_secret is None:
            raise AuthConfigError("Authentication is not configured on the backend.")

        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise JwtVerificationError("Malformed JWT header.") from exc

        alg = header.get("alg")
        if not isinstance(alg, str):
            raise JwtVerificationError("Missing JWT algorithm.")

        options: dict[str, Any] = {"require": ["exp", "sub"]}
        decode_kwargs: dict[str, Any] = {
            "audience": self._settings.supabase_jwt_audience,
            "options": options,
        }
        if self._issuer:
            decode_kwargs["issuer"] = self._issuer

        try:
            if alg in _ASYMMETRIC_ALGS:
                if self._jwks_client is None:
                    raise JwtVerificationError("JWKS verification is not configured.")
                signing_key = self._jwks_client.get_signing_key_from_jwt(token)
                payload = jwt.decode(
                    token,
                    signing_key.key,
                    algorithms=list(_ASYMMETRIC_ALGS),
                    **decode_kwargs,
                )
            elif alg in _SYMMETRIC_ALGS:
                if hs256_secret is None:
                    raise JwtVerificationError("HS256 verification is not configured.")
                payload = jwt.decode(
                    token,
                    hs256_secret,
                    algorithms=list(_SYMMETRIC_ALGS),
                    **decode_kwargs,
                )
            else:
                raise JwtVerificationError("Unsupported JWT algorithm.")
        except jwt.PyJWKClientConnectionError as exc:
            raise AuthConfigError(
                "Authentication provider JWKS endpoint is temporarily unreachable."
            ) from exc
        except jwt.PyJWTError as exc:
            raise JwtVerificationError("Invalid or expired authentication token.") from exc

        sub = payload.get("sub")
        email = payload.get("email")
        if not isinstance(sub, str) or not sub.strip() or len(sub) > 64:
            raise JwtVerificationError("Token missing valid subject claim.")
        if not isinstance(email, str) or "@" not in email or len(email) > 320:
            raise JwtVerificationError("Token missing valid email claim.")

        user_meta = payload.get("user_metadata")
        display_name: str | None = None
        if isinstance(user_meta, dict):
            raw_name = user_meta.get("full_name") or user_meta.get("display_name")
            if isinstance(raw_name, str) and raw_name.strip():
                display_name = raw_name.strip()[:128]

        # Intentionally ignore any role claims inside JWT or user_metadata.
        return AuthenticatedUser(
            user_id=sub.strip(),
            email=email.strip().lower(),
            display_name=display_name,
        )


def _ensure_user_profile(db: Session, user: AuthenticatedUser) -> UserProfile:
    profile = db.get(UserProfile, user.user_id)
    if profile is None:
        profile = UserProfile(
            id=user.user_id,
            email=user.email,
            display_name=user.display_name,
            is_active=True,
        )
        db.add(profile)
        try:
            db.commit()
            db.refresh(profile)
            return profile
        except IntegrityError:
            db.rollback()
            existing = db.get(UserProfile, user.user_id)
            if existing is None:
                raise
            profile = existing
    if not profile.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive.",
        )
    return profile


def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    db: Annotated[Session, Depends(get_db)],
) -> AuthenticatedUser:
    """Authenticate Bearer JWT and ensure a local UserProfile row exists."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    verifier: SupabaseJwtVerifier = request.app.state.jwt_verifier
    try:
        user = verifier.verify(credentials.credentials)
    except AuthConfigError as exc:
        logger.error("Auth verifier unavailable")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service is not configured.",
        ) from exc
    except JwtVerificationError as exc:
        logger.warning("Rejected invalid JWT", extra={"reason": str(exc)})
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    profile = _ensure_user_profile(db, user)
    return AuthenticatedUser(
        user_id=profile.id,
        email=profile.email,
        display_name=profile.display_name,
    )


def resolve_org_principal(
    org_id: str,
    user: AuthenticatedUser,
    db: Session,
) -> OrgPrincipal:
    """Verify server-side membership in org_id; never trust client-supplied roles."""
    stmt = select(OrganizationMember).where(
        OrganizationMember.org_id == org_id,
        OrganizationMember.user_id == user.user_id,
    )
    membership = db.execute(stmt).scalar_one_or_none()
    if membership is None:
        logger.warning(
            "Cross-tenant or non-member access denied",
            extra={"org_id": org_id, "user_id": user.user_id},
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied for this organization.",
        )
    return OrgPrincipal(user=user, org_id=org_id, role=OrgRole(membership.role))


def require_org_role(
    *allowed_roles: OrgRole,
) -> Callable[..., OrgPrincipal]:
    """Dependency factory enforcing organization membership and allowed RBAC roles."""
    allowed_set = frozenset(allowed_roles)

    def dependency(
        org_id: Annotated[str, Path(min_length=1, max_length=64)],
        user: Annotated[AuthenticatedUser, Depends(get_current_user)],
        db: Annotated[Session, Depends(get_db)],
    ) -> OrgPrincipal:
        principal = resolve_org_principal(org_id, user, db)
        if principal.role not in allowed_set:
            logger.warning(
                "RBAC permission denied",
                extra={
                    "org_id": org_id,
                    "user_id": user.user_id,
                    "role": principal.role.value,
                },
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient role permissions.",
            )
        return principal

    return dependency
