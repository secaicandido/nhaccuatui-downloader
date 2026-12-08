import pytest

from nhaccuatui_downloader.exceptions import (
    ContentNotFoundError,
    ContentUnavailableError,
    ExtractionError,
    NhacCuaTuiError,
)
from nhaccuatui_downloader.extractor import NctExtractor, select_stream
from nhaccuatui_downloader.models import StreamOption
from nhaccuatui_downloader.urls import normalize_input

SONG_URL = "https://www.nhaccuatui.com/bai-hat/bai-hat-mau-FAKEKEY1234.html"


def test_get_song_selects_main_song_not_related(router_client):
    song = NctExtractor(router_client).get_song(normalize_input(SONG_URL))
    assert song.key == "FAKEKEY1234"
    assert song.title == "Bài Hát Mẫu"
    assert song.artist == "Nghệ Sĩ Mẫu"
    assert song.album == "Album Mẫu"
    assert song.artists == ["Nghệ Sĩ Mẫu", "Nghệ Sĩ Hai"]
    # Sem artista-declarado no álbum, album_artist fica vazio (nunca o 1º artista)
    assert song.album_artist == ""
    assert song.publisher == "BELIEVE MUSIC"
    assert song.release_date == "2026-02-28"
    assert song.cover_url == "https://image-cdn.nct.vn/song/fake_1000.jpg"
    assert song.duration_seconds == 200
    assert song.lyrics and song.lyrics.startswith("Lời bài hát mẫu")
    assert song.extraction_source == "nuxt-payload"
    urls = [s.url for s in song.streams]
    assert any("main.mp3" in u for u in urls)
    assert not any("related" in u for u in urls)


def test_get_song_quality_selection(router_client):
    song = NctExtractor(router_client).get_song(normalize_input(SONG_URL))
    by_label = {s.quality: s for s in song.streams}
    assert select_stream(song.streams, "best").quality == "320"
    assert "download=true" in select_stream(song.streams, "320").url
    assert select_stream(song.streams, "128").file_size == 4800512
    assert by_label["320"].file_size == 12001280
    with pytest.raises(ExtractionError):
        select_stream(song.streams, "lossless")


def test_select_stream_best_ignores_vip():
    streams = [
        StreamOption("128", "https://stream.nct.vn/a.mp3", only_vip=False),
        StreamOption("320", "https://stream.nct.vn/b.mp3", only_vip=True),
    ]
    assert select_stream(streams, "best").quality == "128"
    with pytest.raises(ContentUnavailableError):
        select_stream([streams[1]], "best")


def test_get_chart_items_payload_excludes_meta_dict():
    import httpx
    from conftest import fixture_html, make_client

    client = make_client(lambda request: httpx.Response(200, text=fixture_html("chart_items.html")))
    chart = NctExtractor(client).get_chart(
        normalize_input("https://www.nhaccuatui.com/chart/1-5-d352-2025")
    )
    assert chart.title == "Top Chart Mẫu"
    assert [s.key for s in chart.songs] == ["KEYAAAA1111", "KEYBBBB2222"]


def test_get_chart_resolves_refs_and_title(router_client):
    chart = NctExtractor(router_client).get_chart(
        normalize_input("https://www.nhaccuatui.com/chart/1-5-d352-2025")
    )
    assert chart.chart_id == "1-5-d352-2025"
    assert chart.title == "Top 50 Bài Hát Thịnh Hành"
    assert [s.key for s in chart.songs] == ["KEYAAAA1111", "KEYBBBB2222"]


def test_get_playlist_dedupes_and_preserves_order(router_client):
    playlist = NctExtractor(router_client).get_playlist(
        normalize_input("https://www.nhaccuatui.com/playlist/playlist-mau-PLAYKEY12345.html")
    )
    assert playlist.title == "Playlist Mẫu"
    assert [s.key for s in playlist.songs] == ["KEYAAAA1111", "KEYBBBB2222"]
    assert playlist.songs[0].artist == "Nghệ Sĩ A"


def test_get_song_jsonld_fallback(router_client):
    song = NctExtractor(router_client).get_song(
        normalize_input("https://www.nhaccuatui.com/bai-hat/musica-legada-LEGACYKEY1.html")
    )
    assert song.title == "Música Legada"
    assert song.streams and "legacy.mp3" in song.streams[0].url


