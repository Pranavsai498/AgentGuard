"""API request and response schemas for Phase 2 auth, orgs, workflows, and audit logs."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.core import TopologyType

MAX_DEFINITION_JSON_BYTES = 32_768


class MembershipSummary(BaseModel):
    """Organization membership and authoritative server-side role."""

    org_id: str
    org_name: str
    org_slug: str
    role: str


class MeResponse(BaseModel):
    """Verified user profile returned by GET /auth/me."""

    user_id: str
    email: str
    display_name: str | None
    preferred_language: str = "en"
    memberships: list[MembershipSummary]


class LoginEventResponse(BaseModel):
    """Confirmation of login events appended to each organization audit chain."""

    recorded_for_orgs: list[str]


class OrganizationCreateRequest(BaseModel):
    """Payload for creating a new organization (caller becomes admin server-side)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=2, max_length=128)
    slug: str = Field(min_length=2, max_length=128, pattern=r"^[a-z0-9][a-z0-9\-]*$")


class OrganizationResponse(BaseModel):
    """Public organization summary."""

    id: str
    name: str
    slug: str
    plan: str
    role: str
    created_at: datetime


class WorkflowCreateRequest(BaseModel):
    """Payload to create a tenant-scoped workflow (ignores any client-sent org_id/role)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=2, max_length=128)
    description: str | None = Field(default=None, max_length=2000)
    topology: TopologyType = TopologyType.LINEAR
    definition: dict[str, Any] = Field(default_factory=dict)

    @field_validator("definition")
    @classmethod
    def bound_definition_size(cls, value: dict[str, Any]) -> dict[str, Any]:
        """Prevent oversized JSONB payloads."""
        if len(json.dumps(value, default=str)) > MAX_DEFINITION_JSON_BYTES:
            raise ValueError(f"definition exceeds {MAX_DEFINITION_JSON_BYTES} bytes.")
        return value


class WorkflowUpdateRequest(BaseModel):
    """Partial update payload for a tenant-scoped workflow."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=2, max_length=128)
    description: str | None = Field(default=None, max_length=2000)
    topology: TopologyType | None = None
    definition: dict[str, Any] | None = None

    @field_validator("definition")
    @classmethod
    def bound_definition_size(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        """Prevent oversized JSONB payloads."""
        if value is not None and len(json.dumps(value, default=str)) > MAX_DEFINITION_JSON_BYTES:
            raise ValueError(f"definition exceeds {MAX_DEFINITION_JSON_BYTES} bytes.")
        return value


class WorkflowResponse(BaseModel):
    """Tenant-scoped workflow view."""

    id: str
    org_id: str
    name: str
    description: str | None
    topology: str
    definition: dict[str, Any]
    created_by: str | None
    created_at: datetime
    updated_at: datetime


class AuditLogResponse(BaseModel):
    """Serialized hash-chained audit record."""

    id: str
    org_id: str
    sequence_number: int
    actor_id: str
    actor_role: str
    event_type: str
    resource_type: str
    resource_id: str
    payload: dict[str, Any]
    prev_hash: str
    record_hash: str
    created_at: datetime


class AuditIntegrityResponse(BaseModel):
    """Integrity verification result returned by POST /orgs/{org_id}/audit-logs/verify."""

    org_id: str
    valid: bool
    records_checked: int
    broken_sequence_number: int | None
    reason: str | None
