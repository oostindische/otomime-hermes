"""A test double of Otomime for Mac's soul socket: it answers hello with welcome, records frames, and can push frames
and answer tool calls."""
from __future__ import annotations

import asyncio
import json
import os
import tempfile

WELCOME = {"t": "welcome", "protocol": 1, "phone": True,
           "capabilities": ["soul", "voice", "cards", "presence"],
           "presence": {"state": "active", "idleSeconds": 3}}


def short_socket_path() -> str:
    # macOS caps a Unix socket path at 104 bytes; pytest's tmp_path is longer.
    return tempfile.mkdtemp(prefix="om", dir="/tmp") + "/s.sock"


class FakeMac:
    def __init__(self, path: str):
        self.path = path
        self.frames: list[dict] = []
        self.connections = 0
        self.tool_answers: dict[str, dict] = {}
        self.tool_delay = 0.0
        self._server: asyncio.base_events.Server | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._changed = asyncio.Event()

    async def start(self) -> None:
        if os.path.exists(self.path):
            os.unlink(self.path)
        self._server = await asyncio.start_unix_server(self._serve, path=self.path)

    async def close(self) -> None:
        if self._writer is not None:
            self._writer.close()
            self._writer = None
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def push(self, frame: dict) -> None:
        await self.push_raw(json.dumps(frame).encode() + b"\n")

    async def push_raw(self, line: bytes) -> None:
        assert self._writer is not None, "no soul connected"
        self._writer.write(line)
        await self._writer.drain()

    async def wait_for(self, t: str, timeout: float = 2.0, count: int = 1) -> dict:
        async def seen() -> dict:
            while True:
                matching = [f for f in self.frames if f.get("t") == t]
                if len(matching) >= count:
                    return matching[count - 1]
                self._changed.clear()
                await self._changed.wait()
        return await asyncio.wait_for(seen(), timeout)

    def of(self, t: str) -> list[dict]:
        return [f for f in self.frames if f.get("t") == t]

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        self._writer = writer
        try:
            while line := await reader.readline():
                frame = json.loads(line)
                self.frames.append(frame)
                self._changed.set()
                if frame.get("t") == "hello":
                    writer.write(json.dumps(WELCOME).encode() + b"\n")
                    await writer.drain()
                elif frame.get("t") == "tool.call" and frame.get("name") in self.tool_answers:
                    asyncio.get_running_loop().create_task(self._answer(writer, frame))
        except (ConnectionError, OSError):
            pass

    async def _answer(self, writer: asyncio.StreamWriter, frame: dict) -> None:
        await asyncio.sleep(self.tool_delay)
        answer = {"t": "tool.result", "id": frame["id"], **self.tool_answers[frame["name"]]}
        writer.write(json.dumps(answer).encode() + b"\n")
        await writer.drain()
