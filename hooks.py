"""Hermes lifecycle hooks for Otomime sessions: Oto's status, the approval gate for ruled tools, verified results, and
the session ids "Open on Mac" needs. Hooks run on Hermes's threads; each is filtered to Otomime sessions and never
raises (a raising pre_tool_call would block the tool)."""
from __future__ import annotations

import logging

from .results import Results
from .status import hook_state

PLATFORM = "otomime"
HOOKS = ("pre_tool_call", "post_tool_call", "subagent_start", "pre_approval_request", "post_approval_response",
         "on_session_end")

log = logging.getLogger("otomime")


def _adapter():
    from .adapter import current
    return current()


def _session_key() -> str | None:
    try:
        from gateway.session_context import get_session_env
        return get_session_env("HERMES_SESSION_KEY") or None
    except Exception:
        return None


def register_hooks(ctx, results: Results) -> None:
    def ours(kw: dict) -> bool:
        platform = kw.get("platform")
        if platform is not None:
            return str(getattr(platform, "value", platform)) == PLATFORM
        return ctx.session_surface() == PLATFORM

    def set_status(hook: str, kw: dict) -> None:
        state = hook_state(hook, **kw)
        adapter = _adapter()
        if state is not None and adapter is not None:
            adapter.status.set(state)

    def guarded(hook: str, body):
        def callback(**kw):
            try:
                if not ours(kw):
                    return None
                return body(kw)
            except Exception as e:
                log.warning("hook: %s failed (%s)", hook, type(e).__name__)
                return None
        callback.__name__ = f"otomime_{hook}"
        return callback

    def pre_tool_call(kw):
        # Fails closed: nothing beside the gate can skip it, and a gate that fails still asks for a ruled tool.
        name = str(kw.get("tool_name", ""))
        try:
            set_status("pre_tool_call", kw)
        except Exception as e:
            log.warning("hook: pre_tool_call status failed (%s)", type(e).__name__)
        try:
            return results.gate(name, kw.get("args") or {})
        except Exception as e:
            log.warning("hook: gate failed (%s), asking", type(e).__name__)
            return results.must_ask(name)

    def post_tool_call(kw):
        session_key = _session_key()
        if session_key:
            results.tool_finished(session_key, str(kw.get("tool_name", "")), str(kw.get("status", "")),
                                  kw.get("result") if isinstance(kw.get("result"), str) else "")

    def pre_approval_request(kw):
        set_status("pre_approval_request", kw)
        adapter = _adapter()
        if adapter is not None and kw.get("session_key") and kw.get("session_id"):
            adapter.note_session(str(kw["session_key"]), str(kw["session_id"]))

    bodies = {
        "pre_tool_call": pre_tool_call,
        "post_tool_call": post_tool_call,
        "subagent_start": lambda kw: set_status("subagent_start", kw),
        "pre_approval_request": pre_approval_request,
        "post_approval_response": lambda kw: set_status("post_approval_response", kw),
        "on_session_end": lambda kw: set_status("on_session_end", kw),
    }
    for hook in HOOKS:
        ctx.register_hook(hook, guarded(hook, bodies[hook]))
