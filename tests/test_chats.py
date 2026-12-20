from otomime_plugin.chats import IDLE_ROTATE_S, Chats


class Clock:
    def __init__(self):
        self.now = 1_798_000_000.0

    def __call__(self):
        return self.now


def test_chat_ids_name_the_time():
    assert Chats(Clock()).current() == "oto-20261223-042640"


def test_same_chat_within_half_an_hour():
    clock = Clock()
    chats = Chats(clock)
    first = chats.for_utterance()
    clock.now += IDLE_ROTATE_S
    assert chats.for_utterance() == first == chats.current()


def test_new_chat_after_half_an_hour():
    clock = Clock()
    chats = Chats(clock)
    first = chats.for_utterance()
    clock.now += IDLE_ROTATE_S + 1
    second = chats.for_utterance()
    assert second != first
    assert chats.current() == second


def test_retired_chat_is_replaced():
    chats = Chats(Clock())
    first = chats.for_utterance()
    chats.retire(first)
    assert chats.for_utterance() != first


def test_retiring_an_old_chat_keeps_the_current():
    chats = Chats(Clock())
    first = chats.current()
    chats.retire(first)
    second = chats.current()
    chats.retire(first)
    assert chats.current() == second
