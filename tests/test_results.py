import json

from otomime_plugin.results import ACTION_RULES, ActionRule, Results

SK = "agent:main:otomime:dm:oto-1"
RULE = ActionRule("send_mail", "id", lambda a: f"Send the email to {a['to']}?")


def results():
    posted = []
    return Results((RULE,), posted.append), posted


def test_no_rules_ship_yet():
    assert ACTION_RULES == ()


def test_gate_asks_for_ruled_tools_only():
    r, _ = results()
    assert r.gate("send_mail", {"to": "Li Wei"}) == {
        "action": "approve", "message": "Send the email to Li Wei?", "rule_key": "otomime:send_mail"}
    assert r.gate("terminal", {"command": "ls"}) is None


def test_done_needs_ok_and_the_success_id():
    r, posted = results()
    r.tool_finished(SK, "send_mail", "ok", json.dumps({"id": "m1"}))
    assert posted == [{"t": "result", "id": "r1", "status": "done"}]


def test_ok_without_the_id_is_unverified():
    r, posted = results()
    r.tool_finished(SK, "send_mail", "ok", json.dumps({"ok": False}))
    r.tool_finished(SK, "send_mail", "ok", "not json")
    assert [(p["status"], p["reason"]) for p in posted] == [("unverified", "no_success_id")] * 2


def test_error_is_failed():
    r, posted = results()
    r.tool_finished(SK, "send_mail", "error", json.dumps({"error": "smtp"}))
    assert posted[0]["status"] == "failed"


def test_blocked_is_failed_as_blocked():
    r, posted = results()
    r.tool_finished(SK, "send_mail", "blocked", "BLOCKED")
    assert (posted[0]["status"], posted[0]["reason"]) == ("failed", "blocked")


def test_done_carries_the_accepted_card_once():
    r, posted = results()
    r.card_accepted(SK, "c3")
    r.tool_finished(SK, "send_mail", "ok", json.dumps({"id": "m1"}))
    r.tool_finished(SK, "send_mail", "ok", json.dumps({"id": "m2"}))
    assert posted[0]["cardId"] == "c3"
    assert "cardId" not in posted[1]


def test_unruled_tools_post_nothing():
    r, posted = results()
    r.card_accepted(SK, "c3")
    r.tool_finished(SK, "terminal", "ok", json.dumps({"id": "x"}))
    assert posted == []
