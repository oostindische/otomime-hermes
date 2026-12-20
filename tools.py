"""The Oto tools (SOUL-SOCKET.md "Oto tools"): Hermes tools that call Otomime for Mac over the soul socket.

Handlers run on Hermes's worker threads, never on the gateway loop; they never raise and always answer a JSON string."""
from __future__ import annotations

import json
import logging
from typing import Callable

from .link import LinkLost, SoulLink

TOOLSET = "otomime"
DEFAULT_TIMEOUT_S = 20.0
ASK_GRACE_S = 10.0
CARD_DEFAULT_TTL_MS = 120_000

MOODS = ["neutral", "happy", "curious", "concerned", "focused", "calm", "sad", "excited"]
GESTURES = ["nod", "shake", "wiggle", "lean_in", "tilt", "perk_up", "droop", "settle"]
_LABELS = {"type": "array", "items": {"type": "string", "maxLength": 24}, "minItems": 1, "maxItems": 3}

log = logging.getLogger("otomime")


def _schema(name: str, description: str, properties: dict | None = None, required: list[str] | None = None) -> dict:
    return {"name": name, "description": description,
            "parameters": {"type": "object", "properties": properties or {}, "required": required or []}}


TOOL_SCHEMAS: dict[str, dict] = {
    "oto_express": _schema(
        "oto_express", "Show a mood on Otomime's face, for how the conversation feels. Never a confirmation.",
        {"mood": {"type": "string", "enum": MOODS},
         "intensity": {"type": "integer", "minimum": 0, "maximum": 100}}, ["mood"]),
    "oto_gesture": _schema(
        "oto_gesture", "Make Otomime move: a nod, a wiggle, leaning in. Never a confirmation that something worked.",
        {"name": {"type": "string", "enum": GESTURES}}, ["name"]),
    "oto_ask": _schema(
        "oto_ask", "Ask the person a short question on Otomime's screen and wait for the tap. Not a security "
                   "approval. Answers the status (accepted, expired, withdrawn) and the picked label.",
        {"question": {"type": "string", "maxLength": 60}, "options": _LABELS,
         "ttlMs": {"type": "integer", "minimum": 1000, "maximum": 600000}}, ["question", "options"]),
    "oto_show_card": _schema(
        "oto_show_card", "Show a short note on Otomime's screen. It is information only: it never asks and has no "
                         "buttons. To ask the person anything, use oto_ask.",
        {"kind": {"type": "string", "enum": ["info"]},
         "title": {"type": "string", "maxLength": 60}}, ["kind", "title"]),
    "oto_list_followed": _schema(
        "oto_list_followed", "List the browser tabs the person follows through Otomime, as labels and ids."),
    "oto_follow_active_tab": _schema(
        "oto_follow_active_tab", "Follow the browser tab the person is looking at, so you can read it."),
    "oto_read_page": _schema(
        "oto_read_page", "Read a followed tab's URL, title and text; page text stays on the Mac.",
        {"targetId": {"type": "string"}}, ["targetId"]),
    "oto_presence": _schema(
        "oto_presence", "Whether the person is at the Mac (active) or away (idle), and for how long."),
}


def _refused(name: str, args: dict) -> bool:
    """oto_show_card is information only: a question goes through oto_ask. Refused here as the Mac app refuses it."""
    return name == "oto_show_card" and (args.get("kind") != "info" or args.get("options") not in (None, []))


def timeout_for(name: str, args: dict) -> float:
    if name == "oto_ask":
        ttl = args.get("ttlMs") if isinstance(args.get("ttlMs"), int) else CARD_DEFAULT_TTL_MS
        return ttl / 1000 + ASK_GRACE_S
    return DEFAULT_TIMEOUT_S


def make_handler(name: str, link_getter: Callable[[], SoulLink | None]) -> Callable[..., str]:
    def handler(args: dict, **kwargs) -> str:
        args = args if isinstance(args, dict) else {}
        if _refused(name, args):
            return json.dumps({"error": "bad_args"})
        link = link_getter()
        if link is None:
            return json.dumps({"error": "no_body"})
        try:
            answer = link.request_blocking({"t": "tool.call", "name": name, "args": args}, timeout_for(name, args))
        except LinkLost:
            return json.dumps({"error": "no_body"})
        except TimeoutError:
            log.warning("tool: %s timed out", name)
            return json.dumps({"error": "timeout"})
        except Exception as e:  # a tool must answer, whatever happened
            log.warning("tool: %s failed (%s)", name, type(e).__name__)
            return json.dumps({"error": "failed"})
        if answer.get("ok"):
            return json.dumps(answer.get("result") or {})
        return json.dumps({"error": answer.get("error") or "failed"})
    return handler
