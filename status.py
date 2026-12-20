"""Oto's status from what Hermes is doing. Pure: no Hermes imports."""
from __future__ import annotations

from typing import Callable


def hook_state(hook: str, **kw) -> str | None:
    if hook == "pre_llm_call":
        # Once at the start of every turn: a turn may answer with no tool at all.
        return "thinking"
    if hook == "pre_tool_call":
        return None if str(kw.get("tool_name", "")).startswith("oto_") else "working"
    if hook == "subagent_start":
        return "working"
    if hook in ("pre_approval_request", "post_approval_response") and kw.get("surface") == "smart":
        return None  # Hermes's smart approval: a model decides, nobody is asked
    if hook == "pre_approval_request":
        return "needs_you"
    if hook == "post_approval_response":
        return "working"  # approved or denied, the turn goes on (on_session_end follows)
    if hook == "on_human_input_request":
        # Any wait for a person: an approval, a clarify question, a sudo password, an MCP question.
        return "needs_you"
    if hook == "on_human_input_resolved":
        # Answered, denied or timed out, the turn goes on (and on_session_end follows).
        return "working"
    if hook == "agent_loop_stopped":
        return "idle"
    if hook == "on_session_end":
        if kw.get("failed"):
            return "failed"
        if kw.get("interrupted"):
            return "idle"
        if kw.get("completed"):
            return "done"
    return None


class StatusTracker:
    def __init__(self, post: Callable[[dict], None]):
        self._post = post
        self._last: str | None = None

    def set(self, state: str) -> None:
        if state != self._last:
            self._last = state
            self._post({"t": "status", "state": state})
