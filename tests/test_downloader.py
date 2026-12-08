from pathlib import Path

import httpx
import pytest
from conftest import make_client

from nhaccuatui_downloader.downloader import Downloader, DownloadOptions
from nhaccuatui_downloader.models import PlaylistInfo, Song, SongRef, StreamOption
from nhaccuatui_downloader.urls import normalize_input

CONTENT = b"0123456789ABCDEF"


def media_handler_factory(seen_ranges: list[str] | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        range_header = request.headers.get("range", "")
        if seen_ranges is not None and "stream.nct.vn" in str(request.url):
            seen_ranges.append(range_header)
        if range_header.startswith("bytes="):
            start = int(range_header.removeprefix("bytes=").split("-", 1)[0])
            body = CONTENT[start:]
            return httpx.Response(206, content=body, headers={"Content-Length": str(len(body))})
        return httpx.Response(200, content=CONTENT, headers={"Content-Length": str(len(CONTENT))})

    return handler


def make_song(key: str = "FAKEKEY1234", title: str = "Bài Hát Mẫu") -> Song:
    return Song(
        key=key,
        title=title,
        artist="Nghệ Sĩ Mẫu",
        page_url=f"https://www.nhaccuatui.com/song/{key}",
        streams=[
            StreamOption("128", "https://stream.nct.vn/resa/fake/main.mp3?st=x"),
            StreamOption("320", "https://stream.nct.vn/resa/fake/main_hq.mp3?st=y&download=true"),
        ],
    )


class StubExtractor:
    def __init__(self, songs: dict[str, Song], playlist: PlaylistInfo | None = None) -> None:
        self._songs = songs
        self._playlist = playlist

    def get_song(self, normalized):  # noqa: ANN001, ANN201 - stub de teste
        return self._songs[normalized.key]

    def get_playlist(self, normalized):  # noqa: ANN001, ANN201
        assert self._playlist is not None
        return self._playlist


@pytest.fixture()
def downloader(tmp_path: Path):
    client = make_client(media_handler_factory())
    options = DownloadOptions(output_dir=tmp_path, retries=0)
    return Downloader(StubExtractor({"FAKEKEY1234": make_song()}), client, options), tmp_path


def test_download_writes_file_and_skips_existing(downloader):
    dl, tmp_path = downloader
    result = dl.download_url("https://www.nhaccuatui.com/song/FAKEKEY1234")
    assert result.status == "downloaded"
    assert result.path is not None and result.path.read_bytes() == CONTENT
    assert result.path.name == "Nghệ Sĩ Mẫu - Bài Hát Mẫu.mp3"

    again = dl.download_url("https://www.nhaccuatui.com/song/FAKEKEY1234")
    assert again.status == "skipped"
    assert again.path.read_bytes() == CONTENT  # type: ignore[union-attr]


def test_download_resumes_from_part(tmp_path: Path):
    seen: list[str] = []
    client = make_client(media_handler_factory(seen))
    dl = Downloader(
        StubExtractor({"FAKEKEY1234": make_song()}),
        client,
        DownloadOptions(output_dir=tmp_path, retries=0),
    )
    dest = tmp_path / "Nghệ Sĩ Mẫu - Bài Hát Mẫu.mp3"
    dest.with_suffix(".mp3.part").write_bytes(CONTENT[:8])

    result = dl.download_url("https://www.nhaccuatui.com/song/FAKEKEY1234")
    assert result.status == "downloaded"
    assert dest.read_bytes() == CONTENT
    assert seen == ["bytes=8-"]


def test_dry_run_does_not_write(tmp_path: Path):
    client = make_client(media_handler_factory())
    dl = Downloader(
        StubExtractor({"FAKEKEY1234": make_song()}),
        client,
        DownloadOptions(output_dir=tmp_path, retries=0, dry_run=True),
    )
    result = dl.download_url("https://www.nhaccuatui.com/song/FAKEKEY1234")
    assert result.status == "dry-run"
    assert not list(tmp_path.glob("*.mp3"))


def test_template_traversal_is_rejected(tmp_path: Path):
    client = make_client(media_handler_factory())
    dl = Downloader(
        StubExtractor({"FAKEKEY1234": make_song()}),
        client,
        DownloadOptions(output_dir=tmp_path, retries=0, output_template="../{title}"),
    )
    result = dl.download_url("https://www.nhaccuatui.com/song/FAKEKEY1234")
    assert result.status == "failed"
    assert ".." in (result.error or "")


def test_playlist_uses_index_prefix_and_subdir(tmp_path: Path):
    refs = [
        SongRef(key="KEYAAAA1111", url="https://www.nhaccuatui.com/song/KEYAAAA1111"),
        SongRef(key="KEYBBBB2222", url="https://www.nhaccuatui.com/song/KEYBBBB2222"),
    ]
    playlist = PlaylistInfo(key="PLAYKEY12345", title="Playlist Mẫu", url="x", songs=refs)
    songs = {
        "KEYAAAA1111": make_song("KEYAAAA1111", "Bài Một"),
        "KEYBBBB2222": make_song("KEYBBBB2222", "Bài Hai"),
    }
    client = make_client(media_handler_factory())
    dl = Downloader(
        StubExtractor(songs, playlist),
        client,
        DownloadOptions(output_dir=tmp_path, retries=0),
    )
    result = dl.download_url("https://www.nhaccuatui.com/playlist/playlist-mau-PLAYKEY12345.html")
    assert result.succeeded == 2
    names = sorted(p.name for p in tmp_path.rglob("*.mp3"))
    assert names == ["01 - Nghệ Sĩ Mẫu - Bài Một.mp3", "02 - Nghệ Sĩ Mẫu - Bài Hai.mp3"]
    assert all(p.parent.name == "Playlist Mẫu" for p in tmp_path.rglob("*.mp3"))


def test_normalize_input_integrates_with_downloader(downloader):
    _dl, _tmp = downloader
    normalized = normalize_input("https://www.nhaccuatui.com/song/FAKEKEY1234")
    assert normalized.kind == "song"


def _minimal_mp3() -> bytes:
    frame = b"\xff\xfb\x90\x00" + b"\x00" * 413
    return frame * 10


def test_download_embeds_all_metadata_by_default(tmp_path: Path):
    from mutagen.id3 import ID3

    mp3_bytes = _minimal_mp3()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host in {
            "api.deezer.com",
            "itunes.apple.com",
            "lrclib.net",
            "musicbrainz.org",
        }:
            return httpx.Response(404, json={})
        if "image-cdn.nct.vn" in str(request.url):
            return httpx.Response(200, content=b"\xff\xd8\xff\xe0fakejpeg")
        return httpx.Response(
            200, content=mp3_bytes, headers={"Content-Length": str(len(mp3_bytes))}
        )

    song = make_song()
    song.album = "Album Mẫu"
    song.genre = "Nhạc Trẻ"
    song.release_date = "2026-02-28"
    song.lyrics = "Lời bài hát mẫu"
    song.artists = ["Nghệ Sĩ Mẫu"]
    song.cover_url = "https://image-cdn.nct.vn/song/fake_1000.jpg"
    client = make_client(handler)
    dl = Downloader(
        StubExtractor({"FAKEKEY1234": song}),
        client,
        DownloadOptions(output_dir=tmp_path, retries=0),
    )
    result = dl.download_url("https://www.nhaccuatui.com/song/FAKEKEY1234")
    assert result.status == "downloaded"
    tags = ID3(str(result.path))
    assert str(tags["TIT2"].text[0]) == "Bài Hát Mẫu"
    assert str(tags["TALB"].text[0]) == "Album Mẫu"
    assert str(tags["TCON"].text[0]) == "Nhạc Trẻ"
    assert str(tags["TDRC"].text[0]) == "2026-02-28"
    assert any(k.startswith("APIC") for k in tags)
    assert any(k.startswith("USLT") for k in tags)


def test_html_response_is_not_saved_as_audio(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host in {
            "api.deezer.com",
            "itunes.apple.com",
            "lrclib.net",
            "musicbrainz.org",
        }:
            return httpx.Response(404, json={})
        return httpx.Response(
            200, text="<html>erro</html>", headers={"Content-Type": "text/html; charset=utf-8"}
        )

    client = make_client(handler)
    dl = Downloader(
        StubExtractor({"FAKEKEY1234": make_song()}),
        client,
        DownloadOptions(output_dir=tmp_path, retries=0, enrich=False),
    )
    result = dl.download_url("https://www.nhaccuatui.com/song/FAKEKEY1234")
    assert result.status == "failed"
    assert "HTML" in (result.error or "")
    assert not list(tmp_path.glob("*.mp3"))


def test_filename_with_dots_in_artist_is_not_truncated(tmp_path: Path):
    song = make_song()
    song.artist = "Trono Oficial, Sizy, Micha Star feat. Leila Africano, OG"
    song.title = "Poética Métrica"
    client = make_client(media_handler_factory())
    dl = Downloader(
        StubExtractor({"FAKEKEY1234": song}),
        client,
        DownloadOptions(output_dir=tmp_path, retries=0, enrich=False, embed_metadata=False),
    )
    result = dl.download_url("https://www.nhaccuatui.com/song/FAKEKEY1234")
    assert result.status == "downloaded"
    assert result.path is not None
    assert result.path.name == (
        "Trono Oficial, Sizy, Micha Star feat. Leila Africano, OG - Poética Métrica.mp3"
    )


def test_cover_fallback_to_thumbnail_when_hires_missing(tmp_path: Path):
    from mutagen.id3 import ID3

    def handler(request: httpx.Request) -> httpx.Response:
        if "_1000" in str(request.url):
            return httpx.Response(404, text="missing")
        if "image-cdn.nct.vn" in str(request.url):
            return httpx.Response(200, content=b"\xff\xd8\xff\xe0thumbjpeg")
        return httpx.Response(200, content=CONTENT, headers={"Content-Length": str(len(CONTENT))})

    # MP3 real mínimo para o embed ter onde gravar:
    frame = b"\xff\xfb\x90\x00" + b"\x00" * 413
    mp3 = frame * 5

    def mp3_handler(request: httpx.Request) -> httpx.Response:
        if "image-cdn.nct.vn" in str(request.url):
            return handler(request)
        if "_1000" in str(request.url):
            return httpx.Response(404)
        return httpx.Response(200, content=mp3, headers={"Content-Length": str(len(mp3))})

    song = make_song()
    song.cover_url = "https://image-cdn.nct.vn/song/fake_1000.jpg"
    client = make_client(mp3_handler)
    dl = Downloader(
        StubExtractor({"FAKEKEY1234": song}),
        client,
        DownloadOptions(output_dir=tmp_path, retries=0, enrich=False),
    )
    result = dl.download_url("https://www.nhaccuatui.com/song/FAKEKEY1234")
    assert result.status == "downloaded"
    tags = ID3(str(result.path))
    apic_key = next(k for k in tags if k.startswith("APIC"))
    assert tags[apic_key].data.startswith(b"\xff\xd8\xff\xe0thumbjpeg")


def test_playlist_album_hint_fills_talb(tmp_path: Path):
    from mutagen.id3 import ID3

    frame = b"\xff\xfb\x90\x00" + b"\x00" * 413
    mp3 = frame * 5

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=mp3, headers={"Content-Length": str(len(mp3))})

    refs = [SongRef(key="KEYAAAA1111", url="https://www.nhaccuatui.com/song/KEYAAAA1111")]
    playlist = PlaylistInfo(
        key="PLAYKEY12345", title="Museu", url="x", songs=refs, artist="Trono Oficial, Sizy"
    )
    song = make_song("KEYAAAA1111", "Poética Métrica")
    song.album = None
    client = make_client(handler)
    dl = Downloader(
        StubExtractor({"KEYAAAA1111": song}, playlist),
        client,
        DownloadOptions(output_dir=tmp_path, retries=0, enrich=False),
    )
    result = dl.download_url("https://www.nhaccuatui.com/album/museu-PLAYKEY12345.html")
    assert result.succeeded == 1
    tags = ID3(str(result.results[0].path))
    assert str(tags["TALB"].text[0]) == "Museu"
    assert str(tags["TRCK"].text[0]) == "1/1"
    assert "Trono Oficial" in str(tags["TPE2"].text[0])
    assert str(tags["TPOS"].text[0]) == "1/1"


def test_download_saves_lyrics_sidecar(tmp_path: Path):
    song = make_song()
    song.lyrics = "Lời bài hát mẫu"
    client = make_client(media_handler_factory())
    dl = Downloader(
        StubExtractor({"FAKEKEY1234": song}),
        client,
        DownloadOptions(output_dir=tmp_path, retries=0, download_lyrics=True),
    )
    result = dl.download_url("https://www.nhaccuatui.com/song/FAKEKEY1234")
    assert result.status == "downloaded"
    lyrics_path = tmp_path / "Nghệ Sĩ Mẫu - Bài Hát Mẫu.lyrics.txt"
    assert lyrics_path.read_text(encoding="utf-8") == "Lời bài hát mẫu"


def test_download_chart_uses_index_prefix_and_subdir(tmp_path: Path):
    from nhaccuatui_downloader.models import ChartInfo

    refs = [
        SongRef(key="KEYAAAA1111", url="https://www.nhaccuatui.com/song/KEYAAAA1111"),
        SongRef(key="KEYBBBB2222", url="https://www.nhaccuatui.com/song/KEYBBBB2222"),
    ]
    chart = ChartInfo(
        chart_id="1-5-d352-2025",
        title="Top 50 Teste",
        url="https://www.nhaccuatui.com/chart/1-5-d352-2025",
        songs=refs,
    )

    class ChartStub(StubExtractor):
        def get_chart(self, normalized):  # noqa: ANN001, ANN201
            return chart

    songs = {
        "KEYAAAA1111": make_song("KEYAAAA1111", "Bài Một"),
        "KEYBBBB2222": make_song("KEYBBBB2222", "Bài Hai"),
    }
    client = make_client(media_handler_factory())
    dl = Downloader(
        ChartStub(songs),
        client,
        DownloadOptions(output_dir=tmp_path, retries=0),
    )
    result = dl.download_url("https://www.nhaccuatui.com/chart/1-5-d352-2025")
    assert result.succeeded == 2
    names = sorted(p.name for p in tmp_path.rglob("*.mp3"))
    assert names == ["01 - Nghệ Sĩ Mẫu - Bài Một.mp3", "02 - Nghệ Sĩ Mẫu - Bài Hai.mp3"]
    assert all(p.parent.name == "Top 50 Teste" for p in tmp_path.rglob("*.mp3"))


def test_expired_link_is_refreshed_once(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        if "expired" in str(request.url):
            return httpx.Response(403, text="expired")
        return httpx.Response(200, content=CONTENT, headers={"Content-Length": str(len(CONTENT))})

    expired = make_song()
    expired.streams = [StreamOption("128", "https://stream.nct.vn/resa/fake/expired.mp3?st=old")]
    fresh = make_song()
    fresh.streams = [StreamOption("128", "https://stream.nct.vn/resa/fake/fresh.mp3?st=new")]

    class QueueExtractor:
        def __init__(self) -> None:
            self.calls = 0

        def get_song(self, normalized):  # noqa: ANN001, ANN201
            self.calls += 1
            return expired if self.calls == 1 else fresh

    extractor = QueueExtractor()
    client = make_client(handler)
    dl = Downloader(
        extractor,  # type: ignore[arg-type]
        client,
        DownloadOptions(output_dir=tmp_path, retries=0, quality="128"),
    )
    result = dl.download_url("https://www.nhaccuatui.com/song/FAKEKEY1234")
    assert result.status == "downloaded"
    assert result.path is not None and result.path.read_bytes() == CONTENT
    assert extractor.calls == 2
    assert result.stream is not None and "fresh.mp3" in result.stream.url


def test_playlist_delay_between_sequential_items(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    sleeps: list[float] = []
    monkeypatch.setattr("nhaccuatui_downloader.downloader.time.sleep", lambda s: sleeps.append(s))
    refs = [
        SongRef(key="KEYAAAA1111", url="https://www.nhaccuatui.com/song/KEYAAAA1111"),
        SongRef(key="KEYBBBB2222", url="https://www.nhaccuatui.com/song/KEYBBBB2222"),
        SongRef(key="KEYAAAA1111", url="https://www.nhaccuatui.com/song/KEYAAAA1111"),
    ]
    playlist = PlaylistInfo(key="PLAYKEY12345", title="P", url="x", songs=refs)
    songs = {
        "KEYAAAA1111": make_song("KEYAAAA1111", "Bài Một"),
        "KEYBBBB2222": make_song("KEYBBBB2222", "Bài Hai"),
    }
    client = make_client(media_handler_factory())
    dl = Downloader(
        StubExtractor(songs, playlist),
        client,
        DownloadOptions(output_dir=tmp_path, retries=0, delay_seconds=2.5),
    )
    dl.download_url("https://www.nhaccuatui.com/playlist/playlist-mau-PLAYKEY12345.html")
    # time.sleep é global: MB retries (se houver) também são registados;
    # o que interessa é o delay entre faixas (2.5s) ter acontecido 2 vezes.
    assert [s for s in sleeps if s == 2.5] == [2.5, 2.5]


def test_hls_without_ffmpeg_fails_clearly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("nhaccuatui_downloader.downloader.shutil.which", lambda name: None)
    song = make_song()
    song.streams = [StreamOption("128", "https://stream.nct.vn/resa/fake/live.m3u8?st=x")]
    client = make_client(media_handler_factory())
    dl = Downloader(
        StubExtractor({"FAKEKEY1234": song}),
        client,
        DownloadOptions(output_dir=tmp_path, retries=0),
    )
    result = dl.download_url("https://www.nhaccuatui.com/song/FAKEKEY1234")
    assert result.status == "failed"
    assert "ffmpeg" in (result.error or "")
