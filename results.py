"""The truthfulness rule (spec §5.2, SOUL-SOCKET.md "Truthfulness"): a `result` with status `done` is posted only from
code that read the tool's actual successful result, never because the model said so.

An ActionRule names a tool whose success Otomime may confirm, the result field that proves it (a sent-message id), and
the approval card title asked before it runs. Pure: no Hermes imports."""
from __future__ import annotations

import itertools
import json
from dataclasses import dataclass
from typing import Callable


FALLBACK_TITLE = "Allow this action?"


@dataclass(frozen=True)
class ActionRule:
    tool: str
    success_key: str
    title: Callable[[dict], str]


ACTION_RULES: tuple[ActionRule, ...] = ()  # plan 5b adds the email connector's rule


class Results:
    def __init__(self, rules, post: Callable[[dict], None]):
        self._rules = {rule.tool: rule for rule in rules}
        self._post = post
        self._accepted: dict[str, str] = {}
        self._ids = itertools.count(1)

    def gate(self, tool_name: str, args: dict) -> dict | None:
        rule = self._rules.get(tool_name)
        if rule is None:
            return None
        try:
            message = rule.title(args if isinstance(args, dict) else {})
        except Exception:
            message = FALLBACK_TITLE  # a title that fails still asks: a ruled tool never runs unasked
        return {"action": "approve", "message": message, "rule_key": f"otomime:{tool_name}"}

    def must_ask(self, tool_name: str) -> dict | None:
        """The fail-closed answer for a ruled tool when the gate itself failed."""
        if tool_name not in self._rules:
            return None
        return {"action": "approve", "message": FALLBACK_TITLE, "rule_key": f"otomime:{tool_name}"}

    def card_accepted(self, session_key: str, card_id: str) -> None:
        self._accepted[session_key] = card_id

    def tool_finished(self, session_key: str, tool_name: str, status: str, result: str) -> None:
        rule = self._rules.get(tool_name)
        if rule is None:
            return
        frame = {"t": "result", "id": f"r{next(self._ids)}"}
        if status == "ok" and _success_id(result, rule.success_key):
            frame["status"] = "done"
        elif status == "error":
            frame["status"] = "failed"
        elif status == "blocked":
            frame.update(status="failed", reason="blocked")
        else:
            frame.update(status="unverified", reason="no_success_id")
        card_id = self._accepted.pop(session_key, None)
        if card_id is not None:
            frame["cardId"] = card_id
        self._post(frame)


def _success_id(result: str, key: str) -> bool:
    try:
        data = json.loads(result)
    except (TypeError, ValueError):
        return False
    return isinstance(data, dict) and bool(data.get(key))
