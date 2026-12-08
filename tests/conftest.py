"""Helpers compartilhados: fixtures HTML e cliente com MockTransport."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from nhaccuatui_downloader.client import NctClient
from nhaccuatui_downloader.config import Settings

FIXTURES = Path(__file__).parent / "fixtures"
Handler = Callable[[httpx.Request], httpx.Response]


def fixture_html(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def make_client(handler: Handler, **overrides: object) -> NctClient:
    values: dict[str, object] = {"retries": 0, "retry_backoff": 0.0}
    values.update(overrides)
    settings = Settings(**values)  # type: ignore[arg-type]
    return NctClient(settings, transport=httpx.MockTransport(handler))


def fixture_router(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if "/chart/" in path:
        return httpx.Response(200, text=fixture_html("chart.html"))
    if "KEYAAAA1111" in path or "KEYBBBB2222" in path:
        return httpx.Response(200, text=fixture_html("playlist.html"))
    if "PLAYKEY12345" in path:
        return httpx.Response(200, text=fixture_html("playlist.html"))
    if "LEGACYKEY1" in path:
        return httpx.Response(200, text=fixture_html("legacy.html"))
    if "FAKEKEY1234" in path or path.startswith("/tim-kiem") or path.startswith("/search"):
        return httpx.Response(200, text=fixture_html("song.html"))
    return httpx.Response(404, text="not found")


@pytest.fixture()
def router_client() -> NctClient:
    return make_client(fixture_router)
