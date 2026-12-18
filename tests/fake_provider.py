"""A local stand-in for a model provider. It records requests and answers from a script.

It answers in the OpenAI, Anthropic and native Ollama shapes, and lists models the way OpenAI-style
services (GET /models) and Ollama (GET /api/tags, POST /api/show) do.
"""

import hashlib
import json
import re
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from dome_copilot.core.details import schema as details_schema
from dome_copilot.core.fields import NULL_TEXT, SECTIONS

GATE = {"isMachineLearning": True, "reason": "It trains a random forest."}
DIMENSIONS = 64
# A reply made with this count of prompt tokens gets a count from the size of the request in its
# place, at least 3000, as a real service reads the whole prompt. Give a number to set it.
AS_SENT = -1


def vector(text: str) -> list[float]:
    """A bag of words hashed into a few numbers, so that texts with the same words are close."""
    out = [0.0] * DIMENSIONS
    for word in re.findall(r"\w+", text.lower()):
        out[int(hashlib.sha256(word.encode()).hexdigest()[:8], 16) % DIMENSIONS] += 1.0
    return out


def embeddings_reply(texts: list[str]) -> bytes:
    """The shape of an OpenAI /embeddings answer."""
    rows = [
        {"object": "embedding", "index": i, "embedding": vector(t)} for i, t in enumerate(texts)
    ]
    # In reverse, because a provider may return them in any order with their index.
    usage = {"prompt_tokens": 10 * len(texts), "total_tokens": 10 * len(texts)}
    return json.dumps({"object": "list", "data": rows[::-1], "usage": usage}).encode()


def section_of(task: str) -> str | None:
    return next((s for s in SECTIONS if f'### Field "{s}/' in task or f'* "{s}/' in task), None)


def item(value: Any, quote: str = "", page: int = 0) -> dict[str, Any]:
    return {"value": value, "quote": quote, "page": page, "document": 0}


def good_details(section: str) -> dict[str, Any]:
    """Some details the paper bears out, and some that it does not."""
    out: dict[str, Any] = {}
    for d in details_schema().section(section):
        empty: Any = [] if d.type.endswith("_list") else ""
        out[d.name] = item("not_reported" if d.type == "yes_no" else empty)
    good = {
        "dataset/splits/trainTestPoints": item(
            "training 3000, test 1321", "into 3000 training and 1321 test marbles", 1
        ),
        "dataset/splits/validationPoints": item("77", "into 3000 training and 1321 test", 2),
        "dataset/splits/validationUsed": item("No", "We used five-fold cross-validation on the", 2),
        "dataset/availability/links": item(
            ["https://data.example.org/set-7", "https://invented.example.org/x"],
            "Data are at data.example.org/set-7",
            2,
        ),
        "dataset/availability/licences": item(["CC-BY-4.0"], "Data are at data.example.org", 2),
        "optimization/parameters/count": item("1250", "The model has 1,250 parameters", 1),
        "optimization/features/count": item("12", "the twelve features that were invented", 1),
        "model/availability/sourceReleased": item("yes", "The code is at https://code.example", 2),
        "model/availability/links": item(
            ["https://code.example.org/marbles/sorter"], "The code is at https://code.example", 2
        ),
        "model/availability/licences": item(["MIT"], "sorter under the MIT licence", 2),
        "model/availability/role": item("admin"),
    }
    out |= {k: v for k, v in good.items() if k.startswith(f"{section}/")}
    return {"details": out}


def good_answers(section: str) -> dict[str, Any]:
    answers = {
        f"{section}/{f}": {"value": NULL_TEXT, "quote": "", "page": 0, "document": 0}
        for f in SECTIONS[section]
    }
    if section == "dataset":
        answers["dataset/splits"] = {
            "value": "Split Counts: Train: 3000, Test: 1321",
            "quote": "into 3000 training and 1321 test marbles, with no marble shared between",
            "page": 1,
            "document": 0,
        }
        answers["dataset/provenance"] = {
            "value": "Total Data Points: N=9999",
            "quote": "The data set held 9999 marbles in all.",
            "page": 1,
            "document": 0,
        }
        answers["dataset/extra"] = {"value": "not a path", "quote": "", "page": 0, "document": 0}
    return {"answers": answers}


def openai_reply(text: str, finish: str = "stop", prompt: int = AS_SENT, cached: int = 0) -> bytes:
    return json.dumps(
        {
            "choices": [
                {"message": {"role": "assistant", "content": text}, "finish_reason": finish}
            ],
            "usage": {
                "prompt_tokens": prompt,
                "completion_tokens": 200,
                "prompt_cache_hit_tokens": cached,
            },
        }
    ).encode()


def anthropic_reply(text: str, stop: str = "end_turn", written: int = AS_SENT) -> bytes:
    return json.dumps(
        {
            "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": text}],
            "stop_reason": stop,
            "usage": {
                "input_tokens": 100,
                "cache_creation_input_tokens": written,
                "cache_read_input_tokens": 0,
                "output_tokens": 200,
            },
        }
    ).encode()


