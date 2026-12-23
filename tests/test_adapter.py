import os
import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio

from fakemac import FakeMac, short_socket_path


async def until(condition, timeout=1.0):
    async def poll():
        while not condition():
            await asyncio.sleep(0.005)
    await asyncio.wait_for(poll(), timeout)


@pytest.fixture
def adapter_module(monkeypatch):
    from gateway.platform_registry import PlatformEntry, platform_registry
    if not platform_registry.is_registered("otomime"):
        platform_registry.register(PlatformEntry(
            name="otomime", label="Otomime", adapter_factory=lambda cfg: None, check_fn=lambda: True,
            source="plugin"))
    from otomime_plugin import adapter
    monkeypatch.setattr(adapter, "REDIAL_DELAYS", (0.01, 0.02, 0.04, 0.1))
    resolve = MagicMock(return_value=1)
    monkeypatch.setattr(adapter, "resolve_gateway_approval_card", resolve)
    adapter.resolve_mock = resolve
    return adapter


@pytest.fixture
def socket(monkeypatch):
    path = short_socket_path()
    monkeypatch.setenv("OTOMIME_SOUL_SOCKET", path)
    return path


@pytest_asyncio.fixture
async def mac(socket):
    fake = FakeMac(socket)
    await fake.start()
    yield fake
    await fake.close()


@pytest.fixture
def opened():
    return []


@pytest_asyncio.fixture
async def otomime(adapter_module, socket, opened):
    from gateway.config import PlatformConfig
    instance = adapter_module.OtomimeAdapter(PlatformConfig(enabled=True), opener=opened.append)
    instance.handle_message = AsyncMock()
    yield instance
    await instance.disconnect()


async def linked(otomime):
    assert await otomime.connect() is True
    await until(lambda: otomime.link.linked)
    assert otomime.__class__.__module__ and otomime is __import__("otomime_plugin.adapter").adapter.current()


def prompt(actions=(("Approve", "once", "primary"), ("Deny", "deny", "danger"))):
    from gateway.platforms.base import ExecApprovalPrompt
    return ExecApprovalPrompt(chat_id="oto-1", session_key="agent:main:otomime:dm:oto-1", text="t",
                              actions=list(actions), command="rm -rf x", description="recursive delete",
                              smart_denied=False, request_id="r1")


@pytest.mark.asyncio
async def test_an_utterance_becomes_a_message(mac, otomime):
    await linked(otomime)
    await mac.push({"t": "utterance", "id": "u1", "text": "check my inbox", "source": "voice"})
    await until(lambda: otomime.handle_message.await_count == 1)
    event = otomime.handle_message.await_args.args[0]
    assert event.text == "check my inbox"
    assert event.source.chat_id.startswith("oto-")
    assert event.source.platform.value == "otomime"
    status = await mac.wait_for("status")
    assert status["state"] == "thinking"


@pytest.mark.asyncio
async def test_a_reply_is_spoken_without_links(mac, otomime):
    await linked(otomime)
    result = await otomime.send("oto-1", "Done, see https://x.y")
    assert result.success
    say = await mac.wait_for("say")
    assert (say["text"], say["lang"]) == ("Done, see a link", "en")


@pytest.mark.asyncio
async def test_a_mandarin_reply_is_spoken_in_mandarin(mac, otomime):
    await linked(otomime)
    await otomime.send("oto-1", "您好，样品已经寄出。")
    assert (await mac.wait_for("say"))["lang"] == "zh"


@pytest.mark.asyncio
async def test_interim_messages_are_not_spoken(mac, otomime):
    await linked(otomime)
    result = await otomime.send("oto-1", "Running a tool", metadata={"_interim_send": True})
    assert result.success
    assert (await mac.wait_for("status"))["state"] == "working"
    await asyncio.sleep(0.05)
    assert mac.of("say") == []


@pytest.mark.asyncio
async def test_cron_delivery_is_a_notify(mac, otomime):
    await linked(otomime)
    await otomime.send("home", "Good morning.", metadata={"job_id": "j1"})
    assert (await mac.wait_for("notify"))["text"] == "Good morning."
    assert mac.of("say") == []


@pytest.mark.asyncio
async def test_send_while_unlinked_is_retryable(otomime):
    assert await otomime.connect() is True
    result = await otomime.send("oto-1", "Hello.")
    assert (result.success, result.retryable) == (False, True)


