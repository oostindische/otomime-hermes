import pytest

from otomime_plugin.cards import (CARD_TTL_MS, REVIEW_EMPTY, REVIEW_HIDDEN, REVIEW_LINK, REVIEW_LONG,
                                  UNOPENABLE_EMPTY, UNOPENABLE_HIDDEN, UNOPENABLE_LINK, UNOPENABLE_LONG,
                                  ApprovalRequest, Approvals, approval_title, review_reason)
from otomime_plugin.protocol import utf16_len

ALL_REVIEW_TITLES = [REVIEW_EMPTY, REVIEW_LONG, REVIEW_LINK, REVIEW_HIDDEN, UNOPENABLE_EMPTY, UNOPENABLE_LONG,
                     UNOPENABLE_LINK, UNOPENABLE_HIDDEN]


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def request(can_approve=True, session_id="sess-1"):
    return ApprovalRequest(session_key="agent:main:otomime:dm:oto-1", request_id="r1", chat_id="oto-1",
                           title="Allow recursive delete?", can_approve=can_approve, session_id=session_id)


def options(card):
    return [(o["id"], o["label"]) for o in card["options"]]


def test_approval_card_offers_approve_open_skip():
    card = Approvals().show(request(), can_open=True)
    assert card["t"] == "card" and card["kind"] == "approval"
    assert card["title"] == "Allow recursive delete?"
    assert options(card) == [("once", "Approve"), ("open", "Open on Mac"), ("deny", "Skip")]
    assert card["ttlMs"] == CARD_TTL_MS == 240000
    assert not any(o.get("default") for o in card["options"])


def test_deny_only_request_offers_no_approve():
    card = Approvals().show(request(can_approve=False), can_open=True)
    assert [o for o, _ in options(card)] == ["open", "deny"]


def test_no_open_without_a_session_id():
    approvals = Approvals()
    assert [o for o, _ in options(approvals.show(request(session_id=None), can_open=True))] == ["once", "deny"]
    assert [o for o, _ in options(approvals.show(request(), can_open=False))] == ["once", "deny"]


def test_titles():
    assert approval_title("rm -rf x", "recursive delete") == "Allow recursive delete?"
    assert approval_title("send_email (plugin approval rule)", "Send the reply to Li Wei?") == "Send the reply to Li Wei?"
    assert approval_title("x", "") == REVIEW_EMPTY
    assert approval_title("x", "d" * 70) == REVIEW_LONG
    assert approval_title("x", "fetch https://a.b/c") == REVIEW_LINK


def test_accept_once_resolves_once():
    approvals = Approvals()
    card = approvals.show(request(), can_open=True)
    outcome = approvals.answer({"t": "card.answer", "id": card["id"], "status": "accepted", "optionId": "once"})
    assert (outcome.kind, outcome.choice, outcome.req) == ("resolve", "once", request())


@pytest.mark.parametrize("answer", [
    {"status": "accepted", "optionId": "deny"}, {"status": "expired"}, {"status": "withdrawn"}])
def test_expired_and_withdrawn_resolve_deny_once(answer):
    approvals = Approvals()
    card = approvals.show(request(), can_open=True)
    frame = {"t": "card.answer", "id": card["id"], **answer}
    outcome = approvals.answer(frame)
    assert (outcome.kind, outcome.choice) == ("resolve", "deny")
    assert approvals.answer(frame) is None


def test_unknown_card_is_ignored():
    assert Approvals().answer({"t": "card.answer", "id": "c9", "status": "accepted", "optionId": "once"}) is None


def test_open_then_reshow_keeps_the_deadline():
    clock = Clock()
    approvals = Approvals(clock)
    card = approvals.show(request(), can_open=True)
    clock.now = 100.0
    outcome = approvals.answer({"t": "card.answer", "id": card["id"], "status": "accepted", "optionId": "open"})
    assert (outcome.kind, outcome.choice) == ("open", None)
    assert approvals.remaining_ms(card["id"]) == 140000
    again = approvals.show(outcome.req, can_open=True, ttl_ms=approvals.remaining_ms(card["id"]))
    assert again["id"] != card["id"]
    assert again["ttlMs"] == 140000
    clock.now = 150.0
    assert approvals.remaining_ms(again["id"]) == 90000


def test_remaining_is_never_negative():
    clock = Clock()
    approvals = Approvals(clock)
    card = approvals.show(request(), can_open=True)
    clock.now = 1000.0
    assert approvals.remaining_ms(card["id"]) == 0


def test_hermes_timeout_dismisses_the_open_card():
    approvals = Approvals()
    card = approvals.show(request(), can_open=True)
    assert approvals.timed_out(approvals.message_id(card["id"])) == card["id"]
    assert approvals.answer({"t": "card.answer", "id": card["id"], "status": "expired"}) is None
    assert approvals.timed_out(approvals.message_id(card["id"])) is None


