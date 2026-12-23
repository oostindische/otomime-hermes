"""Hermes approvals as Otomime cards: which options a card offers, and what each answer means for Hermes.

Pure: no Hermes imports. The phone can approve once, never "for the session" or "always"."""
from __future__ import annotations

import itertools
import re
import time
import unicodedata
from dataclasses import dataclass
from typing import Callable

from .protocol import A_LINK, BARE_URL, speakable, utf16_len

CARD_TTL_MS = 240_000
TITLE_MAX = 60

APPROVE = "Approve"
OPEN_ON_MAC = "Open on Mac"
SKIP = "Skip"
PLUGIN_RULE_SUFFIX = "(plugin approval rule)"

# A request the phone cannot show whole, or that names a link, is never approved from the phone: the person must not
# approve what they cannot read. The card sends them to the Mac (every title is at most TITLE_MAX UTF-16 units).
REVIEW_LONG = "Review a request on your Mac. Too long to show here."
REVIEW_LINK = "Review a request on your Mac. It contains a link."
REVIEW_EMPTY = "Review a request on your Mac."
REVIEW_HIDDEN = "Review a request on your Mac. Part of it can't show here."
# The same, when the Mac cannot open the request (no Hermes Desktop bridge, or no session id): only Skip is left.
UNOPENABLE_LONG = "A request is too long to show here. Answer it on your Mac."
UNOPENABLE_LINK = "A request contains a link. Answer it on your Mac."
UNOPENABLE_EMPTY = "A request is waiting. Answer it on your Mac."
UNOPENABLE_HIDDEN = "Part of a request can't show here. Answer it on your Mac."
_REVIEW_TITLES = {"long": REVIEW_LONG, "link": REVIEW_LINK, "empty": REVIEW_EMPTY, "hidden": REVIEW_HIDDEN}
_UNOPENABLE_TITLES = {"long": UNOPENABLE_LONG, "link": UNOPENABLE_LINK, "empty": UNOPENABLE_EMPTY,
                      "hidden": UNOPENABLE_HIDDEN}

# Link-like tokens: scheme://, www. anywhere, a known scheme and a colon (mailto:, tel:, javascript: ...). A bare
# host.tld/path is matched with speakable's own BARE_URL. The checks run on the NFKC form (fullwidth letters,
# colons and dots) and with invisible characters removed, because the phone strips those before it shows a title.
_LINK = re.compile(r"[a-z][a-z0-9+.\-]*://|www\.|\b(?:mailto|tel|sms|javascript|data|file|ftp|https?):",
                   re.IGNORECASE)


_DOTS = str.maketrans({"\u3002": ".", "\uff61": "."})  # ideographic full stops that NFKC leaves alone
# Cc/Cf (zero-width, bidi, control) characters, Braille blank and Hangul fillers: the phone strips or blanks them.
_BLANKS = frozenset("\u2800\u115f\u1160\u3164\uffa0\u17b4\u17b5")


def _invisible(c: str) -> bool:
    return c in _BLANKS or unicodedata.category(c) in ("Cc", "Cf")


def _is_mark(c: str) -> bool:
    return unicodedata.category(c) in ("Mn", "Me")


def _no_visible_base(text: str) -> bool:
    """Nothing the phone can show: no base character, or a combining mark with no base (at the start or after a
    space). Accents on a letter, Thai or Arabic marks, and an emoji's variation selector are fine."""
    if not any(not _invisible(c) and not _is_mark(c) and not c.isspace() for c in text):
        return True
    return any(_is_mark(c) and (i == 0 or text[i - 1].isspace()) for i, c in enumerate(text))


def _link_like(text: str) -> bool:
    visible = "".join(c for c in text if not _invisible(c))
    for form in (text, visible):
        form = unicodedata.normalize("NFKC", form).translate(_DOTS)
        if _LINK.search(form) is not None or BARE_URL.search(form) is not None:
            return True
    return False


