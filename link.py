"""The soul side of the soul socket: dial Otomime for Mac, say hello, redial after a loss, and match tool calls to
their results. Pure asyncio, no Hermes imports."""
from __future__ import annotations

import asyncio
import itertools
import logging
import threading
from typing import Awaitable, Callable, Sequence

from .protocol import MAX_LINE_BYTES, FrameTooLong, decode, encode, hello

REDIAL_DELAYS = (1.0, 2.0, 4.0, 10.0)
_FINAL_BYES = ("replaced", "protocol_mismatch")

log = logging.getLogger("otomime")


class LinkLost(Exception):
    """There is no link to the Mac app, or it dropped while a request waited."""


class SoulLink:
    def __init__(self, socket_path: str, version: str, on_frame: Callable[[dict], Awaitable[None]],
                 delays: Sequence[float] = REDIAL_DELAYS,
                 on_lost: Callable[[], Awaitable[None]] | None = None):
        self._path = socket_path
        self._version = version
        self._on_frame = on_frame
        self._on_lost = on_lost
        self._delays = tuple(delays)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_thread: int | None = None
        self._task: asyncio.Task | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._pending: dict[str, asyncio.Future] = {}
        self._ids = itertools.count(1)
        self._outbox: asyncio.Queue | None = None
        self._pump: asyncio.Task | None = None
        self._stopping = False
        self.linked = False
        self.welcome: dict | None = None
        self.stopped_reason: str | None = None

    def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._loop_thread = threading.get_ident()
        self._outbox = asyncio.Queue()
        self._task = self._loop.create_task(self._run())

    async def stop(self) -> None:
        self._stopping = True
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._drop()

    async def send(self, frame: dict) -> bool:
        """Queue behind every earlier send or post, and wait until it is written."""
        if not self.linked or self._outbox is None:
            return False
        written = asyncio.get_running_loop().create_future()
        self._outbox.put_nowait((frame, written))
        return await written

    async def request(self, frame: dict, timeout_s: float) -> dict:
        if not self.linked:
            raise LinkLost()
        request_id = f"k{next(self._ids)}"
        frame = {**frame, "id": request_id}
        future = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        try:
            if not await self._write(frame):
                raise LinkLost()
            return await asyncio.wait_for(future, timeout_s)
        finally:
            self._pending.pop(request_id, None)

    def post(self, frame: dict) -> None:
        """Send from any thread, without waiting. Does nothing before start()."""
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        if threading.get_ident() == self._loop_thread:
            self._post_on_loop(frame)
        else:
            loop.call_soon_threadsafe(self._post_on_loop, frame)

    def request_blocking(self, frame: dict, timeout_s: float) -> dict:
        """request() from a thread that is not the link's loop (a Hermes tool handler)."""
        loop = self._loop
        if loop is None or loop.is_closed():
            raise LinkLost()
        if threading.get_ident() == self._loop_thread:
            raise RuntimeError("request_blocking called on the link's own loop")
        return asyncio.run_coroutine_threadsafe(self.request(frame, timeout_s), loop).result(timeout_s + 1)

    def _post_on_loop(self, frame: dict) -> None:
        if self.linked and self._outbox is not None:
            self._outbox.put_nowait((frame, None))

    async def _drain_outbox(self) -> None:
        while True:
            frame, written = await self._outbox.get()
            ok = False
            try:
                ok = await self._write(frame)
            finally:  # also when the link drops mid-write: the sender learns it was not written
                if written is not None and not written.done():
                    written.set_result(ok)

    async def _write(self, frame: dict) -> bool:
        writer = self._writer
        if writer is None:
            return False
        try:
            writer.write(encode(frame))
            await writer.drain()
            return True
        except FrameTooLong:
            log.warning("link: frame refused, too long (%s)", frame.get("t"))
            return False
        except (ConnectionError, OSError):
            return False

    async def _run(self) -> None:
        attempt = 0
        while not self._stopping and self.stopped_reason is None:
            try:
                reader, self._writer = await asyncio.open_unix_connection(self._path, limit=MAX_LINE_BYTES + 1)
            except OSError:
                await asyncio.sleep(self._delays[min(attempt, len(self._delays) - 1)])
                attempt += 1
                continue
            await self._write(hello(self._version))
            self._pump = asyncio.get_running_loop().create_task(self._drain_outbox())
            try:
                await self._read(reader)
            finally:
                was_linked = self.linked
                self._drop()
            if was_linked and self._on_lost is not None:
                try:
                    await self._on_lost()
                except Exception as e:
                    log.warning("link: lost handler failed (%s)", type(e).__name__)
            attempt = 0
            if self.stopped_reason is None and not self._stopping:
                log.info("link: lost, redialing")
                await asyncio.sleep(self._delays[0])

    async def _read(self, reader: asyncio.StreamReader) -> None:
        while True:
            try:
                line = await reader.readline()
            except (ValueError, asyncio.LimitOverrunError, ConnectionError, OSError):
                return
            if not line:
                return
            frame = decode(line)
            if frame is None:
                log.warning("link: bad line skipped")
                continue
            kind = frame["t"]
            if kind == "welcome":
                self.welcome = frame
                self.linked = True
                log.info("link: linked, phone=%s", frame.get("phone"))
            elif kind == "tool.result":
                future = self._pending.get(str(frame.get("id")))
                if future is not None and not future.done():
                    future.set_result(frame)
            elif kind == "bye":
                reason = frame.get("reason")
                log.info("link: bye %s", reason)
                if reason in _FINAL_BYES:
                    self.stopped_reason = reason
                await self._deliver(frame)
            elif self.linked or kind == "error":
                await self._deliver(frame)

    async def _deliver(self, frame: dict) -> None:
        try:
            await self._on_frame(frame)
        except Exception as e:  # one bad frame handler must not end the link
            log.warning("link: frame handler failed (%s, %s)", frame.get("t"), type(e).__name__)

    def _drop(self) -> None:
        self.linked = False
        if self._pump is not None:
            self._pump.cancel()
            self._pump = None
        while self._outbox is not None and not self._outbox.empty():
            _, written = self._outbox.get_nowait()
            if written is not None and not written.done():
                written.set_result(False)
        writer, self._writer = self._writer, None
        if writer is not None:
            writer.close()
        for future in self._pending.values():
            if not future.done():
                future.set_exception(LinkLost())
        self._pending.clear()
