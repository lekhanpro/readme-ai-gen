"""Fake HTTP layer shared by the tests. No test talks to the network."""

from __future__ import annotations

import base64
from collections.abc import Callable
from functools import partial
from typing import Any
from unittest.mock import patch

import httpx

API = "https://api.github.com"


def fake_http(handler: Callable[[httpx.Request], httpx.Response]) -> Any:
    """Route every httpx.AsyncClient created inside the context to the handler."""
    return patch("httpx.AsyncClient", partial(httpx.AsyncClient, transport=httpx.MockTransport(handler)))


class FakeGitHub:
    """A small GitHub with one user and one repository. Records the requests it receives."""

    def __init__(self, *, files: dict[str, str] | None = None, private: bool = False, **metadata: Any):
        self.requests: list[httpx.Request] = []
        self.files = files or {}
        self.metadata = {"name": "tool", "default_branch": "main", "private": private, "language": "Python", **metadata}
        self.overrides: dict[str, httpx.Response] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path in self.overrides:
            return self.overrides[path]
        if request.url.host != "api.github.com":
            return httpx.Response(404)
        routes: dict[str, Any] = {
            "/users/octo": {"name": "Octo", "bio": None, "public_repos": 1, "followers": 2, "created_at": "2020-01-01T00:00:00Z"},
            "/users/octo/repos": [{"name": "tool", "stargazers_count": 3, "owner": {"login": "octo"}}],
            "/users/octo/orgs": [],
            "/repos/octo/tool": self.metadata,
            "/repos/octo/tool/commits": [{"commit": {"author": {"date": "2026-01-02T00:00:00Z"}}}],
            "/repos/octo/tool/languages": {"Python": 990, "CSS": 10, "Makefile": 1},
            "/repos/octo/tool/git/trees/HEAD": {"tree": [{"path": path, "type": "blob", "size": len(text)} for path, text in self.files.items()]},
        }
        if path in routes:
            return httpx.Response(200, json=routes[path])
        name = path.removeprefix("/repos/octo/tool/contents/")
        if name in self.files:
            return httpx.Response(200, json={"encoding": "base64", "content": base64.b64encode(self.files[name].encode()).decode()})
        return httpx.Response(404, json={"message": "Not Found"})