@dataclass(frozen=True)
class ApprovalRequest:
    session_key: str
    request_id: str | None
    chat_id: str
    title: str
    can_approve: bool
    session_id: str | None
    # "long", "link", "empty" or "hidden": the phone cannot show it whole, so it is answered on the Mac
    review: str | None = None


@dataclass(frozen=True)
class Outcome:
    kind: str  # "resolve" or "open"
    req: ApprovalRequest
    choice: str | None  # "once" or "deny" when kind is "resolve"


def _allow_title(command: str, description: str) -> str:
    return description if command.rstrip().endswith(PLUGIN_RULE_SUFFIX) else f"Allow {description}?"


def review_reason(command: str, description: str | None) -> str | None:
    """Why this approval cannot be answered from the phone, or None when it can. The person must never approve what
    they cannot read: the phone shows the description as it is, in full, with no link.
    "link": a link-like token in the raw or the cleaned text, or cleaning replaced something with "a link".
    "long": the raw description does not fit in a title.
    "hidden": cleaning removed or rewrote part of it, or it holds an invisible character (Cc/Cf, Braille blank,
    Hangul filler), or it has no visible base character (only marks): never stripped and then approved.
    "empty": there is nothing to show."""
    raw = " ".join((description or "").split())
    if not raw:
        return "empty"
    spoken = " ".join(speakable(raw).split())
    if _link_like(raw) or _link_like(spoken) or spoken.count(A_LINK) > raw.count(A_LINK):
        return "link"
    if utf16_len(_allow_title(command, raw)) > TITLE_MAX:
        return "long"
    hidden = spoken != raw or any(_invisible(c) for c in raw) or _no_visible_base(raw)
    return "hidden" if hidden else None


def approval_title(command: str, description: str) -> str:
    reason = review_reason(command, description)
    if reason is not None:
        return _REVIEW_TITLES[reason]
    return _allow_title(command, " ".join((description or "").split()))


class Approvals:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._ids = itertools.count(1)
        self._open: dict[str, ApprovalRequest] = {}
        self._deadlines: dict[str, float] = {}

    def show(self, req: ApprovalRequest, can_open: bool, ttl_ms: int = CARD_TTL_MS) -> dict:
        card_id = f"c{next(self._ids)}"
        self._open[card_id] = req
        self._deadlines[card_id] = self._clock() + ttl_ms / 1000
        can_open = can_open and bool(req.session_id)
        title = req.title
        options = []
        if req.review is not None:
            if not can_open:
                title = _UNOPENABLE_TITLES[req.review]
        elif req.can_approve:
            options.append({"id": "once", "label": APPROVE})
        if can_open:
            options.append({"id": "open", "label": OPEN_ON_MAC})
        options.append({"id": "deny", "label": SKIP})
        return {"t": "card", "id": card_id, "kind": "approval", "title": title, "options": options,
                "ttlMs": ttl_ms}

    def any_open(self) -> bool:
        """Whether a card still waits for the person's answer."""
        return bool(self._open)

    def message_id(self, card_id: str) -> str:
        return card_id

    def answer(self, frame: dict) -> Outcome | None:
        req = self._open.pop(str(frame.get("id")), None)
        if req is None:
            return None
        if frame.get("status") == "accepted":
            option = frame.get("optionId")
            if option == "open":
                return Outcome("open", req, None)
            if option == "once" and req.can_approve and req.review is None:
                return Outcome("resolve", req, "once")
        return Outcome("resolve", req, "deny")

    def remaining_ms(self, card_id: str) -> int:
        deadline = self._deadlines.get(card_id)
        if deadline is None:
            return 0
        return max(0, int(round((deadline - self._clock()) * 1000)))

    def withdraw_all(self) -> list[tuple[str, ApprovalRequest]]:
        """Close every open card (the Mac app went away: no answer can come for them)."""
        cards = list(self._open.items())
        self._open.clear()
        return cards

    def timed_out(self, message_id: str) -> str | None:
        return message_id if self._open.pop(message_id, None) is not None else None