@pytest.mark.asyncio
async def test_an_approval_becomes_a_card_and_once_resolves_it(mac, otomime, adapter_module):
    await linked(otomime)
    sent = await otomime._send_exec_approval_prompt(prompt())
    assert sent.success
    card = await mac.wait_for("card")
    assert card["title"] == "Allow recursive delete?"
    assert [o["id"] for o in card["options"]] == ["once", "deny"]
    assert [f["t"] for f in mac.frames if f["t"] in ("status", "card")] == ["status", "card"]
    assert mac.of("status")[0]["state"] == "needs_you"
    await mac.push({"t": "card.answer", "id": card["id"], "status": "accepted", "optionId": "once"})
    await until(lambda: adapter_module.resolve_mock.call_count == 1)
    adapter_module.resolve_mock.assert_called_once_with("agent:main:otomime:dm:oto-1", "once", "r1")


@pytest.mark.asyncio
async def test_an_interim_message_keeps_needs_you_while_a_card_is_open(mac, otomime):
    # The turn's own text before the tool call ("Deleting it now") can land after the card: the face must still
    # show that Hermes needs the person until the card is answered.
    await linked(otomime)
    await otomime._send_exec_approval_prompt(prompt())
    card = await mac.wait_for("card")
    await otomime.send("oto-1", "Deleting it now", metadata={"_interim_send": True})
    await asyncio.sleep(0.05)
    assert [f["state"] for f in mac.of("status")] == ["needs_you"]
    await mac.push({"t": "card.answer", "id": card["id"], "status": "accepted", "optionId": "once"})
    await asyncio.sleep(0.05)
    await otomime.send("oto-1", "Done deleting", metadata={"_interim_send": True})
    await until(lambda: mac.of("status")[-1]["state"] == "working")


@pytest.mark.asyncio
async def test_deny_retires_the_chat(mac, otomime, adapter_module):
    await linked(otomime)
    await mac.push({"t": "utterance", "id": "u1", "text": "delete it", "source": "voice"})
    await until(lambda: otomime.handle_message.await_count == 1)
    chat = otomime.handle_message.await_args.args[0].source.chat_id
    p = prompt()
    p.chat_id = chat
    await otomime._send_exec_approval_prompt(p)
    card = await mac.wait_for("card")
    await mac.push({"t": "card.answer", "id": card["id"], "status": "accepted", "optionId": "deny"})
    await until(lambda: adapter_module.resolve_mock.call_count == 1)
    assert adapter_module.resolve_mock.call_args.args[1] == "deny"
    await mac.push({"t": "utterance", "id": "u2", "text": "and now", "source": "voice"})
    await until(lambda: otomime.handle_message.await_count == 2)
    assert otomime.handle_message.await_args.args[0].source.chat_id != chat


@pytest.mark.asyncio
async def test_an_expired_card_unblocks_hermes_with_deny(mac, otomime, adapter_module):
    await linked(otomime)
    await otomime._send_exec_approval_prompt(prompt())
    card = await mac.wait_for("card")
    await mac.push({"t": "card.answer", "id": card["id"], "status": "expired"})
    await until(lambda: adapter_module.resolve_mock.call_count == 1)
    adapter_module.resolve_mock.assert_called_once_with("agent:main:otomime:dm:oto-1", "deny", "r1")


@pytest.mark.asyncio
async def test_open_on_mac_opens_and_shows_the_card_again(mac, otomime, opened):
    await linked(otomime)
    otomime.note_session("agent:main:otomime:dm:oto-1", "sess-1")
    await otomime._send_exec_approval_prompt(prompt())
    card = await mac.wait_for("card")
    assert [o["id"] for o in card["options"]] == ["once", "open", "deny"]
    await mac.push({"t": "card.answer", "id": card["id"], "status": "accepted", "optionId": "open"})
    again = await mac.wait_for("card", count=2)
    assert opened == ["sess-1"]
    assert again["id"] != card["id"] and again["title"] == card["title"]
    assert 0 < again["ttlMs"] <= card["ttlMs"]


@pytest.mark.asyncio
async def test_hermes_timeout_dismisses_the_card(mac, otomime):
    await linked(otomime)
    sent = await otomime._send_exec_approval_prompt(prompt())
    card = await mac.wait_for("card")
    edited = await otomime.edit_message("oto-1", sent.message_id, "timed out")
    assert edited.success
    assert (await mac.wait_for("card.dismiss"))["id"] == card["id"]
    other = await otomime.edit_message("oto-1", "m-unknown", "x")
    assert not other.success


