"""Judge agent: evaluates claimant answers against private found-item clues."""

from __future__ import annotations

from datetime import datetime, timezone
import uuid

from app.models import (
    AgentStepName,
    AgentTimelineEvent,
    ItemStatus,
    MatchRecord,
    VerificationAnswerSubmission,
    VerificationDecision,
)
from app.services.gemini_client import GeminiAgentClient
from app.services.notifier import NotifierAgent
from app.services.store import DataStore


class JudgeAgent:
    """Evaluates verification responses and routes verified matches to the Notifier agent."""

    def __init__(
        self,
        store: DataStore,
        gemini: GeminiAgentClient,
        notifier: NotifierAgent,
    ) -> None:
        self.store = store
        self.gemini = gemini
        self.notifier = notifier

    def evaluate_claim(
        self,
        match: MatchRecord,
        submission: VerificationAnswerSubmission,
    ) -> MatchRecord:
        """Run Judge evaluation and trigger Notifier if ownership is verified."""
        lost_item = self.store.get_item(match.lost_item_id)
        found_item = self.store.get_item(match.found_item_id)
        if not lost_item or not found_item:
            raise ValueError("Linked lost or found item no longer exists")

        evaluation = self.gemini.evaluate_answers(
            found_item=found_item,
            questions=match.questions,
            expected_clues=match.expected_clues,
            answers=submission.answers,
        )

        now = datetime.now(timezone.utc)
        if evaluation.decision == VerificationDecision.VERIFIED:
            next_status = ItemStatus.VERIFIED
        elif evaluation.decision == VerificationDecision.NEEDS_MORE_INFO:
            next_status = ItemStatus.VERIFYING
        else:
            next_status = ItemStatus.MATCHED

        updated_match = match.model_copy(
            update={
                "submitted_answers": submission.answers,
                "judge_evaluation": evaluation,
                "status": next_status,
                "updated_at": now,
            }
        )
        self.store.save_match(updated_match)

        self.store.save_item(lost_item.model_copy(update={"status": next_status}))
        self.store.save_item(found_item.model_copy(update={"status": next_status}))

        self.store.add_timeline_event(
            AgentTimelineEvent(
                id=f"evt_{uuid.uuid4().hex[:10]}",
                agent=AgentStepName.JUDGE,
                action=f"verdict_{evaluation.decision.value}",
                summary=(
                    f"Judge verdict for {submission.claimant_name}: {evaluation.decision.value} "
                    f"(confidence {evaluation.confidence}/100)."
                ),
                item_id=lost_item.id,
                match_id=updated_match.id,
                metadata={
                    "confidence": evaluation.confidence,
                    "decision": evaluation.decision.value,
                },
            )
        )

        if evaluation.decision == VerificationDecision.VERIFIED:
            updated_match = self.notifier.notify_verified_match(
                match=updated_match,
                lost_item=lost_item,
                found_item=found_item,
                claimant_name=submission.claimant_name,
            )

        return updated_match
