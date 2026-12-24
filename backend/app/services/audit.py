"""Append-only, SHA-256 hash-chained audit logging and integrity verification."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.models.entities import AuditLog, Organization
from app.schemas.core import GENESIS_HASH, AuditEventType, ScalarValue, compute_audit_hash


@dataclass(frozen=True)
class AuditIntegrityReport:
    """Result of verifying an organization's hash-chained audit log."""

    org_id: str
    valid: bool
    records_checked: int
    broken_sequence_number: int | None = None
    reason: str | None = None


def append_audit_log(
    db: Session,
    *,
    org_id: str,
    actor_id: str,
    actor_role: str,
    event_type: AuditEventType,
    resource_type: str,
    resource_id: str,
    payload: dict[str, ScalarValue] | None = None,
    commit: bool = True,
) -> AuditLog:
    """Append a tamper-evident SHA-256 hash-chained entry for org_id.

    Acquires a row lock on the parent Organization row on PostgreSQL so
    concurrent writers cannot fork the sequence chain.
    """
    org_stmt = select(Organization).where(Organization.id == org_id)
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        org_stmt = org_stmt.with_for_update()
    org = db.execute(org_stmt).scalar_one_or_none()
    if org is None:
        raise ValueError(f"Organization {org_id!r} not found for audit log append.")

    last_stmt = (
        select(AuditLog)
        .where(AuditLog.org_id == org_id)
        .order_by(desc(AuditLog.sequence_number))
        .limit(1)
    )
    last_entry = db.execute(last_stmt).scalar_one_or_none()

    if last_entry is None:
        seq = 0
        prev_hash = GENESIS_HASH
    else:
        seq = last_entry.sequence_number + 1
        prev_hash = last_entry.record_hash

    created_at = datetime.now(UTC)
    safe_payload: dict[str, Any] = dict(payload or {})
    record_hash = compute_audit_hash(
        sequence_number=seq,
        org_id=org_id,
        actor_id=actor_id,
        actor_role=actor_role,
        event_type=event_type,
        resource_type=resource_type,
        resource_id=resource_id,
        payload=safe_payload,
        prev_hash=prev_hash,
        created_at=created_at,
    )

    entry = AuditLog(
        org_id=org_id,
        sequence_number=seq,
        actor_id=actor_id,
        actor_role=actor_role,
        event_type=event_type.value,
        resource_type=resource_type,
        resource_id=resource_id,
        payload=safe_payload,
        prev_hash=prev_hash,
        record_hash=record_hash,
        created_at=created_at,
    )
    db.add(entry)
    if commit:
        db.commit()
        db.refresh(entry)
    else:
        db.flush()
    return entry


def verify_org_audit_chain(db: Session, org_id: str) -> AuditIntegrityReport:
    """Verify sequence continuity, prev_hash linkage, and SHA-256 digests."""
    stmt = (
        select(AuditLog).where(AuditLog.org_id == org_id).order_by(AuditLog.sequence_number.asc())
    )
    entries = list(db.execute(stmt).scalars().all())
    if not entries:
        return AuditIntegrityReport(org_id=org_id, valid=True, records_checked=0)

    expected_prev = GENESIS_HASH
    for expected_seq, entry in enumerate(entries):
        if entry.sequence_number != expected_seq:
            return AuditIntegrityReport(
                org_id=org_id,
                valid=False,
                records_checked=expected_seq,
                broken_sequence_number=entry.sequence_number,
                reason=f"Sequence gap or reorder detected (expected {expected_seq}).",
            )
        if entry.prev_hash != expected_prev:
            return AuditIntegrityReport(
                org_id=org_id,
                valid=False,
                records_checked=expected_seq,
                broken_sequence_number=entry.sequence_number,
                reason="prev_hash does not match the prior record's digest.",
            )
        try:
            event_enum = AuditEventType(entry.event_type)
        except ValueError:
            return AuditIntegrityReport(
                org_id=org_id,
                valid=False,
                records_checked=expected_seq,
                broken_sequence_number=entry.sequence_number,
                reason="Unknown audit event_type encountered.",
            )

        recomputed = compute_audit_hash(
            sequence_number=entry.sequence_number,
            org_id=entry.org_id,
            actor_id=entry.actor_id,
            actor_role=entry.actor_role,
            event_type=event_enum,
            resource_type=entry.resource_type,
            resource_id=entry.resource_id,
            payload=dict(entry.payload),
            prev_hash=entry.prev_hash,
            created_at=entry.created_at.replace(tzinfo=UTC)
            if entry.created_at.tzinfo is None
            else entry.created_at,
        )
        if recomputed != entry.record_hash:
            return AuditIntegrityReport(
                org_id=org_id,
                valid=False,
                records_checked=expected_seq,
                broken_sequence_number=entry.sequence_number,
                reason="record_hash mismatch — record payload or metadata was tampered with.",
            )
        expected_prev = entry.record_hash

    return AuditIntegrityReport(org_id=org_id, valid=True, records_checked=len(entries))
