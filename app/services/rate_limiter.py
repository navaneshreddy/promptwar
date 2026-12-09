"""In-memory sliding-window rate limiter for AI-triggering endpoints."""

from collections import defaultdict, deque
import threading
import time
from fastapi import HTTPException, Request, status


class SlidingWindowRateLimiter:
    """Thread-safe per-client sliding-window rate limiter."""

    def __init__(self, max_requests: int = 30, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        """Record a request for key or raise HTTP 429 if limit exceeded."""
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._buckets[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Rate limit exceeded for AI operations. Please wait a moment and retry.",
                )
            bucket.append(now)

    def reset(self) -> None:
        """Clear tracked buckets (useful for tests)."""
        with self._lock:
            self._buckets.clear()


def client_ip_from_request(request: Request) -> str:
    """Extract client identifier cleanly."""
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"
