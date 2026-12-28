"""Ask AgentGuard chat API and Admin Showcase replay endpoint (Part C)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.database.session import get_db
from app.models.entities import ChatMessage, ChatSession, IncidentReport, WorkflowExecution
from app.schemas.core import NormalizedStr
from app.security.auth import OrgPrincipal, OrgRole, require_org_role
from app.services.chat_service import MAX_CHAT_MESSAGE_CHARS, answer_customer_question
from app.services.chat_tools import (
    execute_confirmed_chat_action,
    retrieve_run_context,
    verify_confirmation_token,
)
from app.services.tier2_verifier import Tier2Verifier

router = APIRouter(tags=["chat"])

_CHAT_ROLES = (OrgRole.CUSTOMER, OrgRole.ADMIN, OrgRole.ANALYST)


class CreateChatSessionRequest(BaseModel):
    """Create a global or run-scoped Ask AgentGuard chat session."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    workflow_execution_id: str | None = Field(default=None, max_length=64)
    title: NormalizedStr = Field(default="Ask AgentGuard", min_length=1, max_length=120)


class SendChatMessageRequest(BaseModel):
    """Bounded plain-text customer question."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    content: NormalizedStr = Field(min_length=1, max_length=MAX_CHAT_MESSAGE_CHARS)


class ConfirmChatActionRequest(BaseModel):
    """Explicit confirmation payload required to execute any chat-proposed action."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    message_id: str = Field(min_length=1, max_length=64)
    action_id: str = Field(min_length=1, max_length=64)
    confirmation_token: str = Field(min_length=32, max_length=128)


class ChatSessionResponse(BaseModel):
    id: str
    org_id: str
    workflow_execution_id: str | None
    title: str
    created_at: datetime


class ChatMessageResponse(BaseModel):
    id: str
    session_id: str
    role: str
    content: str
    citations: list[dict[str, Any]]
    pending_action: dict[str, Any] | None
    injection_flagged: bool
    created_at: datetime


@router.post(
    "/orgs/{org_id}/customer/chat/sessions",
    response_model=ChatSessionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an Ask AgentGuard chat session",
)
def create_chat_session(
    body: CreateChatSessionRequest,
    principal: Annotated[OrgPrincipal, Depends(require_org_role(*_CHAT_ROLES))],
    db: Annotated[Session, Depends(get_db)],
) -> ChatSessionResponse:
    """Create a session scoped strictly to principal.org_id and optional run."""
    if body.workflow_execution_id:
        ctx = retrieve_run_context(
            db, org_id=principal.org_id, execution_id=body.workflow_execution_id
        )
        if ctx is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
    sess = ChatSession(
        org_id=principal.org_id,
        user_id=principal.user.user_id,
        workflow_execution_id=body.workflow_execution_id,
        title=body.title,
    )
    db.add(sess)
    db.commit()
    db.refresh(sess)
    return ChatSessionResponse(
        id=sess.id,
        org_id=sess.org_id,
        workflow_execution_id=sess.workflow_execution_id,
        title=sess.title,
        created_at=sess.created_at,
    )


@router.get(
    "/orgs/{org_id}/customer/chat/sessions",
    response_model=list[ChatSessionResponse],
    summary="List chat sessions scoped to organization",
)
def list_chat_sessions(
    principal: Annotated[OrgPrincipal, Depends(require_org_role(*_CHAT_ROLES))],
    db: Annotated[Session, Depends(get_db)],
) -> list[ChatSessionResponse]:
    """List Ask AgentGuard sessions owned by this organization."""
    rows = (
        db.execute(
            select(ChatSession)
            .where(
                ChatSession.org_id == principal.org_id,
                ChatSession.user_id == principal.user.user_id,
            )
            .order_by(ChatSession.created_at.desc())
            .limit(50)
        )
        .scalars()
        .all()
    )
    return [
        ChatSessionResponse(
            id=r.id,
            org_id=r.org_id,
            workflow_execution_id=r.workflow_execution_id,
            title=r.title,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.get(
    "/orgs/{org_id}/customer/chat/sessions/{session_id}/messages",
    response_model=list[ChatMessageResponse],
    summary="List messages in a chat session",
)
def list_chat_messages(
    session_id: Annotated[str, Path(min_length=1, max_length=64)],
    principal: Annotated[OrgPrincipal, Depends(require_org_role(*_CHAT_ROLES))],
    db: Annotated[Session, Depends(get_db)],
) -> list[ChatMessageResponse]:
    """Fetch messages verifying strict org_id and user_id ownership."""
    sess = db.execute(
        select(ChatSession).where(
            ChatSession.id == session_id,
            ChatSession.org_id == principal.org_id,
            ChatSession.user_id == principal.user.user_id,
        )
    ).scalar_one_or_none()
    if sess is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat session not found.")
    msgs = (
        db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id, ChatMessage.org_id == principal.org_id)
            .order_by(ChatMessage.created_at.asc())
            .limit(200)
        )
        .scalars()
        .all()
    )
    return [_msg_to_resp(m) for m in msgs]


