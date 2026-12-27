"""Runs OrinWon's server inside a browser tab: no threads, no network, and one request at a time."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import anyio.to_thread
from fastapi import FastAPI


async def _run_here(work: Callable, *values: Any, **_: Any) -> Any:
    return work(*values)


# FastAPI runs ordinary functions in threads, which a browser tab doesn't have.
anyio.to_thread.run_sync = _run_here


@dataclass
class Answer:
    status: int
    headers: list[tuple[str, str]]
    body: bytes

    def json(self) -> Any:
        return json.loads(self.body)


async def ask(app: FastAPI, method: str, url: str, headers: dict[str, str], body: bytes = b"") -> Answer:
    """Give the app one request, the way a web server would."""
    path, _, query = url.partition("?")
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
        "path": path, "raw_path": path.encode(), "query_string": query.encode(), "root_path": "",
        "headers": [(name.lower().encode(), value.encode()) for name, value in headers.items()],
        "client": ("browser", 0), "server": ("browser", 80),
    }  # fmt: skip
    answer = Answer(500, [], b"")
    parts: list[bytes] = []
    given = False

    async def receive() -> dict:
        nonlocal given
        if given:
            return {"type": "http.disconnect"}
        given = True
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message: dict) -> None:
        if message["type"] == "http.response.start":
            answer.status = message["status"]
            answer.headers = [(name.decode("latin-1"), value.decode("latin-1")) for name, value in message["headers"]]
        elif message["type"] == "http.response.body":
            parts.append(message.get("body", b""))

    await app(scope, receive, send)
    answer.body = b"".join(parts)
    return answer
