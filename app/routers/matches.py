"""Matches, verification, judge evaluation, notifications, timeline, and recovery routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.dependencies import AppServices, get_services
from app.models import (
    AgentTimelineEvent,
    MatchPublic,
    MatchRecord,
    NotificationRecord,
    VerificationAnswerSubmission,
)
from app.services.rate_limiter import client_ip_from_request

router = APIRouter(prefix="/api", tags=["workflow"])


def to_match_public(match: MatchRecord, services: AppServices) -> MatchPublic:
    """Convert internal MatchRecord to MatchPublic without leaking private clues."""
    lost_item = services.store.get_item(match.lost_item_id)
    found_item = services.store.get_item(match.found_item_id)
    return MatchPublic(
        id=match.id,
        lost_item_id=match.lost_item_id,
        found_item_id=match.found_item_id,
        lost_item_title=lost_item.title if lost_item else "Lost item",
        found_item_title=found_item.title if found_item else "Found item",
        category=lost_item.category if lost_item else (found_item.category if found_item else "other"),
        lost_location_text=lost_item.location_text if lost_item else "Unknown",
        found_location_text=found_item.location_text if found_item else "Unknown",
        score=match.score,
        distance_km=match.distance_km,
        reasons=match.reasons,
        matching_attributes=match.matching_attributes,
        mismatches=match.mismatches,
        score_source=match.score_source,
        status=match.status,
        questions=match.questions,
        judge_evaluation=match.judge_evaluation,
        pickup_instructions=match.pickup_instructions,
        created_at=match.created_at,
        updated_at=match.updated_at,
    )


def _require_match(match_id: str, services: AppServices) -> MatchRecord:
    match = services.store.get_match(match_id)
    if not match:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Match not found")
    return match


@router.get("/matches", response_model=list[MatchPublic])
def list_matches(services: AppServices = Depends(get_services)) -> list[MatchPublic]:
    """List ranked candidate matches."""
    return [to_match_public(m, services) for m in services.store.list_matches()]


@router.post("/matches/{match_id}/verify", response_model=MatchPublic)
def start_verification(
    match_id: str,
    request: Request,
    services: AppServices = Depends(get_services),
) -> MatchPublic:
    """Invoke the Verifier agent to generate 3 secret-safe ownership questions."""
    services.rate_limiter.check(client_ip_from_request(request))
    match = _require_match(match_id, services)
    try:
        updated = services.verifier.start_verification(match)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return to_match_public(updated, services)


@router.post("/matches/{match_id}/judge", response_model=MatchPublic)
def judge_verification(
    match_id: str,
    submission: VerificationAnswerSubmission,
    request: Request,
    services: AppServices = Depends(get_services),
) -> MatchPublic:
    """Invoke the Judge agent to evaluate claimant answers and notify on verification."""
    services.rate_limiter.check(client_ip_from_request(request))
    match = _require_match(match_id, services)
    if not match.questions:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Verification questions must be generated before submitting answers",
        )
    try:
        updated = services.judge.evaluate_claim(match, submission)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return to_match_public(updated, services)


@router.post("/matches/{match_id}/recover", response_model=MatchPublic)
def recover_match(
    match_id: str,
    services: AppServices = Depends(get_services),
) -> MatchPublic:
    """Mark a verified match and both linked items as recovered."""
    match = _require_match(match_id, services)
    try:
        updated = services.notifier.mark_recovered(match)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return to_match_public(updated, services)


@router.get("/notifications", response_model=list[NotificationRecord])
def list_notifications(services: AppServices = Depends(get_services)) -> list[NotificationRecord]:
    """Return notifications created by the Notifier agent."""
    return services.store.list_notifications()


@router.post("/notifications/{notification_id}/read", response_model=NotificationRecord)
def mark_read(
    notification_id: str,
    services: AppServices = Depends(get_services),
) -> NotificationRecord:
    """Mark a notification as read."""
    notif = services.store.mark_notification_read(notification_id)
    if not notif:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")
    return notif


@router.get("/timeline", response_model=list[AgentTimelineEvent])
def list_timeline(services: AppServices = Depends(get_services)) -> list[AgentTimelineEvent]:
    """Return the visible agentic workflow timeline."""
    return services.store.list_timeline()
