"""Tenant-isolated organization, workflow, and audit-log endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import AppEnvironment, Settings
from app.database.session import get_db
from app.models.entities import AuditLog, Organization, OrganizationMember, Workflow
from app.schemas.api import (
    AuditIntegrityResponse,
    AuditLogResponse,
    OrganizationCreateRequest,
    OrganizationResponse,
    WorkflowCreateRequest,
    WorkflowResponse,
    WorkflowUpdateRequest,
)
from app.schemas.core import AuditEventType
from app.security.auth import (
    AuthenticatedUser,
    OrgPrincipal,
    OrgRole,
    get_current_user,
    require_org_role,
)
from app.services.audit import append_audit_log, verify_org_audit_chain

router = APIRouter(prefix="/orgs", tags=["organizations"])


@router.post(
    "",
    response_model=OrganizationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create organization and assign caller as admin",
)
def create_organization(
    body: OrganizationCreateRequest,
    request: Request,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> OrganizationResponse:
    """Create a new tenant and atomically assign the authenticated creator as admin."""
    settings: Settings = request.app.state.settings
    allowlist = settings.org_creator_emails
    user_email = (user.email or "").strip().lower()
    if allowlist:
        if not user_email or user_email not in allowlist:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Organization creation is restricted.",
            )
    elif settings.app_env != AppEnvironment.TEST:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization creation is restricted.",
        )

    org = Organization(name=body.name, slug=body.slug)
    db.add(org)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An organization with that slug already exists.",
        ) from exc

    member = OrganizationMember(org_id=org.id, user_id=user.user_id, role=OrgRole.ADMIN.value)
    db.add(member)
    db.flush()

    append_audit_log(
        db,
        org_id=org.id,
        actor_id=user.user_id,
        actor_role=OrgRole.ADMIN.value,
        event_type=AuditEventType.CONFIG_CHANGED,
        resource_type="organization",
        resource_id=org.id,
        payload={"action": "organization_created", "slug": org.slug},
        commit=True,
    )
    db.refresh(org)
    return OrganizationResponse(
        id=org.id,
        name=org.name,
        slug=org.slug,
        plan=org.plan,
        role=OrgRole.ADMIN.value,
        created_at=org.created_at,
    )


@router.get(
    "/{org_id}/workflows",
    response_model=list[WorkflowResponse],
    summary="List workflows scoped to organization",
)
def list_workflows(
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST, OrgRole.VIEWER)),
    ],
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[WorkflowResponse]:
    """Return workflows strictly belonging to the verified caller's organization."""
    stmt = (
        select(Workflow)
        .where(Workflow.org_id == principal.org_id)
        .order_by(Workflow.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    workflows = db.execute(stmt).scalars().all()
    return [_workflow_to_response(wf) for wf in workflows]


@router.post(
    "/{org_id}/workflows",
    response_model=WorkflowResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create workflow in organization",
)
def create_workflow(
    body: WorkflowCreateRequest,
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST)),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> WorkflowResponse:
    """Create a workflow inside principal.org_id (admin or analyst only)."""
    wf = Workflow(
        org_id=principal.org_id,
        name=body.name,
        description=body.description,
        topology=body.topology.value,
        definition=body.definition,
        created_by=principal.user.user_id,
    )
    db.add(wf)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A workflow with that name already exists in this organization.",
        ) from exc

    append_audit_log(
        db,
        org_id=principal.org_id,
        actor_id=principal.user.user_id,
        actor_role=principal.role.value,
        event_type=AuditEventType.CONFIG_CHANGED,
        resource_type="workflow",
        resource_id=wf.id,
        payload={"action": "workflow_created", "topology": wf.topology},
        commit=True,
    )
    db.refresh(wf)
    return _workflow_to_response(wf)


