"""Application dependency container wiring stores, AI client, and agents."""

from __future__ import annotations

from fastapi import Request

from app.config import Settings, get_settings
from app.services.gemini_client import GeminiAgentClient
from app.services.judge import JudgeAgent
from app.services.matcher import MatcherAgent
from app.services.notifier import NotifierAgent
from app.services.rate_limiter import SlidingWindowRateLimiter
from app.services.store import DataStore
from app.services.verifier import VerifierAgent


class AppServices:
    """Container holding singleton service and agent instances for the app."""

    def __init__(
        self,
        settings: Settings | None = None,
        store: DataStore | None = None,
        gemini: GeminiAgentClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.store = store or DataStore(
            project_id=self.settings.google_cloud_project,
            collection_prefix=self.settings.firestore_collection_prefix,
        )
        self.gemini = gemini or GeminiAgentClient(self.settings)
        self.notifier = NotifierAgent(self.store)
        self.matcher = MatcherAgent(self.store, self.gemini, self.settings)
        self.verifier = VerifierAgent(self.store, self.gemini)
        self.judge = JudgeAgent(self.store, self.gemini, self.notifier)
        self.rate_limiter = SlidingWindowRateLimiter(
            max_requests=self.settings.ai_rate_limit_max,
            window_seconds=self.settings.ai_rate_limit_window_sec,
        )


def get_services(request: Request) -> AppServices:
    """FastAPI dependency returning the AppServices container."""
    return request.app.state.services