def test_titles_are_measured_as_the_mac_app_measures_them():
    # Kotlin counts UTF-16 units: an emoji is two. 58 letters plus one emoji is 61 units, over the 60 limit.
    assert approval_title("x", "a" * 52 + "😀") == REVIEW_LONG
    assert approval_title("x", "a" * 51 + "😀") == "Allow " + "a" * 51 + "😀?"


def test_withdraw_all_closes_every_open_card():
    approvals = Approvals()
    first = approvals.show(request(), can_open=True)
    second = approvals.show(request(), can_open=True)
    assert [card_id for card_id, _ in approvals.withdraw_all()] == [first["id"], second["id"]]
    assert approvals.withdraw_all() == []


def test_review_titles_fit_the_phone_and_are_named_constants():
    assert REVIEW_LONG == "Review a request on your Mac. Too long to show here."
    assert REVIEW_LINK == "Review a request on your Mac. It contains a link."
    assert REVIEW_EMPTY == "Review a request on your Mac."
    assert REVIEW_HIDDEN == "Review a request on your Mac. Part of it can't show here."
    for title in ALL_REVIEW_TITLES:
        assert utf16_len(title) <= 60
    for title in (UNOPENABLE_EMPTY, UNOPENABLE_LONG, UNOPENABLE_LINK, UNOPENABLE_HIDDEN):
        assert title.endswith("Answer it on your Mac.")


@pytest.mark.parametrize("description", [
    "open https://bank.example/acct", "open http://a.b", "ftp://host/file", "open www.bank.example now",
    "see WWW.Bank.Example", "Open HTTPS://A.B", "[docs](https://a.b/c)", "<https://a.b/c>",
    "[click](javascript:alert(1))", "open mailto:a@b.c", "open bank.example/acct", "open b\u0430nk.example/acct",
    "delete ~/notes and open bank.example/acct", "fetch awww.bank.example", "tel:+123", "call TEL:+123",
    "data:text/html,hi", "javascript:alert(1)", "sms:+123", "file:/etc/hosts", "see ftp:x", "see Http:x"])
def test_a_description_with_a_link_is_for_review(description):
    assert review_reason("x", description) == "link"
    assert approval_title("x", description) == REVIEW_LINK


@pytest.mark.parametrize("description", [
    "recursive delete", "Send the reply to Li Wei?", "open www", "a.b is fine", "note: x", "delete old logs",
    "run the metadata: step", "Fix version 1.2 of the report", "  delete   old\nlogs "])
def test_a_plain_description_is_phone_approvable(description):
    assert review_reason("x", description) is None


def test_review_reasons():
    assert review_reason("x", "") == "empty" and review_reason("x", None) == "empty"
    assert review_reason("x", "  \n ") == "empty"
    assert review_reason("x", "d" * 70) == "long"
    assert review_reason("x", "a" * 51 + "😀") is None
    assert review_reason("x", "a" * 52 + "😀") == "long"
    # the plugin-rule form shows the description alone, so it fits where "Allow ...?" would not
    assert review_reason("send (plugin approval rule)", "a" * 60) is None
    assert review_reason("send", "a" * 60) == "long"


def review_request(reason, can_approve=True, session_id="sess-1"):
    return ApprovalRequest(session_key="agent:main:otomime:dm:oto-1", request_id="r1", chat_id="oto-1",
                           title=approval_title("x", {"long": "d" * 70, "link": "see https://a.b", "empty": "", "hidden": "run `ls`"}[reason]),
                           can_approve=can_approve, session_id=session_id, review=reason)


@pytest.mark.parametrize("reason,title", [("long", REVIEW_LONG), ("link", REVIEW_LINK), ("empty", REVIEW_EMPTY)])
def test_a_review_request_offers_open_and_skip_only(reason, title):
    card = Approvals().show(review_request(reason), can_open=True)
    assert card["title"] == title
    assert options(card) == [("open", "Open on Mac"), ("deny", "Skip")]
    assert card["kind"] == "approval"


@pytest.mark.parametrize("reason,title", [("long", UNOPENABLE_LONG), ("link", UNOPENABLE_LINK),
                                          ("empty", UNOPENABLE_EMPTY)])
def test_a_review_request_the_mac_cannot_open_is_skip_only(reason, title):
    approvals = Approvals()
    assert (card := approvals.show(review_request(reason), can_open=False))["title"] == title
    assert options(card) == [("deny", "Skip")]
    no_session = approvals.show(review_request(reason, session_id=None), can_open=True)
    assert no_session["title"] == title and options(no_session) == [("deny", "Skip")]


def test_a_review_request_never_offers_approve_even_if_hermes_allows_once():
    for can_open in (True, False):
        card = Approvals().show(review_request("long", can_approve=True), can_open=can_open)
        assert "once" not in [o["id"] for o in card["options"]]


def test_a_forged_once_on_a_review_request_is_refused():
    approvals = Approvals()
    card = approvals.show(review_request("link", can_approve=True), can_open=True)
    outcome = approvals.answer({"t": "card.answer", "id": card["id"], "status": "accepted", "optionId": "once"})
    assert (outcome.kind, outcome.choice) == ("resolve", "deny")


