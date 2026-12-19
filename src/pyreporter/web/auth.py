"""In-memory web session management."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

from ..auth import generate_session_token

_SESSION_TTL = 86400
_PRUNE_EVERY = 300


@dataclass(slots=True)
class WebSession:
    token: str
    username: str
    created_at: float
    expires_at: float

    @property
    def expired(self) -> bool:
        return time.time() > self.expires_at


class SessionStore:
    def __init__(self, ttl: int = _SESSION_TTL) -> None:
        self._ttl = ttl
        self._sessions: dict[str, WebSession] = {}
        self._lock = asyncio.Lock()
        self._prune_task: asyncio.Task | None = None

    def start(self) -> None:
        if self._prune_task is None:
            self._prune_task = asyncio.create_task(self._prune_loop())

    def stop(self) -> None:
        if self._prune_task:
            self._prune_task.cancel()
            self._prune_task = None

    async def create(self, username: str) -> WebSession:
        now = time.time()
        sess = WebSession(
            token=generate_session_token(),
            username=username,
            created_at=now,
            expires_at=now + self._ttl,
        )
        async with self._lock:
            self._sessions[sess.token] = sess
        return sess

    async def get(self, token: str) -> WebSession | None:
        async with self._lock:
            sess = self._sessions.get(token)
        if sess and not sess.expired:
            return sess
        if sess:
            await self.revoke(token)
        return None

    async def revoke(self, token: str) -> None:
        async with self._lock:
            self._sessions.pop(token, None)

    async def get_from_request(self, req) -> WebSession | None:
        token = req.bearer_token() or req.cookie("pr_session")
        if not token:
            return None
        return await self.get(token)

    async def _prune_loop(self) -> None:
        while True:
            await asyncio.sleep(_PRUNE_EVERY)
            now = time.time()
            async with self._lock:
                expired = [t for t, s in self._sessions.items() if s.expires_at < now]
                for token in expired:
                    del self._sessions[token]
