import pytest

from otomime_plugin.status import StatusTracker, hook_state


@pytest.mark.parametrize("hook,kw,state", [
    ("pre_tool_call", {"tool_name": "terminal"}, "working"),
    ("pre_tool_call", {"tool_name": "oto_express"}, None),
    ("subagent_start", {}, "working"),
    ("pre_approval_request", {}, "needs_you"),
    ("post_approval_response", {"choice": "once"}, "working"),
    ("post_approval_response", {"choice": "deny"}, None),
    ("on_session_end", {"completed": True, "failed": False, "interrupted": False}, "done"),
    ("on_session_end", {"completed": False, "failed": True, "interrupted": False}, "failed"),
    ("on_session_end", {"completed": False, "failed": False, "interrupted": True}, "idle"),
    ("post_tool_call", {"tool_name": "terminal"}, None),
])
def test_hook_states(hook, kw, state):
    assert hook_state(hook, **kw) == state


def test_repeated_states_are_posted_once():
    posted = []
    tracker = StatusTracker(posted.append)
    for state in ("thinking", "thinking", "working", "working", "thinking"):
        tracker.set(state)
    assert posted == [{"t": "status", "state": s} for s in ("thinking", "working", "thinking")]
