"""Storage layer supporting Google Cloud Firestore with automatic in-memory fallback."""

from __future__ import annotations

from datetime import datetime
import logging
import threading
from typing import Any

from app.models import (
    AgentTimelineEvent,
    ItemRecord,
    ItemType,
    MatchRecord,
    MatchScoreBreakdown,
    NotificationRecord,
)

logger = logging.getLogger(__name__)


class DataStore:
    """Thread-safe unified store backed by Firestore (when available) + in-memory cache."""

    def __init__(
        self,
        project_id: str | None = None,
        collection_prefix: str = "lfd_",
        enable_firestore: bool = True,
    ) -> None:
        self._lock = threading.RLock()
        self._items: dict[str, ItemRecord] = {}
        self._matches: dict[str, MatchRecord] = {}
        self._notifications: dict[str, NotificationRecord] = {}
        self._timeline: list[AgentTimelineEvent] = []
        self._score_cache: dict[str, MatchScoreBreakdown] = {}
        self._prefix = collection_prefix
        self._firestore = None
        self.backend_name = "memory"

        if enable_firestore and project_id:
            try:
                from google.cloud import firestore  # type: ignore

                self._firestore = firestore.Client(project=project_id)
                self.backend_name = "firestore"
                self._hydrate_from_firestore()
                logger.info("Initialized Firestore store for project=%s", project_id)
            except Exception as exc:  # pragma: no cover - fallback when GCP creds absent
                logger.warning("Firestore unavailable (%s); falling back to in-memory store", exc)
                self._firestore = None
                self.backend_name = "memory"

    def _hydrate_from_firestore(self) -> None:
        if not self._firestore:
            return
        try:
            for doc in self._firestore.collection(f"{self._prefix}items").stream():
                data = doc.to_dict()
                if data:
                    self._items[doc.id] = ItemRecord.model_validate(data)
            for doc in self._firestore.collection(f"{self._prefix}matches").stream():
                data = doc.to_dict()
                if data:
                    self._matches[doc.id] = MatchRecord.model_validate(data)
            for doc in self._firestore.collection(f"{self._prefix}notifications").stream():
                data = doc.to_dict()
                if data:
                    self._notifications[doc.id] = NotificationRecord.model_validate(data)
            for doc in self._firestore.collection(f"{self._prefix}timeline").stream():
                data = doc.to_dict()
                if data:
                    self._timeline.append(AgentTimelineEvent.model_validate(data))
            self._timeline.sort(key=lambda e: e.created_at)
        except Exception as exc:  # pragma: no cover
            logger.warning("Failed hydrating from Firestore (%s); continuing with memory", exc)
            self._firestore = None
            self.backend_name = "memory"

    def _persist(self, collection: str, doc_id: str, payload: dict[str, Any]) -> None:
        if not self._firestore:
            return
        try:
            self._firestore.collection(f"{self._prefix}{collection}").document(doc_id).set(payload)
        except Exception as exc:  # pragma: no cover
            logger.warning("Firestore write failed for %s/%s: %s", collection, doc_id, exc)

    def clear(self) -> None:
        """Reset all in-memory data (used for tests and demo reset)."""
        with self._lock:
            self._items.clear()
            self._matches.clear()
            self._notifications.clear()
            self._timeline.clear()
            self._score_cache.clear()

    # ---- Items ----
    def save_item(self, item: ItemRecord) -> ItemRecord:
        with self._lock:
            self._items[item.id] = item
            self._persist("items", item.id, item.model_dump(mode="json"))
            return item

    def get_item(self, item_id: str) -> ItemRecord | None:
        with self._lock:
            return self._items.get(item_id)

    def list_items(self, item_type: ItemType | None = None) -> list[ItemRecord]:
        with self._lock:
            items = list(self._items.values())
            if item_type is not None:
                items = [i for i in items if i.item_type == item_type]
            items.sort(key=lambda i: i.created_at, reverse=True)
            return items

    # ---- Matches ----
    def save_match(self, match: MatchRecord) -> MatchRecord:
        with self._lock:
            self._matches[match.id] = match
            self._persist("matches", match.id, match.model_dump(mode="json"))
            return match

    def get_match(self, match_id: str) -> MatchRecord | None:
        with self._lock:
            return self._matches.get(match_id)

    def find_match_by_pair(self, lost_id: str, found_id: str) -> MatchRecord | None:
        with self._lock:
            for match in self._matches.values():
                if match.lost_item_id == lost_id and match.found_item_id == found_id:
                    return match
            return None

    def list_matches(self) -> list[MatchRecord]:
        with self._lock:
            matches = list(self._matches.values())
            matches.sort(key=lambda m: (m.score, m.updated_at), reverse=True)
            return matches

    # ---- AI Score Cache ----
    @staticmethod
    def pair_cache_key(lost_id: str, found_id: str, lost_ts: datetime, found_ts: datetime) -> str:
        return f"{lost_id}:{found_id}:{lost_ts.isoformat()}:{found_ts.isoformat()}"

    def get_cached_score(self, cache_key: str) -> MatchScoreBreakdown | None:
        with self._lock:
            cached = self._score_cache.get(cache_key)
            if cached is not None:
                return cached.model_copy(update={"source": "cache"})
            return None

    def set_cached_score(self, cache_key: str, breakdown: MatchScoreBreakdown) -> None:
        with self._lock:
            self._score_cache[cache_key] = breakdown
            self._persist("score_cache", cache_key.replace(":", "_"), breakdown.model_dump(mode="json"))

    # ---- Notifications ----
    def save_notification(self, notification: NotificationRecord) -> NotificationRecord:
        with self._lock:
            self._notifications[notification.id] = notification
            self._persist("notifications", notification.id, notification.model_dump(mode="json"))
            return notification

    def list_notifications(self) -> list[NotificationRecord]:
        with self._lock:
            items = list(self._notifications.values())
            items.sort(key=lambda n: n.created_at, reverse=True)
            return items

    def mark_notification_read(self, notification_id: str) -> NotificationRecord | None:
        with self._lock:
            notif = self._notifications.get(notification_id)
            if not notif:
                return None
            updated = notif.model_copy(update={"read": True})
            self._notifications[notification_id] = updated
            self._persist("notifications", notification_id, updated.model_dump(mode="json"))
            return updated

    # ---- Timeline ----
    def add_timeline_event(self, event: AgentTimelineEvent) -> AgentTimelineEvent:
        with self._lock:
            self._timeline.append(event)
            self._persist("timeline", event.id, event.model_dump(mode="json"))
            return event

    def list_timeline(self, limit: int = 100) -> list[AgentTimelineEvent]:
        with self._lock:
            events = sorted(self._timeline, key=lambda e: e.created_at, reverse=True)
            return events[:limit]
