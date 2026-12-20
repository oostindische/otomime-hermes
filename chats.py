"""Which Hermes chat (and so which Hermes session) an utterance belongs to.

A chat is retired after 30 minutes with no utterance, or after an approval that did not end in "once": Hermes refuses
the same outcome for the rest of a session once it was denied. Pure: no Hermes imports."""
from __future__ import annotations

import datetime
import time
from typing import Callable

IDLE_ROTATE_S = 1800


class Chats:
    def __init__(self, clock: Callable[[], float] = time.time):
        self._clock = clock
        self._current: str | None = None
        self._used: set[str] = set()
        self._last_utterance: float | None = None

    def current(self) -> str:
        if self._current is None:
            self._current = self._new_id()
        return self._current

    def for_utterance(self) -> str:
        now = self._clock()
        if self._last_utterance is not None and now - self._last_utterance > IDLE_ROTATE_S:
            self._current = None
        self._last_utterance = now
        return self.current()

    def retire(self, chat_id: str) -> None:
        if chat_id == self._current:
            self._current = None

    def _new_id(self) -> str:
        stamp = datetime.datetime.fromtimestamp(self._clock(), datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
        chat_id, n = f"oto-{stamp}", 2
        while chat_id in self._used:
            chat_id, n = f"oto-{stamp}-{n}", n + 1
        self._used.add(chat_id)
        return chat_id