class _GraphStubClient:
    """Detalhe SSR truncado; Graph API devolve album/musica completos."""

    def __init__(self) -> None:
        self.graph_calls: list[str] = []

    def get_text(self, url: str) -> str:
        return (
            "<html><head><title>Museu -  - mp3 download | lyric - NhacCuaTui</title></head>"
            "<body>Unavailable content</body></html>"
        )

    def get_graph_json(self, path: str, params=None):
        self.graph_calls.append(path)
        song = {
            "key": "C9YjlVHUdJcE",
            "name": "Poética Métrica",
            "artistName": "Trono Oficial",
            "duration": 180,
            "streamURL": [
                {
                    "stream": "https://stream.nct.vn/fake/a.mp3?st=1",
                    "download": "https://stream.nct.vn/fake/a.mp3?st=1&download=true",
                    "type": "128",
                    "status": 1,
                    "onlyVIP": False,
                },
                {
                    "stream": "https://stream.nct.vn/fake/a_hq.mp3?st=1",
                    "type": "320",
                    "status": 1,
                    "onlyVIP": False,
                },
                {
                    "stream": "https://stream.nct.vn/fake/a.flac?st=1",
                    "type": "lossless",
                    "status": 0,
                    "onlyVIP": True,
                },
            ],
            "qualityDownload": [
                {"key": "128", "value": 128, "fileSize": 2949120},
                {"key": "lossless", "value": 512, "fileSize": 29030400},
            ],
        }
        if path.startswith("/api/v1/song/lyric/detail"):
            return {"content": "Lời graph\nDòng hai"}
        if path.startswith("/api/v1/playlist/detail/"):
            second = {**song, "key": "SECONDKEY123", "name": "Cashmere"}
            return {"key": "7JTFGEzVIAVH", "name": "Museu", "listSong": [song, second]}
        if path.startswith("/api/v1/song/detail/"):
            return song
        raise AssertionError(f"path inesperado: {path}")


def test_get_playlist_graph_fallback_album_museu():
    client = _GraphStubClient()
    playlist = NctExtractor(client).get_playlist(  # type: ignore[arg-type]
        normalize_input("https://www.nhaccuatui.com/album/7JTFGEzVIAVH")
    )
    assert playlist.title == "Museu"
    assert [s.key for s in playlist.songs] == ["C9YjlVHUdJcE", "SECONDKEY123"]
    assert client.graph_calls == ["/api/v1/playlist/detail/7JTFGEzVIAVH"]


def test_get_song_graph_fallback_includes_status1_streams():
    client = _GraphStubClient()
    song = NctExtractor(client).get_song(  # type: ignore[arg-type]
        normalize_input("https://www.nhaccuatui.com/song/C9YjlVHUdJcE")
    )
    assert song.extraction_source == "graph-api"
    assert song.lyrics == "Lời graph\nDòng hai"
    assert [s.quality for s in song.streams] == ["128", "320", "lossless"]
    by_quality = {s.quality: s for s in song.streams}
    assert by_quality["128"].file_size == 2949120
    assert by_quality["lossless"].only_vip is True


class _SearchGraphClient:
    def get_graph_json_post(self, path, params=None, body=None):  # pragma: no cover
        raise AssertionError("nome do metodo errado")

    def post_graph_json(self, path, params=None, body=None):
        assert path == "/api/v3/search/all"
        assert (body or {}).get("keyword") == "Museu"
        return {
            "songs": [
                {
                    "key": "SONGKEY0001",
                    "name": "Faixa Um",
                    "artistName": "Artista Um",
                    "duration": 200,
                    "image": "https://image-cdn.nct.vn/song/um_300.jpg",
                }
            ],
            "artists": [
                {
                    "key": "2408090",
                    "name": "Museu de Ciències",
                    "image": "https://image-cdn.nct.vn/singer/museu_300.jpg",
                    "totalSong": 42,
                }
            ],
            "albums": [
                {
                    "key": "ALBUMKEY777",
                    "name": "Museu",
                    "artistName": "",
                    "listArtist": [],
                    "description": "Artist: Trono Oficial, Sizy<br>bio",
                    "totalSongs": 10,
                    "image": "https://image-cdn.nct.vn/album/x_300.jpg",
                    "isAlbum": True,
                }
            ],
            "playlists": [
                {
                    "key": "PLAYKEY9999",
                    "name": "Mix Manhã",
                    "listArtist": [{"name": "DJ Teste"}],
                    "totalSongs": 12,
                },
                {
                    "key": "ALBUMEMPLAY1",
                    "name": "Disco Disfarçado",
                    "isAlbum": True,
                    "totalSongs": 8,
                },
            ],
        }


