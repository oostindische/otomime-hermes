"""Hermes lifecycle hooks: Oto's status, the approval gate for ruled tools, verified results, and the session ids
"Open on Mac" needs. Hermes is Oto's soul, so the status follows Hermes in every session (Desktop, cron, any
platform); only the state crosses over, never text. The gate, the results and the session ids stay with Otomime
sessions. A process without the link (a terminal `hermes` session) relays the state to the gateway, which holds it.
Hooks run on Hermes's threads and never raise (a raising pre_tool_call would block the tool)."""
from __future__ import annotations

import logging

from .relay import send_state
from .results import Results
from .status import StatusTracker, hook_state

PLATFORM = "otomime"
HOOKS = ("pre_llm_call", "pre_tool_call", "post_tool_call", "subagent_start", "pre_approval_request",
         "post_approval_response", "on_human_input_request", "on_human_input_resolved", "agent_loop_stopped",
         "on_session_end")

log = logging.getLogger("otomime")


def _adapter():
    from .adapter import current
    return current()


def _relay_state(state: str) -> None:
    send_state(state)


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

    relayed = StatusTracker(lambda frame: _relay_state(frame["state"]))  # one send per change, not per tool

    def set_status(hook: str, kw: dict) -> None:
        state = hook_state(hook, **kw)
        if state is None:
            return
        adapter = _adapter()
        if adapter is not None:
            adapter.status.set(state)
        else:
            relayed.set(state)

    def guarded(hook: str, body):
        def callback(**kw):
            # The status first and on its own: a failing status never skips the gate below.
            try:
                set_status(hook, kw)
            except Exception as e:
                log.warning("hook: %s status failed (%s)", hook, type(e).__name__)
            try:
                if body is None or not ours(kw):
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
        adapter = _adapter()
        if adapter is not None and kw.get("session_key") and kw.get("session_id"):
            adapter.note_session(str(kw["session_key"]), str(kw["session_id"]))

    bodies = {
        "pre_llm_call": None,  # status only; returning anything here would add context to the turn
        "pre_tool_call": pre_tool_call,
        "post_tool_call": post_tool_call,
        "subagent_start": None,
        "pre_approval_request": pre_approval_request,
        "post_approval_response": None,
        "on_human_input_request": None,
        "on_human_input_resolved": None,
        "agent_loop_stopped": None,
        "on_session_end": None,
    }
    for hook in HOOKS:
        ctx.register_hook(hook, guarded(hook, bodies[hook]))