@router.post(
    "/orgs/{org_id}/customer/chat/sessions/{session_id}/messages",
    response_model=list[ChatMessageResponse],
    summary="Send a grounded question to Ask AgentGuard",
)
def send_chat_message(
    session_id: Annotated[str, Path(min_length=1, max_length=64)],
    body: SendChatMessageRequest,
    request: Request,
    principal: Annotated[OrgPrincipal, Depends(require_org_role(*_CHAT_ROLES))],
    db: Annotated[Session, Depends(get_db)],
) -> list[ChatMessageResponse]:
    """Scan input for prompt injection, answer strictly from stored run data, and persist."""
    sess = db.execute(
        select(ChatSession).where(
            ChatSession.id == session_id,
            ChatSession.org_id == principal.org_id,
            ChatSession.user_id == principal.user.user_id,
        )
    ).scalar_one_or_none()
    if sess is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat session not found.")

    # Enforce per-user chat rate limit across ALL sessions (max 20 user messages per 60s).
    cutoff = datetime.now(UTC) - timedelta(seconds=60)
    recent_count = len(
        db.execute(
            select(ChatMessage.id)
            .join(ChatSession, ChatSession.id == ChatMessage.session_id)
            .where(
                ChatMessage.org_id == principal.org_id,
                ChatSession.user_id == principal.user.user_id,
                ChatMessage.role == "user",
                ChatMessage.created_at >= cutoff,
            )
        )
        .scalars()
        .all()
    )
    if recent_count >= 20:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Chat rate limit exceeded (20 messages/minute). Please retry shortly.",
        )

    settings: Settings = request.app.state.settings
    user_msg = ChatMessage(
        org_id=principal.org_id,
        session_id=session_id,
        role="user",
        content=body.content,
        citations=[],
        pending_action=None,
        injection_flagged=False,
    )
    db.add(user_msg)

    reply = answer_customer_question(
        db=db,
        org_id=principal.org_id,
        user_id=principal.user.user_id,
        actor_role=principal.role.value,
        session_id=session_id,
        execution_id=sess.workflow_execution_id,
        raw_message=body.content,
        settings=settings,
        gateway=getattr(request.app.state, "llm_gateway", None),
    )
    user_msg.injection_flagged = bool(reply["injection_flagged"])

    assistant_msg = ChatMessage(
        org_id=principal.org_id,
        session_id=session_id,
        role="assistant",
        content=str(reply["content"]),
        citations=list(reply["citations"]),
        pending_action=reply["pending_action"],
        injection_flagged=bool(reply["injection_flagged"]),
    )
    db.add(assistant_msg)
    db.commit()
    return [_msg_to_resp(user_msg), _msg_to_resp(assistant_msg)]