@router.get(
    "/{org_id}/workflows/{workflow_id}",
    response_model=WorkflowResponse,
    summary="Get workflow by ID within organization",
)
def get_workflow(
    workflow_id: Annotated[str, Path(min_length=1, max_length=64)],
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST, OrgRole.VIEWER)),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> WorkflowResponse:
    """Fetch a workflow enforcing both id and org_id match."""
    stmt = select(Workflow).where(
        Workflow.id == workflow_id,
        Workflow.org_id == principal.org_id,
    )
    wf = db.execute(stmt).scalar_one_or_none()
    if wf is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found.")
    return _workflow_to_response(wf)


@router.patch(
    "/{org_id}/workflows/{workflow_id}",
    response_model=WorkflowResponse,
    summary="Update workflow within organization",
)
def update_workflow(
    workflow_id: Annotated[str, Path(min_length=1, max_length=64)],
    body: WorkflowUpdateRequest,
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST)),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> WorkflowResponse:
    """Update a workflow strictly within the caller's verified organization."""
    stmt = select(Workflow).where(
        Workflow.id == workflow_id,
        Workflow.org_id == principal.org_id,
    )
    wf = db.execute(stmt).scalar_one_or_none()
    if wf is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found.")

    if body.name is not None:
        wf.name = body.name
    if body.description is not None:
        wf.description = body.description
    if body.topology is not None:
        wf.topology = body.topology.value
    if body.definition is not None:
        wf.definition = body.definition

    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A workflow with that name already exists in this organization.",
        ) from exc

    append_audit_log(
        db,
        org_id=principal.org_id,
        actor_id=principal.user.user_id,
        actor_role=principal.role.value,
        event_type=AuditEventType.CONFIG_CHANGED,
        resource_type="workflow",
        resource_id=wf.id,
        payload={"action": "workflow_updated"},
        commit=True,
    )
    db.refresh(wf)
    return _workflow_to_response(wf)


@router.get(
    "/{org_id}/audit-logs",
    response_model=list[AuditLogResponse],
    summary="List hash-chained audit logs (admin/analyst only)",
)
def list_audit_logs(
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST)),
    ],
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AuditLogResponse]:
    """Return ordered audit records scoped strictly to principal.org_id."""
    stmt = (
        select(AuditLog)
        .where(AuditLog.org_id == principal.org_id)
        .order_by(AuditLog.sequence_number.desc())
        .limit(limit)
        .offset(offset)
    )
    records = db.execute(stmt).scalars().all()
    return [
        AuditLogResponse(
            id=rec.id,
            org_id=rec.org_id,
            sequence_number=rec.sequence_number,
            actor_id=rec.actor_id,
            actor_role=rec.actor_role,
            event_type=rec.event_type,
            resource_type=rec.resource_type,
            resource_id=rec.resource_id,
            payload=dict(rec.payload),
            prev_hash=rec.prev_hash,
            record_hash=rec.record_hash,
            created_at=rec.created_at,
        )
        for rec in records
    ]


@router.post(
    "/{org_id}/audit-logs/verify",
    response_model=AuditIntegrityResponse,
    summary="Verify SHA-256 hash chain integrity of organization audit logs",
)
def verify_audit_logs(
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST)),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> AuditIntegrityResponse:
    """Validate sequence continuity, prev_hash links, and digests for principal.org_id."""
    report = verify_org_audit_chain(db, principal.org_id)
    return AuditIntegrityResponse(
        org_id=report.org_id,
        valid=report.valid,
        records_checked=report.records_checked,
        broken_sequence_number=report.broken_sequence_number,
        reason=report.reason,
    )


def _workflow_to_response(wf: Workflow) -> WorkflowResponse:
    return WorkflowResponse(
        id=wf.id,
        org_id=wf.org_id,
        name=wf.name,
        description=wf.description,
        topology=wf.topology,
        definition=dict(wf.definition),
        created_by=wf.created_by,
        created_at=wf.created_at,
        updated_at=wf.updated_at,
    )
