import pytest

from otomime_plugin.protocol import FrameTooLong, decode, encode, fit_say, hello, language_of, speakable


def test_hello_is_protocol_one():
    assert hello("1.0.4") == {"t": "hello", "protocol": 1, "soul": "Hermes", "version": "1.0.4"}


def test_encode_is_one_compact_line():
    assert encode({"t": "status", "state": "working"}) == b'{"t":"status","state":"working"}\n'


def test_encode_refuses_a_line_over_the_limit():
    with pytest.raises(FrameTooLong):
        encode({"t": "say", "id": "s1", "text": "a" * 65536})


@pytest.mark.parametrize("line", [b"not json\n", b"[1]\n", b'{"x":1}\n', b'{"t":3}\n'])
def test_decode_rejects_what_is_not_a_frame(line):
    assert decode(line) is None


def test_decode_reads_a_frame():
    assert decode(b'{"t":"utterance","id":"u1","text":"hi"}\n') == {"t": "utterance", "id": "u1", "text": "hi"}


def test_speakable_replaces_urls():
    assert speakable("See https://example.com/a?b=1 now") == "See a link now"


def test_speakable_drops_markdown_and_code():
    text = "# Title\n**Done.** Use `x`.\n```\nprint(1)\n```\n- one\n[the doc](https://x.y/z)"
    assert speakable(text) == "Title\nDone. Use x.\none\nthe doc"


def test_language_of_mandarin_and_english():
    assert language_of("您好，样品已经寄出。") == "zh"
    assert language_of("The samples shipped on Monday.") == "en"
    assert language_of("Reply to 李伟 about the report") == "en"


def test_fit_say_keeps_short_text():
    assert fit_say("Done.") == "Done."


def test_fit_say_cuts_at_a_sentence_and_says_where_the_rest_is():
    text = ("One sentence here. " * 600).strip()
    out = fit_say(text)
    assert len(out) <= 8000
    assert out.endswith("here. The rest is in Hermes on your Mac.")


@pytest.mark.parametrize("text,spoken", [
    ("See <https://x.y/z> now.", "See a link now."),
    ("Go to example.com/path?q=1 today.", "Go to a link today."),
    ("Open file:///Users/me/secret.txt", "Open a link"),
    ("mailto:li@x.cn or ftp://h/x", "a link or a link"),
    ("| a | b |\n|---|---|\n| 1 | 2 |", "a, b\n1, 2"),
    ("Above\n---\n***\nBelow", "Above\nBelow"),
    ("![logo](https://x/y.png) done", "logo done"),
    ("~~old~~ new", "old new"),
    ("<b>bold</b> &amp; more", "bold & more"),
    ("[a](https://x.y/a_(b)) end", "a end"),
    ("Path is /Users/kobar/Code/x.py and ~/notes/today.md", "Path is a file and a file"),
    ("Open 24/7, and/or later.", "Open 24/7, and/or later."),
])
def test_speakable_never_passes_links_or_markup(text, spoken):
    assert speakable(text) == spoken
