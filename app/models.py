"""Pydantic v2 models and enums for Lost & Found Detective."""

from datetime import datetime, timezone
from enum import Enum
import re
from typing import Any
from pydantic import BaseModel, Field, field_validator, model_validator


_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sanitize_text(value: str) -> str:
    """Strip whitespace and control characters while preserving normal punctuation."""
    cleaned = _CONTROL_CHARS_RE.sub("", value)
    return cleaned.strip()


class ItemType(str, Enum):
    LOST = "lost"
    FOUND = "found"


class ItemCategory(str, Enum):
    ELECTRONICS = "electronics"
    WALLET_KEYS = "wallet_keys"
    BAG_LUGGAGE = "bag_luggage"
    JEWELRY_WATCH = "jewelry_watch"
    DOCUMENTS = "documents"
    CLOTHING = "clothing"
    ACCESSORIES = "accessories"
    PETS = "pets"
    OTHER = "other"


class ItemStatus(str, Enum):
    OPEN = "open"
    MATCHED = "matched"
    VERIFYING = "verifying"
    VERIFIED = "verified"
    RECOVERED = "recovered"


class VerificationDecision(str, Enum):
    VERIFIED = "verified"
    NEEDS_MORE_INFO = "needs_more_info"
    REJECTED = "rejected"


class AgentStepName(str, Enum):
    MATCHER = "matcher"
    VERIFIER = "verifier"
    JUDGE = "judge"
    NOTIFIER = "notifier"
    RECOVERY = "recovery"


