import pytest

from otomime_plugin import hooks
from otomime_plugin.results import ActionRule, Results
from otomime_plugin.status import StatusTracker

SK = "agent:main:otomime:dm:oto-1"
RULE = ActionRule("send_mail", "id", lambda a: "Send the email?")


class Ctx:
    def __init__(self, surface="otomime"):
        self.surface = surface
        self.hooks = {}

    def register_hook(self, name, callback, **kw):
        self.hooks[name] = callback

    def session_surface(self):
        return self.surface


class FakeAdapter:
    def __init__(self):
        self.posted = []
        self.status = StatusTracker(self.posted.append)
        self.sessions = {}

    def post(self, frame):
        self.posted.append(frame)

    def note_session(self, session_key, session_id):
        self.sessions[session_key] = session_id


@pytest.fixture
def adapter(monkeypatch):
    fake = FakeAdapter()
    monkeypatch.setattr(hooks, "_adapter", lambda: fake)
    monkeypatch.setattr(hooks, "_session_key", lambda: SK)
    return fake


def install(surface="otomime"):
    ctx = Ctx(surface)
    results = Results((RULE,), lambda frame: None)
    hooks.register_hooks(ctx, results)
    return ctx, results


def test_registers_the_six_hooks():
    ctx, _ = install()
    assert set(ctx.hooks) == set(hooks.HOOKS) == {
        "pre_tool_call", "post_tool_call", "subagent_start", "pre_approval_request", "post_approval_response",
        "on_session_end"}


def test_oto_shows_what_hermes_does_in_every_session(adapter):
    # Hermes is Oto's soul: work in a Desktop chat, a cron job or any platform shows on the face.
    ctx, _ = install(surface="desktop")
    assert ctx.hooks["pre_tool_call"](tool_name="terminal", args={"command": "ls"}) is None
    ctx.hooks["pre_approval_request"](session_key="agent:main:desktop:x", session_id="s-1", command="rm",
                                      description="d", surface="gateway")
    ctx.hooks["post_approval_response"](choice="once")
    ctx.hooks["on_session_end"](platform="desktop", completed=True, failed=False, interrupted=False)
    assert adapter.posted == [{"t": "status", "state": s} for s in ("working", "needs_you", "working", "done")]


def test_other_sessions_are_never_gated_noted_or_reported(adapter):
    # Only the state crosses over: the gate, "Open on Mac" session ids and verified results stay Otomime's.
    ctx, _ = install(surface="telegram")
    assert ctx.hooks["pre_tool_call"](tool_name="send_mail", args={}) is None
    ctx.hooks["pre_approval_request"](session_key=SK, session_id="s-1", command="rm", description="d")
    ctx.hooks["post_tool_call"](tool_name="send_mail", args={}, result='{"id": "m1"}', status="ok")
    assert adapter.sessions == {}
    assert all(frame["t"] == "status" for frame in adapter.posted)


def test_oto_tools_never_show_as_work_in_any_session(adapter):
    ctx, _ = install(surface="desktop")
    ctx.hooks["pre_tool_call"](tool_name="oto_show_card", args={})
    assert adapter.posted == []


def test_pre_tool_call_sets_working_and_gates(adapter):
    ctx, _ = install()
    gate = ctx.hooks["pre_tool_call"](tool_name="send_mail", args={"to": "x"})
    assert gate == {"action": "approve", "message": "Send the email?", "rule_key": "otomime:send_mail"}
    assert adapter.posted == [{"t": "status", "state": "working"}]


def test_session_end_uses_its_platform(adapter):
    ctx, _ = install(surface="telegram")
    ctx.hooks["on_session_end"](platform="otomime", completed=True, failed=False, interrupted=False)
    assert adapter.posted == [{"t": "status", "state": "done"}]


def test_post_tool_call_reports_a_verified_result(adapter):
    ctx = Ctx()
    posted = []
    hooks.register_hooks(ctx, Results((RULE,), posted.append))
    ctx.hooks["post_tool_call"](tool_name="send_mail", args={}, result='{"id": "m1"}', status="ok")
    assert posted == [{"t": "result", "id": "r1", "status": "done"}]


def test_a_hook_that_throws_returns_none(adapter, monkeypatch):
    ctx, _ = install()

    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(hooks, "hook_state", boom)
    assert ctx.hooks["subagent_start"]() is None


def test_a_failing_status_never_skips_the_gate(monkeypatch):
    # A ruled tool must never run unasked because something beside the gate failed.
    def boom():
        raise RuntimeError("x")
    monkeypatch.setattr(hooks, "_adapter", boom)
    ctx, _ = install()
    gate = ctx.hooks["pre_tool_call"](tool_name="send_mail", args={"to": "x"})
    assert gate == {"action": "approve", "message": "Send the email?", "rule_key": "otomime:send_mail"}


def test_a_failing_gate_still_asks_for_a_ruled_tool(adapter, monkeypatch):
    ctx, results = install()

    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(results, "gate", boom)
    assert ctx.hooks["pre_tool_call"](tool_name="send_mail", args={}) == {
        "action": "approve", "message": "Allow this action?", "rule_key": "otomime:send_mail"}
    assert ctx.hooks["pre_tool_call"](tool_name="terminal", args={}) is None


def test_a_title_that_fails_still_asks():
    rule = ActionRule("send_mail", "message_id", lambda args: 1 / 0)
    assert Results((rule,), lambda frame: None).gate("send_mail", {}) == {
        "action": "approve", "message": "Allow this action?", "rule_key": "otomime:send_mail"}


def test_approval_note_reaches_the_adapter(adapter):
    ctx, _ = install()
    ctx.hooks["pre_approval_request"](session_key=SK, session_id="sess-1", command="rm", description="d",
                                      surface="gateway")
    assert adapter.sessions == {SK: "sess-1"}
    assert adapter.posted == [{"t": "status", "state": "needs_you"}]


def test_no_adapter_means_nothing_happens(monkeypatch):
    monkeypatch.setattr(hooks, "_adapter", lambda: None)
    ctx, _ = install()
    assert ctx.hooks["pre_tool_call"](tool_name="terminal", args={}) is None
    ctx.hooks["pre_approval_request"](session_key=SK, session_id="s")
