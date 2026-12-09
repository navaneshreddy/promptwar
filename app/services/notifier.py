"""Notifier agent & Recovery lifecycle handler."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import uuid

from app.models import (
    AgentStepName,
    AgentTimelineEvent,
    ItemRecord,
    ItemStatus,
    MatchRecord,
    NotificationRecord,
)
from app.services.store import DataStore

logger = logging.getLogger(__name__)


class NotifierAgent:
    """Creates in-app + email-style recovery notifications and completes recovery handoff."""

    def __init__(self, store: DataStore) -> None:
        self.store = store

    def notify_verified_match(
        self,
        match: MatchRecord,
        lost_item: ItemRecord,
        found_item: ItemRecord,
        claimant_name: str,
    ) -> MatchRecord:
        """Notify both owner and finder with safe pickup coordination details."""
        handoff_code = match.id[-6:].upper()
        pickup_instructions = (
            f"Meet during daylight at a staffed help desk or security counter near "
            f"{found_item.location_text}. Share handoff code #{handoff_code} to confirm recovery."
        )

        owner_email = (
            f"To: {lost_item.reporter_contact}\n"
            f"Subject: [Lost & Found Detective] Ownership Verified for '{lost_item.title}'\n\n"
            f"Hi {lost_item.reporter_name},\n"
            f"Your ownership of '{found_item.title}' was verified.\n"
            f"Finder contact: {found_item.reporter_name} ({found_item.reporter_contact})\n"
            f"Pickup guidance: {pickup_instructions}\n"
        )
        finder_email = (
            f"To: {found_item.reporter_contact}\n"
            f"Subject: [Lost & Found Detective] Verified Owner Found for '{found_item.title}'\n\n"
            f"Hi {found_item.reporter_name},\n"
            f"{claimant_name} passed AI ownership verification for '{found_item.title}'.\n"
            f"Owner contact: {lost_item.reporter_name} ({lost_item.reporter_contact})\n"
            f"Pickup guidance: {pickup_instructions}\n"
        )

        logger.info("Simulated Email Dispatch [OWNER]:\n%s", owner_email)
        logger.info("Simulated Email Dispatch [FINDER]:\n%s", finder_email)

        self.store.save_notification(
            NotificationRecord(
                id=f"ntf_{uuid.uuid4().hex[:10]}",
                recipient_role="owner",
                recipient_name=lost_item.reporter_name,
                recipient_contact=lost_item.reporter_contact,
                match_id=match.id,
                title=f"Ownership Verified: {lost_item.title}",
                message=f"Verified! Coordinate pickup with {found_item.reporter_name}. {pickup_instructions}",
                email_preview=owner_email,
            )
        )
        self.store.save_notification(
            NotificationRecord(
                id=f"ntf_{uuid.uuid4().hex[:10]}",
                recipient_role="finder",
                recipient_name=found_item.reporter_name,
                recipient_contact=found_item.reporter_contact,
                match_id=match.id,
                title=f"Verified Owner Ready for Pickup: {found_item.title}",
                message=f"{claimant_name} verified ownership. {pickup_instructions}",
                email_preview=finder_email,
            )
        )

        updated = match.model_copy(
            update={
                "pickup_instructions": pickup_instructions,
                "updated_at": datetime.now(timezone.utc),
            }
        )
        self.store.save_match(updated)

        self.store.add_timeline_event(
            AgentTimelineEvent(
                id=f"evt_{uuid.uuid4().hex[:10]}",
                agent=AgentStepName.NOTIFIER,
                action="notifications_dispatched",
                summary=f"Notified both {lost_item.reporter_name} and {found_item.reporter_name} with handoff code #{handoff_code}.",
                item_id=lost_item.id,
                match_id=match.id,
                metadata={"handoff_code": handoff_code},
            )
        )
        return updated

    def mark_recovered(self, match: MatchRecord) -> MatchRecord:
        """Complete recovery lifecycle for verified match and both linked items."""
        if match.status not in {ItemStatus.VERIFIED, ItemStatus.RECOVERED}:
            raise ValueError("Match must be verified before marking as recovered")

        lost_item = self.store.get_item(match.lost_item_id)
        found_item = self.store.get_item(match.found_item_id)
        now = datetime.now(timezone.utc)

        if match.status == ItemStatus.RECOVERED:
            return match

        updated = match.model_copy(update={"status": ItemStatus.RECOVERED, "updated_at": now})
        self.store.save_match(updated)

        if lost_item:
            self.store.save_item(lost_item.model_copy(update={"status": ItemStatus.RECOVERED}))
        if found_item:
            self.store.save_item(found_item.model_copy(update={"status": ItemStatus.RECOVERED}))

        self.store.add_timeline_event(
            AgentTimelineEvent(
                id=f"evt_{uuid.uuid4().hex[:10]}",
                agent=AgentStepName.RECOVERY,
                action="item_recovered",
                summary=f"Recovery confirmed for match {match.id}; lifecycle closed as RECOVERED.",
                item_id=match.lost_item_id,
                match_id=match.id,
            )
        )
        return updated