@router.post(
    "/orgs/{org_id}/customer/chat/sessions/{session_id}/confirm-action",
    response_model=ChatMessageResponse,
    summary="Execute a chat-proposed safe action ONLY with valid confirmation token",
)
def confirm_chat_action(
    session_id: Annotated[str, Path(min_length=1, max_length=64)],
    body: ConfirmChatActionRequest,
    request: Request,
    principal: Annotated[OrgPrincipal, Depends(require_org_role(*_CHAT_ROLES))],
    db: Annotated[Session, Depends(get_db)],
) -> ChatMessageResponse:
    """Verify HMAC confirmation token and run the whitelisted action."""
    sess = db.execute(
        select(ChatSession).where(
            ChatSession.id == session_id,
            ChatSession.org_id == principal.org_id,
            ChatSession.user_id == principal.user.user_id,
        )
    ).scalar_one_or_none()
    if sess is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat session not found.")

    msg_stmt = select(ChatMessage).where(
        ChatMessage.id == body.message_id,
        ChatMessage.session_id == session_id,
        ChatMessage.org_id == principal.org_id,
    )
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        msg_stmt = msg_stmt.with_for_update()
    msg = db.execute(msg_stmt).scalar_one_or_none()
    if msg is None or not isinstance(msg.pending_action, dict):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Pending action not found."
        )
    pa = dict(msg.pending_action)
    if pa.get("status") != "pending_confirmation" or pa.get("action_id") != body.action_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Action is no longer pending."
        )
    exec_id_val = str(pa.get("execution_id") or "")
    if not exec_id_val:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Pending action missing execution_id."
        )

    settings: Settings = request.app.state.settings
    params_dict = dict(pa.get("params") or {})
    if not verify_confirmation_token(
        settings=settings,
        org_id=principal.org_id,
        session_id=session_id,
        action_id=body.action_id,
        action_type=str(pa.get("action_type", "")),
        provided_token=body.confirmation_token,
        execution_id=exec_id_val,
        user_id=principal.user.user_id,
        params=params_dict,
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid confirmation token; action was not executed.",
        )

    tier2: Tier2Verifier = request.app.state.tier2_verifier
    # Atomically claim the pending action and commit before running so concurrent
    # double-clicks cannot execute the same confirmed action twice.
    msg.pending_action = {**pa, "status": "executing"}
    db.commit()

    try:
        outcome = execute_confirmed_chat_action(
            db=db,
            org_id=principal.org_id,
            user_id=principal.user.user_id,
            actor_role=principal.role.value,
            execution_id=exec_id_val,
            action_type=str(pa["action_type"]),
            params=params_dict,
            settings=settings,
            tier2_verifier=tier2,
            mode=settings.app_mode,
        )
    except ValueError as exc:
        msg.pending_action = {**pa, "status": "pending_confirmation"}
        db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception:
        msg.pending_action = {**pa, "status": "pending_confirmation"}
        db.commit()
        raise

    pa["status"] = str(outcome.get("status", "executed"))
    pa["result"] = outcome["detail"]
    pa.pop("confirmation_token", None)
    msg.pending_action = pa

    confirm_msg = ChatMessage(
        org_id=principal.org_id,
        session_id=session_id,
        role="assistant",
        content=str(outcome["detail"]),
        citations=[],
        pending_action=None,
        injection_flagged=False,
    )
    db.add(confirm_msg)
    db.commit()
    db.refresh(confirm_msg)
    return _msg_to_resp(confirm_msg)


@router.get(
    "/orgs/{org_id}/admin/showcase",
    summary="Admin Showcase replaying stored real runs (admin/analyst only, labelled Replay)",
)
def get_admin_showcase(
    principal: Annotated[OrgPrincipal, Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST))],
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[dict[str, Any]]:
    """Return stored executions strictly marked as replay=True (customer blocked with 403)."""
    rows = (
        db.execute(
            select(WorkflowExecution)
            .where(WorkflowExecution.org_id == principal.org_id)
            .order_by(WorkflowExecution.created_at.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    items: list[dict[str, Any]] = []
    for ex in rows:
        inc = db.execute(
            select(IncidentReport).where(
                IncidentReport.org_id == principal.org_id,
                IncidentReport.workflow_execution_id == ex.id,
            )
        ).scalar_one_or_none()
        items.append(
            {
                "execution_id": ex.id,
                "replay": True,
                "run_kind": str(ex.run_metadata.get("run_kind") or "customer"),
                "label": str(ex.run_metadata.get("run_kind") or "customer"),
                "mode": ex.mode,
                "topology": ex.topology,
                "protection_status": str(ex.run_metadata.get("protection_status") or ex.status),
                "has_incident": inc is not None,
                "incident_summary": inc.plain_summary if inc else None,
                "tokens_used": ex.tokens_used,
                "created_at": ex.created_at.isoformat(),
            }
        )
    return items


def _msg_to_resp(msg: ChatMessage) -> ChatMessageResponse:
    safe_action = dict(msg.pending_action) if isinstance(msg.pending_action, dict) else None
    return ChatMessageResponse(
        id=msg.id,
        session_id=msg.session_id,
        role=msg.role,
        content=msg.content,
        citations=list(msg.citations),
        pending_action=safe_action,
        injection_flagged=msg.injection_flagged,
        created_at=msg.created_at,
    )
