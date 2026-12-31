"""Multilingual foundation endpoints: supported languages and user preference persistence."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.entities import UserProfile
from app.security.auth import AuthenticatedUser, get_current_user

router = APIRouter(tags=["multilingual"])

SupportedLanguageCode = Literal["en", "te", "hi", "ta"]


class SupportedLanguageItem(BaseModel):
    """Public metadata for one supported UI/explanation/speech language."""

    code: SupportedLanguageCode
    name: str
    native_name: str
    speech_locale: str
    font_family: str


class LanguagePreferenceRequest(BaseModel):
    """Request payload for updating the authenticated user's interface language."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    language: SupportedLanguageCode


class LanguagePreferenceResponse(BaseModel):
    """Confirmed persisted language preference."""

    user_id: str
    preferred_language: SupportedLanguageCode


SUPPORTED_LANGUAGES: tuple[SupportedLanguageItem, ...] = (
    SupportedLanguageItem(
        code="en",
        name="English",
        native_name="English",
        speech_locale="en-IN",
        font_family="Inter",
    ),
    SupportedLanguageItem(
        code="te",
        name="Telugu",
        native_name="\u0c24\u0c46\u0c32\u0c41\u0c17\u0c41",
        speech_locale="te-IN",
        font_family="Noto Sans Telugu",
    ),
    SupportedLanguageItem(
        code="hi",
        name="Hindi",
        native_name="\u0939\u093f\u0928\u094d\u0926\u0940",
        speech_locale="hi-IN",
        font_family="Noto Sans Devanagari",
    ),
    SupportedLanguageItem(
        code="ta",
        name="Tamil",
        native_name="\u0ba4\u0bae\u0bbf\u0bb4\u0bcd",
        speech_locale="ta-IN",
        font_family="Noto Sans Tamil",
    ),
)


@router.get(
    "/languages",
    response_model=list[SupportedLanguageItem],
    summary="List supported AgentGuard interface, explanation, and speech languages",
)
def list_supported_languages() -> list[SupportedLanguageItem]:
    """Return all 4 supported languages with native script labels and BCP-47 speech locales."""
    return list(SUPPORTED_LANGUAGES)


@router.put(
    "/auth/language",
    response_model=LanguagePreferenceResponse,
    summary="Persist the authenticated user's preferred UI language",
)
def update_user_language(
    body: LanguagePreferenceRequest,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> LanguagePreferenceResponse:
    """Save preferred_language ('en', 'te', 'hi', 'ta') on the caller's UserProfile row."""
    profile = db.get(UserProfile, user.user_id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User profile not found.",
        )
    profile.preferred_language = body.language
    db.commit()
    return LanguagePreferenceResponse(
        user_id=profile.id,
        preferred_language=body.language,
    )
