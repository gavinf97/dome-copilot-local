import io
import logging
import sys

from dome_copilot.core.logs import SafeFilter


def capture(name: str, emit) -> str:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.addFilter(SafeFilter())
    logger = logging.getLogger(name)
    logger.addHandler(handler)
    logger.propagate = False
    try:
        emit(logger)
    finally:
        logger.removeHandler(handler)
    return stream.getvalue()


def test_tracebacks_lose_their_text():
    def emit(logger):
        try:
            raise ValueError("CANARY paper sentence")
        except ValueError:
            logger.exception("failed %s", "CANARY argument", stack_info=True)

    out = capture("dome_copilot.x", emit)
    assert "CANARY" not in out
    assert "ValueError" in out


def test_library_messages_lose_their_text():
    out = capture("somelib", lambda log: log.warning("got %s", "CANARY"))
    assert "CANARY" not in out


def test_keys_are_removed_from_our_own_messages():
    out = capture("dome_copilot.y", lambda log: log.warning("x sk-abcdefghijklmnop Bearer abc.def"))
    assert "abcdef" not in out
    assert "abc.def" not in out


def test_a_message_that_cannot_be_printed_is_safe():
    class Bad:
        def __str__(self):
            raise ValueError("CANARY")

    out = capture("dome_copilot.z", lambda log: log.warning("%s", Bad()))
    assert "CANARY" not in out
    assert sys.exc_info() == (None, None, None)