@pytest.mark.asyncio
async def test_approval_while_unlinked_falls_back_to_text(otomime):
    assert await otomime.connect() is True
    assert not (await otomime._send_exec_approval_prompt(prompt())).success


@pytest.mark.asyncio
async def test_connect_succeeds_before_the_mac_app_is_up(otomime, socket):
    assert await otomime.connect() is True
    fake = FakeMac(socket)
    await fake.start()
    try:
        await until(lambda: otomime.link.linked)
    finally:
        await fake.close()


@pytest.mark.asyncio
async def test_an_accepted_card_is_remembered_for_the_result(mac, adapter_module, socket):
    from gateway.config import PlatformConfig
    from otomime_plugin.results import ActionRule, Results
    posted = []
    results = Results((ActionRule("send_mail", "id", lambda a: "Send?"),), posted.append)
    instance = adapter_module.OtomimeAdapter(PlatformConfig(enabled=True), results=results)
    try:
        await linked(instance)
        await instance._send_exec_approval_prompt(prompt())
        card = await mac.wait_for("card")
        await mac.push({"t": "card.answer", "id": card["id"], "status": "accepted", "optionId": "once"})
        await until(lambda: adapter_module.resolve_mock.call_count == 1)
        results.tool_finished("agent:main:otomime:dm:oto-1", "send_mail", "ok", '{"id": "m1"}')
        assert posted[0]["cardId"] == card["id"]
    finally:
        await instance.disconnect()


def test_hermes_does_not_stream_to_otomime(adapter_module):
    # Hermes streams a partial first message and then edits it on platforms that can edit; speech cannot be edited,
    # so a streamed reply would be spoken in pieces. Hermes reads this class flag (gateway/run_turn.py).
    assert adapter_module.OtomimeAdapter.SUPPORTS_MESSAGE_EDITING is False


def test_hello_carries_the_real_hermes_version(adapter_module):
    assert adapter_module._hermes_version() == __import__("hermes_cli").__version__ != "0.0.0"


@pytest.mark.asyncio
async def test_hermes_notices_are_not_spoken(mac, otomime):
    # Hermes's operational notices ("Gateway online", "No home channel…", pairing) reach send_private_notice when the
    # platform asks for private notice delivery; Otomime never speaks them.
    await linked(otomime)
    result = await otomime.send_private_notice("home", "owner", "♻️ Gateway online — Hermes is back and ready.")
    assert result.success
    await asyncio.sleep(0.05)
    assert mac.of("say") == [] and mac.of("notify") == []


def test_no_restart_ping_on_otomime(adapter_module, socket):
    from gateway.config import PlatformConfig
    config = PlatformConfig(enabled=True)
    adapter_module.OtomimeAdapter(config)
    assert config.gateway_restart_notification is False


@pytest.mark.asyncio
async def test_utterances_are_literal_text_never_gateway_commands(mac, otomime):
    # Hermes turns "always", "yes" or "/approve always" from a control-allowed event into an approval that can grant
    # more than once, or approve a Deny-only request. The card is the only way to answer from the phone.
    await linked(otomime)
    await mac.push({"t": "utterance", "id": "u1", "text": "/approve always", "source": "text"})
    await until(lambda: otomime.handle_message.await_count == 1)
    assert otomime.handle_message.await_args.args[0].allow_gateway_control is False


@pytest.mark.asyncio
async def test_a_lost_mac_app_denies_open_cards_at_once(mac, otomime, adapter_module):
    await linked(otomime)
    await otomime._send_exec_approval_prompt(prompt())
    await mac.wait_for("card")
    await mac.close()
    await until(lambda: adapter_module.resolve_mock.call_count == 1)
    adapter_module.resolve_mock.assert_called_once_with("agent:main:otomime:dm:oto-1", "deny", "r1")


@pytest.mark.asyncio
async def test_a_card_the_mac_app_refuses_denies_at_once(mac, otomime, adapter_module):
    await linked(otomime)
    await otomime._send_exec_approval_prompt(prompt())
    card = await mac.wait_for("card")
    await mac.push({"t": "error", "code": "no_phone", "ref": card["id"]})
    await until(lambda: adapter_module.resolve_mock.call_count == 1)
    adapter_module.resolve_mock.assert_called_once_with("agent:main:otomime:dm:oto-1", "deny", "r1")


