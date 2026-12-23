"""The Otomime messaging platform for Hermes: utterances in, speech, cards and status out, over the soul socket.

Runs on the Hermes gateway's event loop. Tools and hooks (other threads) reach it through `current()`."""
from __future__ import annotations

import asyncio
import itertools
import logging
import os
from datetime import datetime, timezone
from typing import Callable

from gateway.config import Platform, PlatformConfig
from gateway.platforms.base import BasePlatformAdapter, SendResult
from gateway.platforms.event import MessageEvent, MessageType
from tools.approval import resolve_gateway_approval_card

from .cards import ApprovalRequest, Approvals, approval_title, review_reason
from .chats import Chats
from .link import REDIAL_DELAYS, SoulLink
from .relay import StatusRelay, status_socket_path
from .protocol import fit_say, language_of, speakable
from .status import StatusTracker

PLATFORM = "otomime"
HOME_CHAT = "home"  # the home channel register() seeds (cron deliveries go here)
NOT_LINKED = "otomime_not_linked"

log = logging.getLogger("otomime")
_current: "OtomimeAdapter | None" = None
_relay: StatusRelay | None = None  # one per gateway process; it follows whichever adapter is current


def _relayed(state: str) -> None:
    if _current is not None:
        _current.status.set(state)


def socket_path() -> str:
    return os.environ.get("OTOMIME_SOUL_SOCKET") or os.path.expanduser(
        "~/Library/Application Support/Otomime/soul.sock")


def current() -> "OtomimeAdapter | None":
    return _current


def _hermes_version() -> str:
    try:  # the install stamp; the package metadata of Hermes's editable install says 0.0.0
        import hermes_cli
        return str(hermes_cli.__version__) or "unknown"
    except Exception:
        return "unknown"


