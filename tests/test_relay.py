"""The status relay: Hermes work in another process (a terminal `hermes` session) reaches Oto through the gateway,
which holds the one link to the Mac. Only a known state crosses, one short line, never text."""
import asyncio
import os
import stat
import time

import pytest

from fakemac import short_socket_path
from otomime_plugin.relay import StatusRelay, send_state, status_socket_path


async def started(path, got):
    relay = StatusRelay(path, got.append)
    assert await relay.start() is True
    return relay


async def until(condition, timeout=1.0):
    async def poll():
        while not condition():
            await asyncio.sleep(0.005)
    await asyncio.wait_for(poll(), timeout)


@pytest.mark.asyncio
async def test_a_state_from_another_process_reaches_the_gateway():
    got, path = [], short_socket_path()
    relay = await started(path, got)
    try:
        await asyncio.to_thread(send_state, "working", path)
        await until(lambda: got == ["working"])
    finally:
        await relay.stop()


@pytest.mark.asyncio
async def test_only_known_states_cross():
    got, path = [], short_socket_path()
    relay = await started(path, got)
    try:
        for line in (b"the user's secret\n", b"x" * 5000 + b"\n", b"speaking\n", b"\n"):
            await asyncio.to_thread(_raw, path, line)
        await asyncio.to_thread(send_state, "done", path)
        await until(lambda: got == ["done"])
        assert await asyncio.to_thread(send_state, "rm -rf /", path) is False
    finally:
        await relay.stop()


def _raw(path, line):
    import socket
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.connect(path)
        s.sendall(line)


def test_with_no_gateway_sending_is_quiet_and_quick():
    path = short_socket_path()
    started_at = time.monotonic()
    assert send_state("working", path) is False
    assert send_state("working", "/nonexistent-dir/s.sock") is False
    assert time.monotonic() - started_at < 0.5


@pytest.mark.asyncio
async def test_the_socket_is_the_owners_only_and_goes_when_the_gateway_stops():
    got, path = [], short_socket_path()
    relay = await started(path, got)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    await relay.stop()
    assert not os.path.exists(path)


@pytest.mark.asyncio
async def test_a_socket_left_by_a_crashed_gateway_is_replaced():
    import socket
    path = short_socket_path()
    dead = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    dead.bind(path)
    dead.close()  # the file stays, nobody listens
    got = []
    relay = await started(path, got)
    try:
        await asyncio.to_thread(send_state, "thinking", path)
        await until(lambda: got == ["thinking"])
    finally:
        await relay.stop()


@pytest.mark.asyncio
async def test_a_live_relay_is_never_taken_over():
    path = short_socket_path()
    first_got, second_got = [], []
    first = await started(path, first_got)
    second = StatusRelay(path, second_got.append)
    try:
        assert await second.start() is False
        await second.stop()  # stopping the one that never started leaves the live socket alone
        await asyncio.to_thread(send_state, "working", path)
        await until(lambda: first_got == ["working"])
    finally:
        await first.stop()


@pytest.mark.asyncio
async def test_a_file_that_is_not_a_socket_is_never_deleted():
    path = short_socket_path()
    with open(path, "w") as f:
        f.write("keep me")
    relay = StatusRelay(path, lambda state: None)
    assert await relay.start() is False
    await relay.stop()
    assert open(path).read() == "keep me"


@pytest.mark.asyncio
async def test_a_path_too_long_for_a_socket_skips_the_relay(tmp_path):
    path = str(tmp_path / ("d" * 120) / "s.sock")
    relay = StatusRelay(path, lambda state: None)
    assert await relay.start() is False
    await relay.stop()


def test_the_socket_lives_in_the_hermes_home(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    assert status_socket_path() == str(tmp_path / "otomime-status.sock")
    monkeypatch.setenv("OTOMIME_STATUS_SOCKET", "/tmp/x.sock")
    assert status_socket_path() == "/tmp/x.sock"
