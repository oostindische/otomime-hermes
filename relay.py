"""The status relay. Only the gateway holds the link to the Mac (Otomime takes one soul connection), but Hermes also
works in other processes: a terminal `hermes` session (CLI or TUI) runs its own turns. Their hooks send the state here,
one short line per change, and the gateway passes it on. Only a known state crosses, never text; nothing is stored.

The gateway serves `$HERMES_HOME/otomime-status.sock` (owner-only) while the Otomime platform is connected. A sender
with no gateway listening gives up at once. Pure asyncio and sockets, no Hermes imports."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import socket
import stat
from pathlib import Path
from typing import Callable

STATES = frozenset({"idle", "thinking", "working", "needs_you", "done", "failed"})
MAX_LINE = 32
SEND_TIMEOUT_S = 0.25
READ_TIMEOUT_S = 1.0
_MAX_SOCKET_PATH = 100  # macOS caps sun_path at 104 bytes, with the NUL

log = logging.getLogger("otomime")


def status_socket_path() -> str:
    override = os.environ.get("OTOMIME_STATUS_SOCKET")
    if override:
        return override
    home = os.environ.get("HERMES_HOME") or os.path.expanduser("~/.hermes")
    return str(Path(home) / "otomime-status.sock")


def send_state(state: str, path: str | None = None) -> bool:
    """From a process without the link: hand one state to the gateway. Never raises, never waits long."""
    if state not in STATES:
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(SEND_TIMEOUT_S)
            s.connect(path or status_socket_path())
            s.sendall(state.encode() + b"\n")
        return True
    except (OSError, ValueError):
        return False


def _someone_listens(path: str) -> bool:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(SEND_TIMEOUT_S)
        try:
            s.connect(path)
            return True
        except OSError:
            return False


class StatusRelay:
    """In the gateway: take states from other processes and hand each to `on_state` (on the gateway's loop)."""

    def __init__(self, path: str, on_state: Callable[[str], None]):
        self._path = path
        self._on_state = on_state
        self._server: asyncio.AbstractServer | None = None

    async def start(self) -> bool:
        path = self._path
        if len(path.encode()) > _MAX_SOCKET_PATH:
            log.info("relay: socket path too long, terminal sessions will not show")
            return False
        try:
            if os.path.lexists(path):
                if not stat.S_ISSOCK(os.lstat(path).st_mode):
                    log.warning("relay: a file that is not a socket is in the way, not started")
                    return False
                if await asyncio.to_thread(_someone_listens, path):
                    log.info("relay: another gateway already relays, not started")
                    return False
                os.unlink(path)  # left by a gateway that did not stop cleanly
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            old_umask = os.umask(0o177)
            try:
                self._server = await asyncio.start_unix_server(self._serve, path=path, limit=MAX_LINE * 2)
            finally:
                os.umask(old_umask)
            os.chmod(path, 0o600)
            return True
        except OSError as e:
            log.warning("relay: not started (%s)", type(e).__name__)
            self._server = None
            return False

    async def stop(self) -> None:
        server, self._server = self._server, None
        if server is None:
            return  # never started: whatever is at the path is not ours
        server.close()
        with contextlib.suppress(Exception):
            await server.wait_closed()
        with contextlib.suppress(OSError):
            if stat.S_ISSOCK(os.lstat(self._path).st_mode):
                os.unlink(self._path)

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = await asyncio.wait_for(reader.readline(), READ_TIMEOUT_S)
            state = line.decode("ascii", "strict").strip() if len(line) <= MAX_LINE else ""
            if state in STATES:
                self._on_state(state)
        except (asyncio.TimeoutError, asyncio.LimitOverrunError, ValueError, UnicodeDecodeError, OSError):
            pass
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()
