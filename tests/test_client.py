import httpx
import pytest
from conftest import make_client

from nhaccuatui_downloader.exceptions import (
    ContentNotFoundError,
    ContentUnavailableError,
    InvalidURLError,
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
