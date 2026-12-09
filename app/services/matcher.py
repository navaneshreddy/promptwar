"""Matcher agent: cheap pre-filter + cached Gemini multimodal scoring."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import uuid

from app.config import Settings
from app.models import (
    AgentStepName,
    AgentTimelineEvent,
    ItemCategory,
    ItemRecord,
    ItemStatus,
    ItemType,
    MatchRecord,
)
from app.services.gemini_client import GeminiAgentClient
from app.services.geo import haversine_km
from app.services.store import DataStore

logger = logging.getLogger(__name__)


class MatcherAgent:
    """Finds and ranks candidate matches automatically when an item is reported."""

    def __init__(self, store: DataStore, gemini: GeminiAgentClient, settings: Settings) -> None:
        self.store = store
        self.gemini = gemini
        self.settings = settings

    def prefilter_candidates(
        self,
        new_item: ItemRecord,
        opposite_items: list[ItemRecord],
    ) -> list[tuple[ItemRecord, float | None]]:
        """Cheaply filter opposite-type items by status, category, time window, and haversine distance."""
        shortlisted: list[tuple[float, ItemRecord, float | None]] = []
        max_seconds = self.settings.prefilter_max_days * 86400

        for candidate in opposite_items:
            if candidate.id == new_item.id:
                continue
            if candidate.status == ItemStatus.RECOVERED:
                continue

            # Category pre-filter (exact match, or either marked 'other')
            if (
                candidate.category != new_item.category
                and candidate.category != ItemCategory.OTHER
                and new_item.category != ItemCategory.OTHER
            ):
                continue

            # Time window pre-filter
            time_diff_sec = abs((candidate.occurred_at - new_item.occurred_at).total_seconds())
            if time_diff_sec > max_seconds:
                continue

            # Haversine distance pre-filter when both coordinates exist
            distance_km: float | None = None
            if (
                new_item.latitude is not None
                and new_item.longitude is not None
                and candidate.latitude is not None
                and candidate.longitude is not None
            ):
                distance_km = haversine_km(
                    new_item.latitude,
                    new_item.longitude,
                    candidate.latitude,
                    candidate.longitude,
                )
                if distance_km > self.settings.prefilter_max_distance_km:
                    continue

            # Heuristic rank key: lower is better (same category, closer time, closer distance)
            cat_penalty = 0.0 if candidate.category == new_item.category else 100.0
            dist_penalty = distance_km if distance_km is not None else 15.0
            time_penalty = time_diff_sec / 3600.0
            rank_key = cat_penalty + dist_penalty + (time_penalty * 0.25)
            shortlisted.append((rank_key, candidate, distance_km))

        shortlisted.sort(key=lambda row: row[0])
        return [
            (candidate, distance_km)
            for _, candidate, distance_km in shortlisted[: self.settings.prefilter_max_candidates]
        ]

    def run_for_item(self, new_item: ItemRecord) -> list[MatchRecord]:
        """Run pre-filter and cached multimodal scoring against opposite-type items."""
        opposite_type = ItemType.FOUND if new_item.item_type == ItemType.LOST else ItemType.LOST
        opposite_items = self.store.list_items(item_type=opposite_type)
        candidates = self.prefilter_candidates(new_item, opposite_items)

        created_or_updated: list[MatchRecord] = []
        cache_hits = 0
        ai_calls = 0

        for candidate, distance_km in candidates:
            lost_item = new_item if new_item.item_type == ItemType.LOST else candidate
            found_item = candidate if new_item.item_type == ItemType.LOST else new_item

            cache_key = self.store.pair_cache_key(
                lost_item.id,
                found_item.id,
                lost_item.created_at,
                found_item.created_at,
            )
            breakdown = self.store.get_cached_score(cache_key)
            if breakdown is not None:
                cache_hits += 1
            else:
                breakdown = self.gemini.score_pair(lost_item, found_item, distance_km)
                self.store.set_cached_score(cache_key, breakdown)
                ai_calls += 1

            if breakdown.score < 35:
                continue

            existing = self.store.find_match_by_pair(lost_item.id, found_item.id)
            now = datetime.now(timezone.utc)
            if existing:
                match = existing.model_copy(
                    update={
                        "score": breakdown.score,
                        "distance_km": distance_km,
                        "reasons": breakdown.reasons,
                        "matching_attributes": breakdown.matching_attributes,
                        "mismatches": breakdown.mismatches,
                        "score_source": breakdown.source,
                        "updated_at": now,
                    }
                )
            else:
                match = MatchRecord(
                    id=f"mat_{uuid.uuid4().hex[:10]}",
                    lost_item_id=lost_item.id,
                    found_item_id=found_item.id,
                    score=breakdown.score,
                    distance_km=distance_km,
                    reasons=breakdown.reasons,
                    matching_attributes=breakdown.matching_attributes,
                    mismatches=breakdown.mismatches,
                    score_source=breakdown.source,
                    status=ItemStatus.MATCHED,
                    created_at=now,
                    updated_at=now,
                )

            self.store.save_match(match)
            if lost_item.status == ItemStatus.OPEN:
                self.store.save_item(lost_item.model_copy(update={"status": ItemStatus.MATCHED}))
            if found_item.status == ItemStatus.OPEN:
                self.store.save_item(found_item.model_copy(update={"status": ItemStatus.MATCHED}))
            created_or_updated.append(match)

        created_or_updated.sort(key=lambda m: m.score, reverse=True)
        top_score = created_or_updated[0].score if created_or_updated else 0
        self.store.add_timeline_event(
            AgentTimelineEvent(
                id=f"evt_{uuid.uuid4().hex[:10]}",
                agent=AgentStepName.MATCHER,
                action="candidate_matching",
                summary=(
                    f"Pre-filtered {len(opposite_items)} opposite items to {len(candidates)} candidate(s); "
                    f"recorded {len(created_or_updated)} match(es) (top score {top_score}/100)."
                ),
                item_id=new_item.id,
                match_id=created_or_updated[0].id if created_or_updated else None,
                metadata={
                    "shortlisted": len(candidates),
                    "matches_found": len(created_or_updated),
                    "ai_calls": ai_calls,
                    "cache_hits": cache_hits,
                },
            )
        )
        return created_or_updated
