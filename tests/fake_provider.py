"""A local stand-in for a model provider. It records requests and answers from a script."""

import json
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from dome_copilot.core.details import schema as details_schema
from dome_copilot.core.fields import NULL_TEXT, SECTIONS

GATE = {"isMachineLearning": True, "reason": "It trains a random forest."}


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


def openai_reply(text: str, finish: str = "stop", prompt: int = 3000, cached: int = 0) -> bytes:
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


def anthropic_reply(text: str, stop: str = "end_turn") -> bytes:
    return json.dumps(
        {
            "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": text}],
            "stop_reason": stop,
            "usage": {
                "input_tokens": 100,
                "cache_creation_input_tokens": 2900,
                "cache_read_input_tokens": 0,
                "output_tokens": 200,
            },
        }
    ).encode()


Reply = tuple[int, dict[str, str], bytes]


class FakeProvider:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.script: Callable[[dict[str, Any], int], Reply | None] | None = None
        self.delay = 0.0
        self.disconnects = 0
        # The answer to GET .../models, as an OpenAI-compatible provider lists its models.
        self.listing: Reply = (
            200,
            {"content-type": "application/json"},
            json.dumps({"object": "list", "data": [{"id": "m-2"}, {"id": "m-1"}]}).encode(),
        )
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_: Any) -> None:
                pass

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                entry = {"path": self.path, "headers": dict(self.headers), "body": body}
                fake.requests.append(entry)
                number = len(fake.requests)
                time.sleep(fake.delay)
                reply = fake.script(entry, number) if fake.script else None
                self.answer(*(reply or fake.default(entry)))

            def do_GET(self) -> None:
                fake.requests.append({"path": self.path, "headers": dict(self.headers)})
                self.answer(*fake.listing)

            def answer(self, status: int, headers: dict[str, str], data: bytes) -> None:
                try:
                    self.send_response(status)
                    for key, value in headers.items():
                        self.send_header(key, value)
                    self.send_header("content-length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    fake.disconnects += 1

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
        section = section_of(task)
        make = good_details if '"details"' in task else good_answers
        return json.dumps(make(section) if section else GATE)

    def default(self, entry: dict[str, Any]) -> Reply:
        make = anthropic_reply if entry["path"].endswith("/messages") else openai_reply
        return 200, {"content-type": "application/json"}, make(self.text_for(entry))

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