class ItemCreate(BaseModel):
    """Validated input model for reporting a lost or found item."""

    item_type: ItemType
    title: str = Field(..., min_length=2, max_length=120)
    description: str = Field(..., min_length=5, max_length=1200)
    private_details: str | None = Field(default=None, max_length=800)
    category: ItemCategory
    occurred_at: datetime
    location_text: str = Field(..., min_length=2, max_length=200)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    reporter_name: str = Field(default="Alex Mercer", min_length=1, max_length=80)
    reporter_contact: str = Field(default="alex@example.com", min_length=3, max_length=120)
    image_base64: str | None = Field(default=None, max_length=3_200_000)

    @field_validator("title", "description", "location_text", "reporter_name", "reporter_contact")
    @classmethod
    def _clean_required_text(cls, v: str) -> str:
        cleaned = sanitize_text(v)
        if not cleaned:
            raise ValueError("Field cannot be empty")
        return cleaned

    @field_validator("private_details")
    @classmethod
    def _clean_optional_text(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = sanitize_text(v)
        return cleaned or None

    @field_validator("occurred_at")
    @classmethod
    def _ensure_utc(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            return v.replace(tzinfo=timezone.utc)
        return v.astimezone(timezone.utc)

    @model_validator(mode="after")
    def _validate_coordinates_pair(self) -> "ItemCreate":
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Both latitude and longitude must be provided together")
        return self


class ItemRecord(BaseModel):
    """Internal stored item representation (never expose private_details publicly)."""

    id: str
    item_type: ItemType
    title: str
    description: str
    private_details: str | None = None
    category: ItemCategory
    occurred_at: datetime
    location_text: str
    latitude: float | None = None
    longitude: float | None = None
    reporter_name: str
    reporter_contact: str
    image_data_url: str | None = None
    status: ItemStatus = ItemStatus.OPEN
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ItemPublic(BaseModel):
    """Public-safe item view. Redacts found-item private details & full description when unverified."""

    id: str
    item_type: ItemType
    title: str
    description: str
    has_private_details: bool = False
    category: ItemCategory
    occurred_at: datetime
    location_text: str
    latitude: float | None = None
    longitude: float | None = None
    reporter_name: str
    image_data_url: str | None = None
    status: ItemStatus
    created_at: datetime

    @classmethod
    def from_record(cls, record: ItemRecord, redact_found_details: bool = False) -> "ItemPublic":
        desc = record.description
        if redact_found_details and record.item_type == ItemType.FOUND and record.status not in {
            ItemStatus.VERIFIED,
            ItemStatus.RECOVERED,
        }:
            desc = "Details protected until ownership is verified."
        return cls(
            id=record.id,
            item_type=record.item_type,
            title=record.title,
            description=desc,
            has_private_details=bool(record.private_details),
            category=record.category,
            occurred_at=record.occurred_at,
            location_text=record.location_text,
            latitude=record.latitude,
            longitude=record.longitude,
            reporter_name=record.reporter_name,
            image_data_url=record.image_data_url if not redact_found_details or record.item_type == ItemType.LOST else None,
            status=record.status,
            created_at=record.created_at,
        )


class MatchScoreBreakdown(BaseModel):
    """Structured AI or fallback score output for a lost/found pair."""

    score: int = Field(..., ge=0, le=100)
    reasons: list[str] = Field(default_factory=list)
    matching_attributes: list[str] = Field(default_factory=list)
    mismatches: list[str] = Field(default_factory=list)
    source: str = "gemini"  # "gemini" | "fallback" | "cache"


class VerificationQuestion(BaseModel):
    """A single ownership verification question without any answer hint."""

    id: str
    prompt: str = Field(..., min_length=5, max_length=260)


class VerificationAnswerSubmission(BaseModel):
    """Claimant answers submitted to the Judge agent."""

    claimant_name: str = Field(default="Claimant", min_length=1, max_length=80)
    answers: list[str] = Field(..., min_length=1, max_length=5)

    @field_validator("claimant_name")
    @classmethod
    def _clean_name(cls, v: str) -> str:
        cleaned = sanitize_text(v)
        if not cleaned:
            raise ValueError("claimant_name cannot be empty")
        return cleaned

    @field_validator("answers")
    @classmethod
    def _clean_answers(cls, v: list[str]) -> list[str]:
        cleaned = [sanitize_text(a)[:400] for a in v]
        if any(not a for a in cleaned):
            raise ValueError("All verification answers must be non-empty")
        return cleaned


class JudgeEvaluation(BaseModel):
    """Structured output of the Judge agent."""

    confidence: int = Field(..., ge=0, le=100)
    decision: VerificationDecision
    rationale: str = Field(..., min_length=3, max_length=600)
    matched_clues: list[str] = Field(default_factory=list)
    missing_or_wrong_clues: list[str] = Field(default_factory=list)


class MatchRecord(BaseModel):
    """Stored match record linking a lost item and a found item."""

    id: str
    lost_item_id: str
    found_item_id: str
    score: int = Field(..., ge=0, le=100)
    distance_km: float | None = None
    reasons: list[str] = Field(default_factory=list)
    matching_attributes: list[str] = Field(default_factory=list)
    mismatches: list[str] = Field(default_factory=list)
    score_source: str = "gemini"
    status: ItemStatus = ItemStatus.MATCHED
    questions: list[VerificationQuestion] = Field(default_factory=list)
    # Private expected clues stored server-side ONLY; never serialized in MatchPublic.
    expected_clues: list[str] = Field(default_factory=list)
    submitted_answers: list[str] = Field(default_factory=list)
    judge_evaluation: JudgeEvaluation | None = None
    pickup_instructions: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class MatchPublic(BaseModel):
    """Public-safe match view with sensitive found-item details strictly withheld until verified."""

    id: str
    lost_item_id: str
    found_item_id: str
    lost_item_title: str
    found_item_title: str
    category: ItemCategory
    lost_location_text: str
    found_location_text: str
    score: int
    distance_km: float | None = None
    reasons: list[str]
    matching_attributes: list[str]
    mismatches: list[str]
    score_source: str
    status: ItemStatus
    questions: list[VerificationQuestion]
    judge_evaluation: JudgeEvaluation | None = None
    pickup_instructions: str | None = None
    created_at: datetime
    updated_at: datetime


class NotificationRecord(BaseModel):
    """In-app notification generated by the Notifier agent."""

    id: str
    recipient_role: str  # "owner" | "finder"
    recipient_name: str
    recipient_contact: str
    match_id: str
    title: str
    message: str
    email_preview: str
    read: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AgentTimelineEvent(BaseModel):
    """Visible audit log event for each agentic workflow step."""

    id: str
    agent: AgentStepName
    action: str
    summary: str
    item_id: str | None = None
    match_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