class OtomimeAdapter(BasePlatformAdapter):
    # Speech cannot be edited: no streamed partial replies (Hermes reads this flag before streaming).
    SUPPORTS_MESSAGE_EDITING = False

    def __init__(self, config: PlatformConfig, *, opener: Callable[[str], None] | None = None,
                 link_factory=SoulLink, results=None):
        super().__init__(config=config, platform=Platform(PLATFORM))
        config.gateway_restart_notification = False  # "Gateway online" pings are chat-app noise, not speech
        self.link = link_factory(socket_path(), _hermes_version(), self._on_frame, delays=REDIAL_DELAYS,
                                 on_lost=self._on_lost)
        self._body: dict | None = None
        self.approvals = Approvals()
        self.chats = Chats()
        self.status = StatusTracker(self.post)
        self.last_presence: dict | None = None
        self._opener = opener
        self._results = results
        self._sessions: dict[str, str] = {}
        self._ids = itertools.count(1)

    # ---- Hermes platform API

    async def connect(self, *, is_reconnect: bool = False) -> bool:
        global _current, _relay
        _current = self
        self.link.start()
        if _relay is None:  # terminal sessions' states, see relay.py
            relay = StatusRelay(status_socket_path(), _relayed)
            _relay = relay if await relay.start() else None
        self._mark_connected()
        self._wire_plugin_handlers(None)
        return True

    async def disconnect(self) -> None:
        global _current, _relay
        await self.link.stop()
        self._mark_disconnected()
        if _current is self:
            _current = None
            relay, _relay = _relay, None
            if relay is not None:
                await relay.stop()

    async def send(self, chat_id: str, content: str, reply_to: str | None = None,
                   metadata: dict | None = None) -> SendResult:
        metadata = metadata or {}
        if metadata.get("_interim_send"):
            if (content or "").lstrip().startswith("```"):
                # Hermes's full-command preview for a long approval: Otomime cannot show it, and reporting
                # success would lift the request's Deny-only mark (nobody approves what they could not read).
                return SendResult(success=False, error="not_speakable")
            # An open approval card keeps needs_you: the turn's text before the tool call can land after the card.
            if not self.approvals.any_open():
                self.status.set("working")
            return SendResult(success=True)
        if chat_id == HOME_CHAT and "job_id" not in metadata:
            # Hermes posts chat-app housekeeping (low-disk /autoprune prompts) to the home channel: not speech.
            log.info("home: post not spoken (%d chars)", len(content or ""))
            return SendResult(success=True)
        text = fit_say(speakable(content or ""))
        if not text:
            return SendResult(success=True)
        if not self.link.linked:
            log.info("send: dropped, not linked")
            return SendResult(success=False, error=NOT_LINKED, retryable=True)
        kind = "notify" if "job_id" in metadata else "say"
        frame_id = f"s{next(self._ids)}"
        written = await self.link.send({"t": kind, "id": frame_id, "text": text, "lang": language_of(text)})
        if not written:
            return SendResult(success=False, error=NOT_LINKED, retryable=True)
        return SendResult(success=True, message_id=frame_id)

    async def send_private_notice(self, chat_id: str, user_id: str | None, content: str, reply_to: str | None = None,
                                  metadata: dict | None = None) -> SendResult:
        """Hermes's operational notices (restarts, setup hints): written for chat apps, never spoken."""
        log.info("notice: not spoken (%d chars)", len(content or ""))
        return SendResult(success=True)

    async def edit_message(self, chat_id, message_id, content, *, finalize=False) -> SendResult:
        card_id = self.approvals.timed_out(str(message_id))
        if card_id is None:
            return SendResult(success=False, error="not_supported")
        log.info("approval: hermes timed out first, card %s dismissed", card_id)
        self.chats.retire(chat_id)
        await self.link.send({"t": "card.dismiss", "id": card_id})
        return SendResult(success=True, message_id=str(message_id))

    async def _send_exec_approval_prompt(self, prompt) -> SendResult:
        if not self.link.linked:
            return SendResult(success=False, error=NOT_LINKED)
        command, description = prompt.command or "", prompt.description or ""
        review = review_reason(command, description)
        req = ApprovalRequest(
            session_key=prompt.session_key, request_id=prompt.request_id, chat_id=prompt.chat_id,
            title=approval_title(command, description), can_approve="once" in prompt.choices and review is None,
            session_id=self._sessions.get(prompt.session_key), review=review)
        if not self._cards_available():
            # No phone to ask: deny at once rather than leave Hermes blocked for its whole approval timeout.
            log.info("approval: no phone for a card, denied")
            resolve_gateway_approval_card(req.session_key, "deny", req.request_id)
            self.chats.retire(req.chat_id)
            return SendResult(success=True)
        self.status.set("needs_you")
        card = self.approvals.show(req, can_open=self._opener is not None)
        if not await self.link.send(card):
            self.approvals.timed_out(card["id"])
            return SendResult(success=False, error=NOT_LINKED)
        log.info("approval: card %s shown, %d options", card["id"], len(card["options"]))
        return SendResult(success=True, message_id=self.approvals.message_id(card["id"]))

    async def get_chat_info(self, chat_id: str) -> dict:
        return {"name": chat_id, "type": "dm"}

    # ---- for tools and hooks (any thread)

    def post(self, frame: dict) -> None:
        self.link.post(frame)

    def note_session(self, session_key: str, session_id: str) -> None:
        if session_key and session_id:
            self._sessions[session_key] = session_id

    # ---- frames from the Mac app

    async def _on_frame(self, frame: dict) -> None:
        kind = frame["t"]
        if kind == "utterance":
            await self._utterance(frame)
        elif kind == "card.answer":
            await self._card_answer(frame)
        elif kind == "presence":
            self.last_presence = frame
        elif kind == "body":
            self._body = frame
        elif kind == "error":
            ref = str(frame.get("ref", ""))
            log.warning("mac app refused a frame: %s (%s)", frame.get("code"), ref[:8])
            refused = self.approvals.answer({"id": ref, "status": "withdrawn"})
            if refused is not None:  # a refused approval card never reaches the person: deny at once
                self._resolve(ref, refused.req, "deny")
        else:
            log.info("frame: %s", kind)

    def _cards_available(self) -> bool:
        body = self._body or self.link.welcome or {}
        return bool(body.get("phone")) and "cards" in (body.get("capabilities") or [])

    async def _on_lost(self) -> None:
        """The Mac app went away: the cards it showed can never be answered, so Hermes is told no at once."""
        self._body = None
        for card_id, req in self.approvals.withdraw_all():
            self._resolve(card_id, req, "deny")

    async def _utterance(self, frame: dict) -> None:
        text = frame.get("text")
        if not isinstance(text, str) or not text.strip():
            return
        chat_id = self.chats.for_utterance()
        message_id = str(frame.get("id") or f"u{next(self._ids)}")
        self.status.set("thinking")
        source = self.build_source(chat_id, chat_name="Otomime", chat_type="dm", user_id="owner",
                                   user_name="owner", message_id=message_id)
        await self.handle_message(MessageEvent(
            text=text, message_type=MessageType.TEXT, source=source, message_id=message_id,
            timestamp=datetime.now(timezone.utc),
            # Literal text: never a gateway command. Otherwise "always" or "/approve always" would grant Hermes
            # approvals beyond "once"; the card is the only way to answer an approval from the phone.
            allow_gateway_control=False))

    async def _card_answer(self, frame: dict) -> None:
        card_id = str(frame.get("id"))
        outcome = self.approvals.answer(frame)
        if outcome is None:
            return
        if outcome.kind == "open":
            await self._open_on_mac(card_id, outcome.req)
            return
        self._resolve(card_id, outcome.req, outcome.choice)

    async def _open_on_mac(self, card_id: str, req: ApprovalRequest) -> None:
        if self._opener is not None and req.session_id:
            await asyncio.to_thread(self._opener, req.session_id)
        remaining = self.approvals.remaining_ms(card_id)
        if remaining <= 0:
            self._resolve(card_id, req, "deny")
            return
        again = self.approvals.show(req, can_open=self._opener is not None, ttl_ms=remaining)
        if not await self.link.send(again):
            self.approvals.timed_out(again["id"])
            self._resolve(card_id, req, "deny")

    def _resolve(self, card_id: str, req: ApprovalRequest, choice: str) -> None:
        resolved = resolve_gateway_approval_card(req.session_key, choice, req.request_id)
        log.info("approval: card %s -> %s (resolved %s)", card_id, choice, resolved)
        if choice == "once":
            if self._results is not None:
                self._results.card_accepted(req.session_key, card_id)
        else:
            self.chats.retire(req.chat_id)
