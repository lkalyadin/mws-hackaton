"""In-process брокер SSE-событий: один процесс uvicorn, один словарь подписчиков."""

from __future__ import annotations

import asyncio
from collections import defaultdict


class Broker:
    def __init__(self) -> None:
        self._subs: dict[int, set[asyncio.Queue]] = defaultdict(set)

    def subscribe(self, attempt_id: int) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue()
        self._subs[attempt_id].add(queue)
        return queue

    def unsubscribe(self, attempt_id: int, queue: asyncio.Queue) -> None:
        self._subs[attempt_id].discard(queue)
        if not self._subs[attempt_id]:
            self._subs.pop(attempt_id, None)

    async def publish(self, attempt_id: int, event: str, data: dict) -> None:
        for queue in list(self._subs.get(attempt_id, ())):
            await queue.put((event, data))


broker = Broker()
