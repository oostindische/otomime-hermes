import pytest

from otomime_plugin.status import StatusTracker, hook_state


@pytest.mark.parametrize("hook,kw,state", [
    ("pre_llm_call", {"platform": "local", "user_message": "hi"}, "thinking"),
    ("pre_tool_call", {"tool_name": "terminal"}, "working"),
    ("pre_tool_call", {"tool_name": "oto_express"}, None),
    ("subagent_start", {}, "working"),
    ("pre_approval_request", {}, "needs_you"),
    ("pre_approval_request", {"surface": "gateway"}, "needs_you"),
    ("pre_approval_request", {"surface": "smart"}, None),  # a model decides, nobody is asked
    ("post_approval_response", {"choice": "once"}, "working"),
    ("post_approval_response", {"choice": "deny"}, "working"),  # the turn goes on after a deny
    ("post_approval_response", {"choice": "smart_approve", "surface": "smart", "decided_by": "aux_llm"}, None),
    ("on_session_end", {"completed": True, "failed": False, "interrupted": False}, "done"),
    ("on_session_end", {"completed": False, "failed": True, "interrupted": False}, "failed"),
    ("on_session_end", {"completed": False, "failed": False, "interrupted": True}, "idle"),
    ("post_tool_call", {"tool_name": "terminal"}, None),
    ("on_human_input_request", {"kind": "clarify", "prompt": "Which folder?"}, "needs_you"),
    ("on_human_input_request", {"kind": "sudo"}, "needs_you"),
    ("on_human_input_resolved", {"kind": "clarify", "outcome": "answered"}, "working"),
    ("on_human_input_resolved", {"kind": "approval", "outcome": "deny"}, "working"),
    ("on_human_input_resolved", {"kind": "approval", "outcome": "timeout"}, "working"),
    ("agent_loop_stopped", {"reason": "stop"}, "idle"),
])
def test_hook_states(hook, kw, state):
    assert hook_state(hook, **kw) == state


def test_repeated_states_are_posted_once():
    posted = []
    tracker = StatusTracker(posted.append)
    for state in ("thinking", "thinking", "working", "working", "thinking"):
        tracker.set(state)
    assert posted == [{"t": "status", "state": s} for s in ("thinking", "working", "thinking")]
