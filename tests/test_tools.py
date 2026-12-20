import asyncio
import json

import pytest
import pytest_asyncio

from fakemac import FakeMac, short_socket_path
from otomime_plugin import tools
from otomime_plugin.link import SoulLink
from otomime_plugin.tools import TOOL_SCHEMAS, make_handler

NAMES = {"oto_express", "oto_gesture", "oto_ask", "oto_show_card", "oto_list_followed", "oto_follow_active_tab",
         "oto_read_page", "oto_presence"}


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
async def link(mac):
    async def ignore(frame):
        pass
    soul = SoulLink(mac.path, "1.0.4", ignore, delays=(0.01,))
    soul.start()
    await until(lambda: soul.linked)
    yield soul
    await soul.stop()


def test_schemas_match_the_socket_protocol():
    assert set(TOOL_SCHEMAS) == NAMES
    for name, schema in TOOL_SCHEMAS.items():
        assert schema["name"] == name and schema["description"]
        assert schema["parameters"]["type"] == "object"
    ask = TOOL_SCHEMAS["oto_ask"]["parameters"]
    assert set(ask["properties"]) == {"question", "options", "ttlMs"}
    assert (ask["properties"]["options"]["minItems"], ask["properties"]["options"]["maxItems"]) == (1, 3)
    assert ask["required"] == ["question", "options"]
    express = TOOL_SCHEMAS["oto_express"]["parameters"]
    assert express["properties"]["mood"]["enum"] == [
        "neutral", "happy", "curious", "concerned", "focused", "calm", "sad", "excited"]
    assert express["required"] == ["mood"]
    assert TOOL_SCHEMAS["oto_gesture"]["parameters"]["properties"]["name"]["enum"] == [
        "nod", "shake", "wiggle", "lean_in", "tilt", "perk_up", "droop", "settle"]
    card = TOOL_SCHEMAS["oto_show_card"]["parameters"]
    assert card["required"] == ["kind", "title"]
    assert card["properties"]["kind"]["enum"] == ["info"]
    assert set(card["properties"]) == {"kind", "title"}
    description = TOOL_SCHEMAS["oto_show_card"]["description"]
    assert "never asks" in description and "oto_ask" in description
    assert TOOL_SCHEMAS["oto_read_page"]["parameters"]["required"] == ["targetId"]
    assert "Not a security approval" in TOOL_SCHEMAS["oto_ask"]["description"]


def test_a_tool_with_no_link_answers_no_body():
    assert make_handler("oto_presence", lambda: None)({}) == '{"error": "no_body"}'


@pytest.mark.asyncio
async def test_a_tool_called_from_a_worker_thread_gets_its_result(mac, link):
    mac.tool_answers["oto_presence"] = {"ok": True, "result": {"state": "active", "idleSeconds": 3}}
    out = await asyncio.to_thread(make_handler("oto_presence", lambda: link), {})
    assert json.loads(out) == {"state": "active", "idleSeconds": 3}
    call = mac.of("tool.call")[0]
    assert (call["name"], call["args"]) == ("oto_presence", {})


@pytest.mark.asyncio
async def test_a_refused_tool_returns_its_error_code(mac, link):
    mac.tool_answers["oto_read_page"] = {"ok": False, "error": "not_followed"}
    out = await asyncio.to_thread(make_handler("oto_read_page", lambda: link), {"targetId": "t1"})
    assert json.loads(out) == {"error": "not_followed"}


@pytest.mark.asyncio
async def test_oto_ask_waits_past_its_ttl(mac, link):
    mac.tool_answers["oto_ask"] = {"ok": True, "result": {"status": "accepted", "optionId": "1", "label": "Yes"}}
    mac.tool_delay = 0.2
    args = {"question": "Ready?", "options": ["Yes"], "ttlMs": 50}
    out = await asyncio.to_thread(make_handler("oto_ask", lambda: link), args)
    assert json.loads(out)["label"] == "Yes"
    assert tools.timeout_for("oto_ask", args) == pytest.approx(10.05)
    assert tools.timeout_for("oto_ask", {"question": "q", "options": ["a"]}) == pytest.approx(130.0)


@pytest.mark.asyncio
async def test_a_tool_that_times_out_answers_timeout(mac, link, monkeypatch):
    monkeypatch.setattr(tools, "DEFAULT_TIMEOUT_S", 0.1)
    out = await asyncio.to_thread(make_handler("oto_presence", lambda: link), {})
    assert json.loads(out) == {"error": "timeout"}


@pytest.mark.asyncio
async def test_a_tool_whose_link_drops_answers_no_body(mac, link):
    async def drop():
        await mac.wait_for("tool.call")
        await mac.close()
    dropper = asyncio.create_task(drop())
    out = await asyncio.to_thread(make_handler("oto_presence", lambda: link), {})
    assert json.loads(out) == {"error": "no_body"}
    await dropper


@pytest.mark.asyncio
@pytest.mark.parametrize("args", [
    {"kind": "info", "title": "Done", "options": ["Yes", "No"]},
    {"kind": "approval", "title": "Delete it?"},
    {"kind": "choice", "title": "Pick one"},
    {"title": "No kind"},
    {"kind": "info", "title": "Done", "options": ""},
    {"kind": "info", "title": "Done", "options": 0},
    {"kind": "info", "title": "Done", "options": {}},
    {"kind": "info", "title": "Done", "options": [""]},
])
async def test_oto_show_card_refuses_questions_locally(mac, link, args):
    mac.tool_answers["oto_show_card"] = {"ok": True, "result": {"cardId": "c1"}}
    out = await asyncio.to_thread(make_handler("oto_show_card", lambda: link), args)
    assert json.loads(out) == {"error": "bad_args"}
    assert mac.of("tool.call") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("args", [{"kind": "info", "title": "Done"}, {"kind": "info", "title": "Done", "options": []},
                                  {"kind": "info", "title": "Done", "options": None}])
async def test_oto_show_card_info_goes_to_the_hub(mac, link, args):
    mac.tool_answers["oto_show_card"] = {"ok": True, "result": {"cardId": "c1"}}
    out = await asyncio.to_thread(make_handler("oto_show_card", lambda: link), args)
    assert json.loads(out) == {"cardId": "c1"}
    assert mac.of("tool.call")[0]["args"] == args