def ollama_reply(
    text: str, done_reason: str = "stop", prompt: int = AS_SENT, cached: int = 0
) -> bytes:
    """The shape of a non-streamed /api/chat answer, from https://docs.ollama.com/api/chat."""
    return json.dumps(
        {
            "model": "m-1",
            "created_at": "2026-12-02T10:00:00Z",
            "message": {"role": "assistant", "content": text},
            "done": True,
            "done_reason": done_reason,
            "prompt_eval_count": prompt,
            "prompt_eval_cached_count": cached,
            "eval_count": 200,
        }
    ).encode()


def ollama_show(context_length: int | None = 131072, arch: str = "gemma4") -> bytes:
    """The part of a POST /api/show answer that holds the context length."""
    info: dict[str, Any] = {"general.architecture": arch, f"{arch}.block_count": 42}
    if context_length is not None:
        info[f"{arch}.context_length"] = context_length
    return json.dumps({"parameters": "num_ctx 2048", "model_info": info}).encode()


Reply = tuple[int, dict[str, str], bytes]


def as_sent(entry: dict[str, Any], reply: Reply) -> Reply:
    """The reply with each AS_SENT count of prompt tokens filled from the size of the request."""
    status, headers, data = reply
    try:
        found = json.loads(data)
    except ValueError:
        return reply
    if not isinstance(found, dict):
        return reply
    read = max(3000, len(json.dumps(entry["body"]).encode()) // 4)
    usage = found.get("usage") if isinstance(found.get("usage"), dict) else {}
    filled = False
    for holder, name, value in (
        (usage, "prompt_tokens", read),
        (usage, "cache_creation_input_tokens", read - 100),
        (found, "prompt_eval_count", read),
    ):
        if holder.get(name) == AS_SENT:
            holder[name] = value
            filled = True
    return (status, headers, json.dumps(found).encode()) if filled else reply


class FakeProvider:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.script: Callable[[dict[str, Any], int], Reply | None] | None = None
        self.delay = 0.0
        self.disconnects = 0
        # GET requests are kept apart, so counts of model calls stay as they were.
        self.gets: list[dict[str, Any]] = []
        self.get_script: Callable[[dict[str, Any]], Reply | None] | None = None
        self.models: list[dict[str, Any]] = [{"id": "m-1", "object": "model"}]
        self.ollama_models: list[str] = ["m-1"]
        self.context_length: int | None = 131072
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_: Any) -> None:
                pass

            def _send(self, reply: Reply) -> None:
                status, headers, data = reply
                try:
                    self.send_response(status)
                    for key, value in headers.items():
                        self.send_header(key, value)
                    self.send_header("content-length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    fake.disconnects += 1

            def do_GET(self) -> None:
                entry = {"path": self.path, "headers": dict(self.headers)}
                fake.gets.append(entry)
                reply = fake.get_script(entry) if fake.get_script else None
                self._send(reply or fake.listing(entry))

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                entry = {"path": self.path, "headers": dict(self.headers), "body": body}
                fake.requests.append(entry)
                number = len(fake.requests)
                time.sleep(fake.delay)
                reply = fake.script(entry, number) if fake.script else None
                self._send(as_sent(entry, reply or fake.default(entry)))

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    @staticmethod
    def task(entry: dict[str, Any]) -> str:
        content = entry["body"]["messages"][-1]["content"]
        return content if isinstance(content, str) else "".join(c["text"] for c in content)

    def text_for(self, entry: dict[str, Any]) -> str:
        task = self.task(entry)
        if '{"decisions"' in task:
            return json.dumps({"decisions": []})
        section = section_of(task)
        make = good_details if '"details"' in task else good_answers
        return json.dumps(make(section) if section else GATE)

    def default(self, entry: dict[str, Any]) -> Reply:
        json_type = {"content-type": "application/json"}
        if entry["path"].endswith("/embeddings"):
            return 200, json_type, embeddings_reply(entry["body"]["input"])
        if entry["path"] == "/api/show":
            if entry["body"].get("model") not in self.ollama_models:
                return 404, json_type, b'{"error": "model \'x\' not found"}'
            return 200, json_type, ollama_show(self.context_length)
        if entry["path"] == "/api/chat":
            return 200, json_type, ollama_reply(self.text_for(entry))
        make = anthropic_reply if entry["path"].endswith("/messages") else openai_reply
        return 200, json_type, make(self.text_for(entry))

    def listing(self, entry: dict[str, Any]) -> Reply:
        json_type = {"content-type": "application/json"}
        path = entry["path"].split("?", 1)[0]
        if path == "/api/tags":
            models = [{"name": n, "model": n, "size": 1} for n in self.ollama_models]
            return 200, json_type, json.dumps({"models": models}).encode()
        if path.endswith("/models"):
            return 200, json_type, json.dumps({"object": "list", "data": self.models}).encode()
        return 404, json_type, b'{"error": "not found"}'

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