def test_search_all_typed_results():
    outcome = NctExtractor(_SearchGraphClient()).search_all("Museu", limit=10)  # type: ignore[arg-type]
    assert [s.key for s in outcome.songs] == ["SONGKEY0001"]
    assert outcome.songs[0].image_url == "https://image-cdn.nct.vn/song/um_300.jpg"
    assert outcome.artists[0].name == "Museu de Ciències"
    assert outcome.artists[0].total_songs == 42
    assert outcome.artists[0].image_url == "https://image-cdn.nct.vn/singer/museu_300.jpg"
    assert [a.key for a in outcome.albums] == ["ALBUMKEY777", "ALBUMEMPLAY1"]
    album = outcome.albums[0]
    assert album.kind == "album"
    assert album.url == "https://www.nhaccuatui.com/album/ALBUMKEY777"
    assert album.artist == "Trono Oficial, Sizy"
    assert album.total_songs == 10
    assert [p.key for p in outcome.playlists] == ["PLAYKEY9999"]
    assert outcome.playlists[0].artist == "DJ Teste"


def test_search_all_falls_back_to_ssr_songs():
    from conftest import fixture_html

    class FallbackClient:
        def get_text(self, url: str) -> str:
            return fixture_html("song.html")

        def post_graph_json(self, path, params=None, body=None):
            raise NhacCuaTuiError("graph down")

    outcome = NctExtractor(FallbackClient()).search_all("bài mẫu", limit=10)  # type: ignore[arg-type]
    assert {s.key for s in outcome.songs} == {"FAKEKEY1234", "RELKEY00001"}
    assert outcome.albums == [] and outcome.playlists == []


def test_search_returns_songs(router_client):
    results = NctExtractor(router_client).search("bài mẫu", limit=10)
    assert {r.key for r in results} == {"FAKEKEY1234", "RELKEY00001"}
    assert all(r.url.startswith("https://www.nhaccuatui.com/song/") for r in results)


def _client_returning(html: str):
    import httpx
    from conftest import make_client

    return make_client(lambda request: httpx.Response(200, text=html))


def test_get_song_og_audio_fallback():
    html = (
        "<html><head><title>Faixa OG - Cantor OG - mp3 download | lyric - NhacCuaTui</title>"
        '<meta property="og:audio" content="https://stream.nct.vn/resa/fake/og.mp3?st=fake">'
        "</head><body></body></html>"
    )
    song = NctExtractor(_client_returning(html)).get_song(
        normalize_input("https://www.nhaccuatui.com/song/faixa-og-OGKEY12345")
    )
    assert song.title == "Faixa OG"
    assert song.extraction_source == "meta:og:audio"
    assert "og.mp3" in song.streams[0].url


def test_get_song_regex_fallback():
    html = (
        "<html><head><title>Faixa Regex - Cantor R - mp3 download</title></head><body>"
        "<script>var u='https://stream.nct.vn/resa/fake/regex.mp3?st=fake&download=true';</script>"
        "</body></html>"
    )
    song = NctExtractor(_client_returning(html)).get_song(
        normalize_input("https://www.nhaccuatui.com/song/faixa-regex-REGEXKEY123")
    )
    assert song.extraction_source == "regex-fallback"
    assert "regex.mp3" in song.streams[0].url


def test_jsonld_page_url_is_not_treated_as_stream():
    # O campo "url" do JSON-LD é a página — nunca pode virar stream de áudio.
    html = (
        "<html><head><title>Sem Stream - Cantor S - mp3 download</title>"
        '<script type="application/ld+json">'
        '{"@type": "MusicRecording", "name": "Sem Stream",'
        ' "url": "https://www.nhaccuatui.com/song/sem-stream-NOSTREAM1"}'
        "</script></head><body></body></html>"
    )
    with pytest.raises(ExtractionError):
        NctExtractor(_client_returning(html)).get_song(
            normalize_input("https://www.nhaccuatui.com/song/sem-stream-NOSTREAM1")
        )


def test_get_song_homepage_fallback_when_detail_truncated():
    import httpx
    from conftest import fixture_html, make_client

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/":
            return httpx.Response(200, text=fixture_html("song.html"))
        return httpx.Response(
            200,
            text=(
                "<html><head><title>Bài Hát Mẫu - Nghệ Sĩ Mẫu - mp3 download</title></head>"
                "<body>Unavailable content</body></html>"
            ),
        )

    song = NctExtractor(make_client(handler)).get_song(
        normalize_input("https://www.nhaccuatui.com/song/FAKEKEY1234")
    )
    assert song.extraction_source == "homepage-payload"
    assert any("main.mp3" in s.url for s in song.streams)


def test_get_song_unavailable_page():
    html = "<html><head><title></title></head><body>Unavailable content</body></html>"
    with pytest.raises(ContentNotFoundError):
        NctExtractor(_client_returning(html)).get_song(
            normalize_input("https://www.nhaccuatui.com/song/qualquer-GONEKEY123")
        )