def test_open_on_a_review_request_still_opens():
    approvals = Approvals()
    card = approvals.show(review_request("long"), can_open=True)
    outcome = approvals.answer({"t": "card.answer", "id": card["id"], "status": "accepted", "optionId": "open"})
    assert outcome.kind == "open"


@pytest.mark.parametrize("description", [
    "safe ```rm -rf /```", "delete ~/notes/today.md", "delete /Users/me/x.py", "<b>delete</b> it", "**delete** it",
    "- delete it", "```rm -rf /```", "run `ls`"])
def test_a_description_that_is_rewritten_is_hidden_and_for_review(description):
    assert review_reason("x", description) == "hidden"
    assert approval_title("x", description) == REVIEW_HIDDEN


def test_cleaning_that_hides_length_is_judged_on_the_raw_text():
    assert review_reason("x", "x" * 30 + " ```" + "y" * 100 + "```") == "long"


def test_link_wins_over_long_and_hidden():
    assert review_reason("x", "d" * 70 + " https://a.b") == "link"
    assert review_reason("x", "delete ~/a/b.txt https://a.b") == "link"
    assert review_reason("x", "```rm -rf /``` https://a.b") == "link"


def test_hidden_request_titles():
    approvals = Approvals()
    req = review_request("hidden")
    assert approvals.show(req, can_open=True)["title"] == REVIEW_HIDDEN
    assert approvals.show(req, can_open=False)["title"] == UNOPENABLE_HIDDEN


@pytest.mark.parametrize("description", [
    "open http\u200b://a.b", "ww\u200bw.a.b", "bank\u200b.example/x", "mail\u200bto:a@b.c", "java\u200bscript:x",
    "open h\u2060ttps://a.b", "open \u200bhttps://a.b",
    "\uff28\uff34\uff34\uff30://a.b", "open https\uff1a//a.b", "open \uff57\uff57\uff57.a.b", "bank\u3002example/x",
    "bank\uff0eexample/x", "bank\uff61example/x", "\uff54\uff45\uff4c:+123"])
def test_a_link_hidden_by_invisible_or_fullwidth_characters_is_a_link(description):
    assert review_reason("x", description) == "link"
    assert approval_title("x", description) == REVIEW_LINK


@pytest.mark.parametrize("description", [
    "\u200b", "\x00", "\u202e", "\u2800", "\u115f", "\u1160", "\u3164", "\uffa0", "\u200b\u200b\u200b",
    "rm\u202e -rf", "delete\u200b it", "delete\x07 it", "delete it\ufeff", "a\u00ad b", "\u2066delete\u2069"])
def test_invisible_characters_are_never_stripped_and_approved(description):
    assert review_reason("x", description) == "hidden"
    assert approval_title("x", description) == REVIEW_HIDDEN


def test_ordinary_whitespace_is_not_hidden():
    for description in ("delete old logs\nnow", "delete\told\r\nlogs", "delete\u00a0old logs", "delete\u2003old"):
        assert review_reason("x", description) is None
    assert approval_title("x", "delete old logs\nnow") == "Allow delete old logs now?"


@pytest.mark.parametrize("description", [
    "\u034f", "\u17b4", "\u17b5", "\ufe0f", "\u034f\u17b4\ufe0f", "\u0301", "\u20dd", "\u034f \ufe0f",
    "delete \u0301it", "\u0301delete it", "delete \ufe0f", "delete it \u034f"])
def test_invisible_marks_and_marks_without_a_base_are_hidden(description):
    assert review_reason("x", description) == "hidden"
    assert approval_title("x", description) == REVIEW_HIDDEN


@pytest.mark.parametrize("description", [
    "caf\u00e9", "cafe\u0301", "delete caf\u00e9 files", "\u0e25\u0e1a\u0e44\u0e1f\u0e25\u0e4c\u0e40\u0e01\u0e48\u0e32",
    "\u062d\u0630\u0641 \u0627\u0644\u0645\u0644\u0641\u0627\u062a \u0627\u0644\u0642\u062f\u064a\u0645\u0629",
    "\u0627\u0644\u0639\u064e\u0631\u064e\u0628\u0650\u064a\u0651\u064e\u0629", "delete \U0001f4c1\ufe0f", "\u2764\ufe0f",
    "\u5220\u9664\u65e7\u65e5\u5fd7", "delete \u0928\u092e\u0938\u094d\u0924\u0947"])
def test_ordinary_accented_and_non_latin_text_stays_approvable(description):
    assert review_reason("x", description) is None


@pytest.mark.parametrize("description", [
    "\u8bf7\u8bbf\u95eehttps://bank.example/acct", "\u8bf7\u8bbf\u95eewww.bank.example",
    "\u8bf7\u8bbf\u95ee\u94f6\u884c.example/acct", "\u8bf7\u8bbf\u95eemailto:a@b.c"])
def test_a_link_glued_to_cjk_text_is_a_link(description):
    assert review_reason("x", description) == "link"
    assert approval_title("x", description) == REVIEW_LINK
