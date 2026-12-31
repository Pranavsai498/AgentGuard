"""Authentication profile and login audit endpoints."""

from __future__ import annotations

from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.entities import Organization, OrganizationMember, UserProfile
from app.schemas.api import LoginEventResponse, MembershipSummary, MeResponse
from app.schemas.core import AuditEventType
from app.security.auth import AuthenticatedUser, OrgRole, get_current_user
from app.services.audit import append_audit_log
from app.services.quotas import get_or_create_quota

router = APIRouter(prefix="/auth", tags=["auth"])


def _fetch_memberships(db: Session, user_id: str) -> list[tuple[OrganizationMember, Organization]]:
    stmt = (
        select(OrganizationMember, Organization)
        .join(Organization, Organization.id == OrganizationMember.org_id)
        .where(OrganizationMember.user_id == user_id)
        .order_by(Organization.name.asc())
    )
    return [(row[0], row[1]) for row in db.execute(stmt).all()]


@router.get("/me", response_model=MeResponse, summary="Current authenticated user profile")
def get_me(
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> MeResponse:
    """Return the verified user identity and DB-backed organization memberships."""
    rows = _fetch_memberships(db, user.user_id)
    memberships = [
        MembershipSummary(
            org_id=org.id,
            org_name=org.name,
            org_slug=org.slug,
            role=membership.role,
        )
        for membership, org in rows
    ]
    profile = db.get(UserProfile, user.user_id)
    preferred_lang = profile.preferred_language if profile is not None else "en"
    return MeResponse(
        user_id=user.user_id,
        email=user.email,
        display_name=user.display_name,
        preferred_language=preferred_lang,
        memberships=memberships,
    )


@router.post("/login-event", response_model=LoginEventResponse, summary="Record auth login event")
def record_login_event(
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> LoginEventResponse:
    """Append an auth_login record to every organization the authenticated user belongs to."""
    rows = _fetch_memberships(db, user.user_id)
    recorded: list[str] = []
    for membership, org in rows:
        append_audit_log(
            db,
            org_id=org.id,
            actor_id=user.user_id,
            actor_role=membership.role,
            event_type=AuditEventType.AUTH_LOGIN,
            resource_type="user_session",
            resource_id=user.user_id,
            payload={"email_domain": user.email.split("@")[-1]},
            commit=False,
        )
        recorded.append(org.id)
    if recorded:
        db.commit()
    return LoginEventResponse(recorded_for_orgs=recorded)


@router.post(
    "/customer-signup-bootstrap",
    response_model=MeResponse,
    summary="Idempotently provision a customer organization and quota on signup",
)
def customer_signup_bootstrap(
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> MeResponse:
    """Ensure a signed-up user has a personal org with server-assigned customer role."""
    rows = _fetch_memberships(db, user.user_id)
    if not rows:
        slug_suffix = f"{user.user_id.lower().replace('_', '-')[:12]}-{uuid4().hex[:8]}"
        base_name = user.display_name or user.email.split("@", 1)[0]
        org = Organization(
            name=f"{base_name[:48]}'s Workspace",
            slug=f"cust-{slug_suffix}",
            plan="customer",
        )
        try:
            db.add(org)
            db.flush()

            # Server always assigns 'customer' role; any client-sent role is ignored.
            member = OrganizationMember(
                org_id=org.id,
                user_id=user.user_id,
                role=OrgRole.CUSTOMER.value,
            )
            db.add(member)
            db.flush()
            get_or_create_quota(db, org.id)

            append_audit_log(
                db,
                org_id=org.id,
                actor_id=user.user_id,
                actor_role=OrgRole.CUSTOMER.value,
                event_type=AuditEventType.AUTH_LOGIN,
                resource_type="organization",
                resource_id=org.id,
                payload={"action": "customer_workspace_bootstrapped"},
                commit=True,
            )
        except IntegrityError:
            db.rollback()
        rows = _fetch_memberships(db, user.user_id)

    memberships = [
        MembershipSummary(
            org_id=org.id,
            org_name=org.name,
            org_slug=org.slug,
            role=membership.role,
        )
        for membership, org in rows
    ]
    profile = db.get(UserProfile, user.user_id)
    preferred_lang = profile.preferred_language if profile is not None else "en"
    return MeResponse(
        user_id=user.user_id,
        email=user.email,
        display_name=user.display_name,
        preferred_language=preferred_lang,
        memberships=memberships,
    )
