import pytest

from nhaccuatui_downloader.exceptions import InvalidURLError, UnsupportedURLError
from nhaccuatui_downloader.urls import canonical_song_url, normalize_input


@pytest.mark.parametrize(
    "raw, kind, key",
    [
        (
            "https://www.nhaccuatui.com/bai-hat/anh-oi-o-lai-son-tung-mtp-idb7iH9.html",
            "song",
            "idb7iH9",
        ),
        ("https://www.nhaccuatui.com/song/kw18GUIa7Mxb", "song", "kw18GUIa7Mxb"),
        (
            "https://www.nhaccuatui.com/song/de-danh-cho-em-kw18GUIa7Mxb?source=app",
            "song",
            "kw18GUIa7Mxb",
        ),
        ("nhaccuatui.com/video/abc-VIDEOKEY99", "video", "VIDEOKEY99"),
        (
            "https://www.nhaccuatui.com/playlist/nhac-moi-PLAYKEY12345.html",
            "playlist",
            "PLAYKEY12345",
        ),
        ("https://www.nhaccuatui.com/album/album-x-ALBUMKEY123", "playlist", "ALBUMKEY123"),
        ("kw18GUIa7Mxb", "song", "kw18GUIa7Mxb"),
    ],
)
def test_normalize_accepts_known_formats(raw, kind, key):
    normalized = normalize_input(raw)
    assert normalized.kind == kind
    assert normalized.key == key
    assert normalized.url.startswith("https://www.nhaccuatui.com/")


def test_canonical_song_url():
    assert canonical_song_url("ABC1234567") == "https://www.nhaccuatui.com/song/ABC1234567"


@pytest.mark.parametrize(
    "raw",
    [
        "https://example.com/song/kw18GUIa7Mxb",
        "https://nhaccuatui.com.evil.com/song/kw18GUIa7Mxb",
        "ftp://www.nhaccuatui.com/song/kw18GUIa7Mxb",
        "https://user:pass@www.nhaccuatui.com/song/kw18GUIa7Mxb",
        "",
        "   ",
    ],
)
def test_normalize_rejects_unsafe_or_foreign_urls(raw):
    with pytest.raises(InvalidURLError):
        normalize_input(raw)


def test_normalize_rejects_unsupported_page_type():
    with pytest.raises(UnsupportedURLError):
        normalize_input("https://www.nhaccuatui.com/artist/son-tung-mtp-123456")


def test_normalize_chart_keeps_full_slug_as_key():
    normalized = normalize_input("https://www.nhaccuatui.com/chart/1-5-d352-2025")
    assert normalized.kind == "chart"
    assert normalized.key == "1-5-d352-2025"
    assert normalized.url == "https://www.nhaccuatui.com/chart/1-5-d352-2025"


def test_normalize_legacy_me_create_playlist():
    normalized = normalize_input("https://www.nhaccuatui.com/me/create/minha-playlist-CREATEKEY1")
    assert normalized.kind == "playlist"
    assert normalized.key == "CREATEKEY1"
    assert normalized.url.startswith("https://www.nhaccuatui.com/me/create/")
