from typing import Any

import httpx
import pytest
from conftest import make_client

from nhaccuatui_downloader.exceptions import (
    ContentNotFoundError,
    ContentUnavailableError,
    InvalidURLError,
    NhacCuaTuiError,
)

PAGE_URL = "https://www.nhaccuatui.com/song/FAKEKEY1234"


def test_get_text_404_and_403_are_translated():
    not_found = make_client(lambda req: httpx.Response(404, text="no"))
    with pytest.raises(ContentNotFoundError):
        not_found.get_text(PAGE_URL)

    forbidden = make_client(lambda req: httpx.Response(403, text="no"))
    with pytest.raises(ContentUnavailableError):
        forbidden.get_text(PAGE_URL)


def test_get_text_retries_then_succeeds():
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(500, text="boom")
        return httpx.Response(200, text="<html>ok</html>")

    client = make_client(handler, retries=1)
    assert client.get_text(PAGE_URL) == "<html>ok</html>"
    assert calls["count"] == 2


def test_page_and_media_host_allowlist():
    client = make_client(lambda req: httpx.Response(200, text="x"))
    with pytest.raises(InvalidURLError):
        client.get_text("https://example.com/song/FAKEKEY1234")
    with pytest.raises(InvalidURLError), client.stream("https://example.com/fake.mp3"):
        pass
    with pytest.raises(InvalidURLError):
        client.get_bytes("https://example.com/cover.jpg")


def test_get_bytes_returns_content():
    client = make_client(lambda req: httpx.Response(200, content=b"fake-jpeg"))
    assert client.get_bytes("https://image-cdn.nct.vn/song/fake.jpg") == b"fake-jpeg"


def test_get_json_external_allowlist_and_no_cookie_leak():
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update({k.lower(): v for k, v in request.headers.items()})
        return httpx.Response(200, json={"ok": True})

    client = make_client(handler, cookie="sessao-secreta-nct")
    with pytest.raises(InvalidURLError):
        client.get_json_external("https://example.com/api?x=1")
    data = client.get_json_external("https://api.deezer.com/search?q=test")
    assert data == {"ok": True}
    assert "cookie" not in seen


def test_get_graph_json_envelope_and_headers():
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["headers"] = {k.lower(): v for k, v in request.headers.items()}
        seen["query"] = dict(request.url.params)
        seen["path"] = request.url.path
        return httpx.Response(200, json={"code": 0, "data": {"ok": True}})

    client = make_client(handler)
    data = client.get_graph_json(
        "/api/v1/playlist/detail/7JTFGEzVIAVH", {"key": "7JTFGEzVIAVH", "pageindex": 1}
    )
    assert data == {"ok": True}
    assert seen["path"] == "/api/v1/playlist/detail/7JTFGEzVIAVH"
    assert seen["headers"]["x-nct-os"] == "web"
    assert seen["headers"]["x-nct-language"] == "vi"
    assert "timestamp" in seen["query"]


def test_post_graph_json_sends_body_and_returns_data():
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["body"] = request.content.decode()
        seen["has_timestamp"] = "timestamp" in request.url.params
        return httpx.Response(200, json={"code": 0, "data": {"songs": []}})

    client = make_client(handler)
    data = client.post_graph_json(
        "/api/v3/search/all", {"keyword": "Museu", "correct": "true"}, {"keyword": "Museu"}
    )
    assert data == {"songs": []}
    assert seen["method"] == "POST"
    assert '"Museu"' in seen["body"]
    assert seen["has_timestamp"] is True


def test_get_graph_json_error_envelope_and_bad_path():
    client = make_client(lambda req: httpx.Response(200, json={"code": -1121, "msg": "bad params"}))
    with pytest.raises(InvalidURLError):
        client.get_graph_json("https://evil.example/api/v1/x")
    with pytest.raises(NhacCuaTuiError):
        client.get_graph_json("/api/v1/playlist/detail/X", {"key": "X"})


def test_get_bytes_cover_cdn_hosts():
    client = make_client(lambda req: httpx.Response(200, content=b"cover-bytes"))
    assert client.get_bytes("https://e-cdns-images.dzcdn.net/c.jpg") == b"cover-bytes"
    assert client.get_bytes("https://is1-ssl.mzstatic.com/c.jpg") == b"cover-bytes"
