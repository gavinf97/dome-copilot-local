"""Logging that cannot carry a key, a header, paper text or an answer.

Our own messages are fixed strings with counts and codes. The filter is a second guard for
messages from libraries: it drops tracebacks and arguments of libraries that print data.
"""

import logging
import re
import sys

# These libraries log URLs, headers or body bytes at debug or info level.
QUIET = ("httpx", "httpcore", "python_multipart", "multipart", "asyncio", "anyio", "h11")
_KEY_LIKE = re.compile(r"\b(?:sk|key|AIza)[-_A-Za-z0-9]{12,}|Bearer\s+\S+", re.IGNORECASE)
_MAX = 300


class SafeFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        fault = record.exc_info[0] if record.exc_info else None
        record.exc_info = None
        record.exc_text = None
        record.stack_info = None
        if fault is not None or not record.name.startswith(("dome_copilot", "uvicorn")):
            # A library message may quote the data it failed on. Keep where it came from only.
            kind = fault.__name__ if fault else "message"
            record.msg = f"{record.name}: {kind} at {record.module}:{record.lineno}"
            record.args = None
            return True
        try:
            text = record.getMessage()
        except Exception:
            text = "unprintable message"
        record.msg = _KEY_LIKE.sub("[removed]", text)[:_MAX].replace("\n", " ")
        record.args = None
        return True


def configure() -> None:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    handler.addFilter(SafeFilter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True
    logging.getLogger("uvicorn.access").disabled = True
    for name in QUIET:
        logging.getLogger(name).setLevel(logging.WARNING)
