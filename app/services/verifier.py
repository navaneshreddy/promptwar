"""Verifier agent: generates 3 secret-safe ownership verification questions."""

from __future__ import annotations

from datetime import datetime, timezone
import uuid

from app.models import (
    AgentStepName,
    AgentTimelineEvent,
    ItemStatus,
    MatchRecord,
)
from app.services.gemini_client import GeminiAgentClient
from app.services.store import DataStore


class VerifierAgent:
    """Generates 3 non-leaking verification questions for a matched item pair."""

    def __init__(self, store: DataStore, gemini: GeminiAgentClient) -> None:
        self.store = store
        self.gemini = gemini

    def start_verification(self, match: MatchRecord) -> MatchRecord:
        """Create 3 ownership questions without exposing private found-item details."""
        lost_item = self.store.get_item(match.lost_item_id)
        found_item = self.store.get_item(match.found_item_id)
        if not lost_item or not found_item:
            raise ValueError("Linked lost or found item no longer exists")

        if match.questions and match.status == ItemStatus.VERIFYING:
            return match

        questions, expected_clues = self.gemini.generate_verification_questions(lost_item, found_item)
        now = datetime.now(timezone.utc)

        updated_match = match.model_copy(
            update={
                "questions": questions,
                "expected_clues": expected_clues,
                "status": ItemStatus.VERIFYING,
                "updated_at": now,
            }
        )
        self.store.save_match(updated_match)

        if lost_item.status in {ItemStatus.OPEN, ItemStatus.MATCHED}:
            self.store.save_item(lost_item.model_copy(update={"status": ItemStatus.VERIFYING}))
        if found_item.status in {ItemStatus.OPEN, ItemStatus.MATCHED}:
            self.store.save_item(found_item.model_copy(update={"status": ItemStatus.VERIFYING}))

        self.store.add_timeline_event(
            AgentTimelineEvent(
                id=f"evt_{uuid.uuid4().hex[:10]}",
                agent=AgentStepName.VERIFIER,
                action="questions_generated",
                summary=f"Generated {len(questions)} ownership-verification questions without revealing private item clues.",
                item_id=lost_item.id,
                match_id=updated_match.id,
                metadata={"question_count": len(questions)},
            )
        )
        return updated_match
