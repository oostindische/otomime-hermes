"""The soul socket's frames (otomime-contracts/docs/SOUL-SOCKET.md, protocol 1) and the text rules for speech.

Pure: no Hermes imports, so it is testable under any Python 3.11+."""
from __future__ import annotations

import html
import json
import re

PROTOCOL = 1
MAX_LINE_BYTES = 65536
SAY_MAX_CHARS = 8000

REST_ON_MAC = " The rest is in Hermes on your Mac."
A_LINK = "a link"

A_FILE = "a file"

_SENTENCE_ENDS = ".!?。！？"
_FENCE = re.compile(r"```.*?(?:```|\Z)", re.DOTALL)
_TARGET = r"\((?:[^()\s]|\([^()]*\))*\)"  # a link target, allowing one level of balanced parentheses
_IMAGE = re.compile(r"!\[([^\]]*)\]" + _TARGET)
_LINK = re.compile(r"\[([^\]]*)\]" + _TARGET)
_SCHEME = r"(?:[a-z][a-z0-9+.-]*://|mailto:|www\.)"
_AUTOLINK = re.compile(r"<" + _SCHEME + r"[^>\s]*>", re.IGNORECASE)
_URL = re.compile(_SCHEME + r"\S+", re.IGNORECASE)
BARE_URL = re.compile(r"(?<![\w@/.])[\w-]+(?:\.[\w-]+)+/\S*")  # example.com/path
_PATH = re.compile(r"(?<![\w/~])~?/(?:[\w.-]+/)+[\w.-]*")  # /Users/me/x.py, ~/notes/today.md
_HTML_TAG = re.compile(r"</?[a-z][^>]*>", re.IGNORECASE)
_INLINE_CODE = re.compile(r"`([^`]*)`")
_RULE = re.compile(r"^\s*([-*_])(?:\s*\1){2,}\s*$")
_TABLE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*$")
_LINE_MARKER = re.compile(r"^\s*(?:#{1,6}\s+|>\s*|[-*+]\s+|\d+[.)]\s+)")
_STRIKE = re.compile(r"~~(.+?)~~")
_STRONG = re.compile(r"(\*\*|__)(.+?)\1")
_EMPHASIS = re.compile(r"(?<![\w*])[*_](?![\s*_])([^*_]+?)(?<!\s)[*_](?![\w*])")


def utf16_len(text: str) -> int:
    """Length as the Mac app (Kotlin) counts it: UTF-16 units, so an emoji is two."""
    return len(text.encode("utf-16-le")) // 2


class FrameTooLong(ValueError):
    """A frame whose line would exceed MAX_LINE_BYTES; the Mac app would close the connection for it."""


def encode(frame: dict) -> bytes:
    line = json.dumps(frame, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
    if len(line) > MAX_LINE_BYTES:
        raise FrameTooLong(f"{len(line)} bytes")
    return line


def decode(line: bytes) -> dict | None:
    try:
        frame = json.loads(line)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(frame, dict) or not isinstance(frame.get("t"), str):
        return None
    return frame


def hello(version: str) -> dict:
    return {"t": "hello", "protocol": PROTOCOL, "soul": "Hermes", "version": version}


def _url_to_words(match: re.Match) -> str:
    url = match.group(0)
    trailing = len(url) - len(url.rstrip(".,;:!?)\"'"))
    return A_LINK + (url[len(url) - trailing:] if trailing else "")


def speakable(text: str) -> str:
    """What may be spoken: no code blocks, no Markdown or HTML, and no URLs or file paths (spec §8: URLs never reach
    the phone)."""
    text = _FENCE.sub("", text)
    text = _IMAGE.sub(lambda m: m.group(1), text)
    text = _LINK.sub(lambda m: m.group(1), text)
    text = _AUTOLINK.sub(A_LINK, text)
    text = _URL.sub(_url_to_words, text)
    text = BARE_URL.sub(_url_to_words, text)
    text = _PATH.sub(A_FILE, text)
    text = _HTML_TAG.sub("", text)
    text = _INLINE_CODE.sub(lambda m: m.group(1), text)
    lines = []
    for line in text.splitlines():
        if _RULE.match(line) or _TABLE_SEPARATOR.match(line):
            continue
        if line.strip().startswith("|"):
            line = ", ".join(cell.strip() for cell in line.strip().strip("|").split("|"))
        line = _LINE_MARKER.sub("", line)
        line = _STRIKE.sub(lambda m: m.group(1), line)
        line = _STRONG.sub(lambda m: m.group(2), line)
        line = _EMPHASIS.sub(lambda m: m.group(1), line)
        line = html.unescape(line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def language_of(text: str) -> str:
    """"zh" when CJK ideographs are at least 30 % of the letters, else "en"."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return "en"
    cjk = sum(1 for c in letters if "一" <= c <= "鿿" or "㐀" <= c <= "䶿")
    return "zh" if cjk / len(letters) >= 0.3 else "en"


def fit_say(text: str) -> str:
    """At most SAY_MAX_CHARS: a longer text is cut at its last sentence end that leaves room to say where the rest is."""
    if len(text) <= SAY_MAX_CHARS:
        return text
    budget = SAY_MAX_CHARS - len(REST_ON_MAC)
    head = text[:budget]
    cut = max(head.rfind(c) for c in _SENTENCE_ENDS)
    if cut < 0:
        cut = head.rfind(" ") - 1
    head = head[: cut + 1] if cut >= 0 else head
    return head.rstrip() + REST_ON_MAC
