import asyncio
import socket
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOLS = {"oto_express", "oto_gesture", "oto_ask", "oto_show_card", "oto_list_followed", "oto_follow_active_tab",
         "oto_read_page", "oto_presence"}
HOOKS = {"pre_llm_call", "pre_tool_call", "post_tool_call", "subagent_start", "pre_approval_request",
         "post_approval_response", "on_human_input_request", "on_human_input_resolved", "agent_loop_stopped",
         "on_session_end"}


class Ctx:
    def __init__(self):
        self.platforms, self.tools, self.hooks = [], [], {}

    def register_platform(self, **kwargs):
        self.platforms.append(kwargs)

    def register_tool(self, **kwargs):
        self.tools.append(kwargs)

    def register_hook(self, name, callback, **kwargs):
        self.hooks[name] = callback

    def session_surface(self):
        return "otomime"


def manifest_list(key):
    values, inside = [], False
    for line in (ROOT / "plugin.yaml").read_text().splitlines():
        if not line.startswith((" ", "-")):
            inside = line.split(":")[0] == key
        elif inside and line.strip().startswith("- "):
            values.append(line.strip()[2:].strip())
    return values


def manifest_value(key):
    for line in (ROOT / "plugin.yaml").read_text().splitlines():
        if line.startswith(f"{key}:"):
            return line.split(":", 1)[1].strip().strip('"')
    return None


def registered():
    import otomime_plugin
    ctx = Ctx()
    otomime_plugin.register(ctx)
    return ctx


def test_register_offers_the_platform_tools_and_hooks():
    ctx = registered()
    assert len(ctx.platforms) == 1
    platform = ctx.platforms[0]
    assert (platform["name"], platform["label"], platform["trusted_inbound"]) == ("otomime", "Otomime", True)
    assert platform["env_enablement_fn"]()["socket"].endswith("Otomime/soul.sock")
    assert platform["cron_deliver_env_var"] == "OTOMIME_HOME_CHANNEL"
    assert {t["name"] for t in ctx.tools} == TOOLS
    assert all(tuple(t["default_platforms"]) == ("otomime",) and t["toolset"] == "otomime" for t in ctx.tools)
    assert set(ctx.hooks) == HOOKS


def test_the_manifest_lists_what_register_registers():
    ctx = registered()
    assert set(manifest_list("provides_tools")) == {t["name"] for t in ctx.tools}
    assert set(manifest_list("provides_hooks")) == set(ctx.hooks)
    assert (manifest_value("name"), manifest_value("kind"), manifest_value("version")) == (
        "otomime", "platform", "0.1.0")


def test_register_opens_no_socket(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("register must not open a socket")
    monkeypatch.setattr(asyncio, "open_unix_connection", refuse)
    monkeypatch.setattr(socket, "socket", refuse)
    before = threading.active_count()
    registered()
    assert threading.active_count() == before


def test_a_registered_tool_without_a_running_adapter_answers_no_body():
    ctx = registered()
    handler = next(t["handler"] for t in ctx.tools if t["name"] == "oto_presence")
    assert handler({}) == '{"error": "no_body"}'


def test_otomime_has_a_home_channel_so_hermes_never_asks_for_one():
    # Without one, Hermes sends "No home channel is set… Type /sethome" as a reply, and Otomime would speak it.
    seed = registered().platforms[0]["env_enablement_fn"]()
    assert seed["home_channel"] == {"chat_id": "home", "name": "Otomime"}


def test_notices_are_delivered_privately():
    assert registered().platforms[0]["env_enablement_fn"]()["notice_delivery"] == "private"


def test_tool_progress_is_never_spoken():
    # Hermes's "💻 Running date" bubbles would otherwise reach Otomime's send() and be spoken as the answer.
    platform = registered().platforms[0]
    assert platform["display_overrides"] == {"tool_progress": "off"}