@pytest.mark.asyncio
async def test_no_phone_means_no_card_and_an_immediate_deny(mac, otomime, adapter_module):
    await linked(otomime)
    await mac.push({"t": "body", "phone": False, "capabilities": []})
    await asyncio.sleep(0.05)
    sent = await otomime._send_exec_approval_prompt(prompt())
    assert sent.success
    adapter_module.resolve_mock.assert_called_once_with("agent:main:otomime:dm:oto-1", "deny", "r1")
    await asyncio.sleep(0.05)
    assert mac.of("card") == []


@pytest.mark.asyncio
async def test_a_long_command_stays_deny_only(mac, otomime):
    # Hermes shows a command over 3000 characters as a fenced interim message and offers Approve only if that send
    # succeeds. Otomime cannot show it, so the send must fail and the request stays Deny-only.
    from gateway.platforms.base_exec_approval import send_full_command
    await linked(otomime)
    shown = await send_full_command(otomime, "oto-1", "x" * 3001, None)
    assert shown is False
    await asyncio.sleep(0.05)
    assert mac.of("say") == []


@pytest.mark.asyncio
async def test_housekeeping_posts_to_the_home_chat_are_not_spoken(mac, otomime):
    # Hermes posts chat-app housekeeping (a low-disk /autoprune prompt) to each platform's home channel; only cron
    # deliveries (job_id) are spoken there.
    await linked(otomime)
    posted = await otomime.send("home", "⚠ Low disk space: … /autoprune on to enable")
    assert posted.success
    await otomime.send("home", "Good morning.", metadata={"job_id": "j1"})
    assert (await mac.wait_for("notify"))["text"] == "Good morning."
    assert mac.of("say") == []


@pytest.mark.asyncio
async def test_a_description_with_a_link_is_for_review_on_the_mac(mac, otomime, adapter_module):
    await linked(otomime)
    otomime.note_session("agent:main:otomime:dm:oto-1", "sess-1")
    p = prompt()
    p.description = "open https://bank.example/acct?id=7"
    await otomime._send_exec_approval_prompt(p)
    card = await mac.wait_for("card")
    assert card["title"] == "Review a request on your Mac. It contains a link."
    assert [o["id"] for o in card["options"]] == ["open", "deny"]
    await mac.push({"t": "card.answer", "id": card["id"], "status": "accepted", "optionId": "once"})
    await until(lambda: adapter_module.resolve_mock.call_count == 1)
    adapter_module.resolve_mock.assert_called_once_with("agent:main:otomime:dm:oto-1", "deny", "r1")


@pytest.mark.asyncio
async def test_a_too_long_description_without_a_session_is_skip_only(mac, otomime):
    await linked(otomime)
    p = prompt()
    p.description = "d" * 70
    await otomime._send_exec_approval_prompt(p)
    card = await mac.wait_for("card")
    assert card["title"].endswith("Answer it on your Mac.")
    assert [o["id"] for o in card["options"]] == ["deny"]


@pytest.mark.asyncio
async def test_work_in_a_terminal_session_reaches_the_mac_through_the_gateway(mac, otomime, monkeypatch):
    from otomime_plugin.relay import send_state
    relay_path = short_socket_path()
    monkeypatch.setenv("OTOMIME_STATUS_SOCKET", relay_path)
    await linked(otomime)
    await until(lambda: os.path.exists(relay_path))
    assert await asyncio.to_thread(send_state, "working", relay_path) is True
    assert (await mac.wait_for("status"))["state"] == "working"
    await otomime.disconnect()
    assert not os.path.exists(relay_path)



@pytest.mark.asyncio
async def test_a_fresh_adapter_after_a_reconnect_gets_the_relayed_states(adapter_module, mac, otomime, monkeypatch):
    # Hermes reconnects with a new adapter while the old one may still be around: the relay follows the current one.
    from gateway.config import PlatformConfig
    from otomime_plugin.relay import send_state
    relay_path = short_socket_path()
    monkeypatch.setenv("OTOMIME_STATUS_SOCKET", relay_path)
    await linked(otomime)
    fresh = adapter_module.OtomimeAdapter(PlatformConfig(enabled=True))
    fresh.handle_message = AsyncMock()
    try:
        assert await fresh.connect(is_reconnect=True) is True
        await until(lambda: fresh.link.linked)
        await otomime.disconnect()  # the old one goes: the relay stays for the fresh one
        assert await asyncio.to_thread(send_state, "done", relay_path) is True
        await until(lambda: any(f.get("state") == "done" for f in mac.of("status")))
    finally:
        await fresh.disconnect()
    assert not os.path.exists(relay_path)
