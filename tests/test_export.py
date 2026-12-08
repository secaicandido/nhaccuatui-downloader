from datetime import datetime

from nhaccuatui_downloader.exceptions import ContentNotFoundError
from nhaccuatui_downloader.export import (
    format_copy_text,
    format_idm_text,
    idm_filename,
    resolve_listing,
)
from nhaccuatui_downloader.models import PlaylistInfo, Song, SongRef, StreamOption
from nhaccuatui_downloader.urls import normalize_input


def _song(key: str, title: str, streams: list[StreamOption]) -> Song:
    return Song(
        key=key,
        title=title,
        artist="Artista Um",
        duration_seconds=180,
        cover_url="https://image-cdn.nct.vn/song/um_1000.jpg",
        page_url=f"https://www.nhaccuatui.com/song/{key}",
        streams=streams,
    )


class StubExtractor:
    def __init__(self) -> None:
        self.songs = {
            "KEYUM000001": _song(
                "KEYUM000001",
                "Faixa Um",
                [
                    StreamOption("128", "https://stream.nct.vn/fake/um.mp3?st=1"),
                    StreamOption("320", "https://stream.nct.vn/fake/um_hq.mp3?st=1"),
                    StreamOption("lossless", "https://stream.nct.vn/fake/um.flac?st=1"),
                ],
            ),
            "KEYDOIS0002": _song(
                "KEYDOIS0002",
                "Faixa Dois",
                [StreamOption("128", "https://stream.nct.vn/fake/dois.mp3?st=1")],
            ),
        }
        self.playlist = PlaylistInfo(
            key="PLAYLIST0001",
            title="Playlist Export",
            url="https://www.nhaccuatui.com/playlist/playlist-export-PLAYLIST0001",
            songs=[
                SongRef("KEYUM000001", "https://www.nhaccuatui.com/song/KEYUM000001"),
                SongRef("KEYDOIS0002", "https://www.nhaccuatui.com/song/KEYDOIS0002"),
                SongRef("KEYSUMIU003", "https://www.nhaccuatui.com/song/KEYSUMIU003"),
            ],
        )

    def get_song(self, normalized):
        if normalized.key not in self.songs:
            raise ContentNotFoundError("sumiu")
        return self.songs[normalized.key]

    def get_playlist(self, normalized):
        return self.playlist

    def get_chart(self, normalized):  # pragma: no cover - cobre via playlist aqui
        return self.playlist


def test_resolve_listing_falls_back_quality_and_records_failures():
    listing = resolve_listing(
        StubExtractor(),
        normalize_input("https://www.nhaccuatui.com/playlist/x-PLAYLIST0001"),
        "lossless",
    )
    assert listing.title == "Playlist Export"
    assert listing.total == 3
    assert listing.available_count == 2
    # primeira: lossless exato; segunda: sem lossless -> melhor não-VIP (128)
    assert listing.entries[0].image_url == "https://image-cdn.nct.vn/song/um_300.jpg"
    assert listing.entries[0].quality == "lossless"
    assert listing.entries[0].url is not None and listing.entries[0].url.endswith(".flac?st=1")
    assert listing.entries[1].quality == "128"
    # terceira: erro registrado, sem URL
    assert listing.entries[2].url is None
    assert "sumiu" in (listing.entries[2].error or "")


def test_resolve_listing_single_song():
    listing = resolve_listing(
        StubExtractor(),
        normalize_input("https://www.nhaccuatui.com/song/KEYUM000001"),
        "320",
    )
    assert listing.total == 1
    assert listing.entries[0].quality == "320"
    assert listing.entries[0].title == "Faixa Um"


def test_format_copy_text():
    listing = resolve_listing(
        StubExtractor(),
        normalize_input("https://www.nhaccuatui.com/playlist/x-PLAYLIST0001"),
        "best",
    )
    text = format_copy_text(listing)
    # "best" inclui lossless quando disponível (como no seletor da referência)
    assert "1. Faixa Um - Artista Um\nhttps://stream.nct.vn/fake/um.flac?st=1" in text
    assert "(sem link para esta qualidade)" in text


def test_format_idm_text_and_filename():
    listing = resolve_listing(
        StubExtractor(),
        normalize_input("https://www.nhaccuatui.com/playlist/x-PLAYLIST0001"),
        "lossless",
    )
    listing.title = "Nhạc Trẻ: Top 50!"
    text = format_idm_text(listing, generated_at=datetime(2026, 12, 8, 10, 30))
    assert "Álbum: Nhạc Trẻ: Top 50!" in text
    assert "Qualidade: Lossless (FLAC)" in text
    assert "Total: 2/3 músicas" in text
    assert "Data: 08/12/2026 10:30" in text
    assert "Tasks → Import → From Text File" in text
    assert idm_filename(listing, timestamp=123) == "nct-nhac-tre-top-50-lossless-123.txt"
