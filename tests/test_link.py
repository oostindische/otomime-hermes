import asyncio

import pytest
import pytest_asyncio

from otomime_plugin.link import LinkLost, SoulLink
from otomime_plugin.protocol import hello
from fakemac import FakeMac, short_socket_path

FAST = (0.01, 0.02, 0.04, 0.1)


async def until(condition, timeout=1.0):
    async def poll():
        while not condition():
            await asyncio.sleep(0.005)
    await asyncio.wait_for(poll(), timeout)


@pytest_asyncio.fixture
async def mac():
    fake = FakeMac(short_socket_path())
    await fake.start()
    yield fake
    await fake.close()


@pytest_asyncio.fixture
async def received():
    return []


@pytest_asyncio.fixture
async def link(mac, received):
    async def on_frame(frame):
        received.append(frame)
    soul = SoulLink(mac.path, "1.0.4", on_frame, delays=FAST)
    soul.start()
    yield soul
    await soul.stop()


@pytest.mark.asyncio
async def test_hello_first_then_linked(mac, link):
    await until(lambda: link.linked)
    assert mac.frames[0] == hello("1.0.4")
    assert link.welcome["phone"] is True


@pytest.mark.asyncio
async def test_redials_when_the_mac_app_starts_later():
    fake = FakeMac(short_socket_path())

    async def ignore(frame):
        pass
    soul = SoulLink(fake.path, "1.0.4", ignore, delays=FAST)
    soul.start()
    await asyncio.sleep(0.05)
    await fake.start()
    try:
        await until(lambda: soul.linked)
    finally:
        await soul.stop()
        await fake.close()


@pytest.mark.asyncio
async def test_redials_after_shutdown(mac, link):
    await until(lambda: link.linked)
    await mac.push({"t": "bye", "reason": "shutdown"})
    await mac.close()
    await until(lambda: not link.linked)
    await mac.start()
    await until(lambda: mac.connections == 2 and link.linked)


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["replaced", "protocol_mismatch"])
async def test_replaced_stops_redialing(mac, link, reason):
    await until(lambda: link.linked)
    await mac.push({"t": "bye", "reason": reason})
    await mac.close()
    await mac.start()
    await asyncio.sleep(0.5)
    assert mac.connections == 1
    assert link.stopped_reason == reason
    assert not link.linked


@pytest.mark.asyncio
async def test_request_gets_its_tool_result(mac, link):
    mac.tool_answers["oto_presence"] = {"ok": True, "result": {}}
    await until(lambda: link.linked)
    answer = await link.request({"t": "tool.call", "name": "oto_presence", "args": {}}, timeout_s=1)
    assert answer["ok"] is True
    assert answer["id"] == mac.of("tool.call")[0]["id"]


@pytest.mark.asyncio
async def test_a_lost_link_fails_pending_requests_at_once(mac, link):
    await until(lambda: link.linked)

    async def drop():
        await mac.wait_for("tool.call")
        await asyncio.sleep(0.05)
        await mac.close()
    dropper = asyncio.create_task(drop())
    started = asyncio.get_running_loop().time()
    with pytest.raises(LinkLost):
        await link.request({"t": "tool.call", "name": "oto_presence", "args": {}}, timeout_s=10)
    assert asyncio.get_running_loop().time() - started < 0.5
    await dropper


@pytest.mark.asyncio
async def test_send_when_unlinked_is_false():
    async def ignore(frame):
        pass
    soul = SoulLink(short_socket_path(), "1.0.4", ignore, delays=FAST)
    soul.start()
    try:
        assert await soul.send({"t": "status", "state": "idle"}) is False
    finally:
        await soul.stop()


@pytest.mark.asyncio
async def test_frames_reach_on_frame_in_order(mac, link, received):
    await until(lambda: link.linked)
    await mac.push({"t": "utterance", "id": "u1", "text": "hi", "source": "voice"})
    await mac.push({"t": "presence", "state": "idle", "idleSeconds": 300})
    await until(lambda: len(received) == 2)
    assert [f["t"] for f in received] == ["utterance", "presence"]


@pytest.mark.asyncio
async def test_bad_lines_are_skipped(mac, link, received):
    await until(lambda: link.linked)
    await mac.push_raw(b"nope\n")
    await mac.push({"t": "utterance", "id": "u1", "text": "hi", "source": "voice"})
    await until(lambda: len(received) == 1)
    await asyncio.sleep(0.05)
    assert [f["t"] for f in received] == ["utterance"]


@pytest.mark.asyncio
async def test_request_blocking_from_a_thread(mac, link):
    mac.tool_answers["oto_presence"] = {"ok": True, "result": {"state": "active", "idleSeconds": 3}}
    await until(lambda: link.linked)
    answer = await asyncio.to_thread(
        link.request_blocking, {"t": "tool.call", "name": "oto_presence", "args": {}}, 1.0)
    assert answer["result"] == {"state": "active", "idleSeconds": 3}


@pytest.mark.asyncio
async def test_posted_and_sent_frames_keep_their_order(mac, link):
    await until(lambda: link.linked)
    link.post({"t": "status", "state": "needs_you"})
    assert await link.send({"t": "card.dismiss", "id": "c1"})
    await mac.wait_for("card.dismiss")
    assert [f["t"] for f in mac.frames[1:]] == ["status", "card.dismiss"]
