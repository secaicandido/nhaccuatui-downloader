"""Enriquecimento fill-only-missing com fetch_json fake (sem rede)."""

from nhaccuatui_downloader.enrich import ENRICH_USER_AGENT, EnrichmentService
from nhaccuatui_downloader.models import Song


def base_song(**overrides) -> Song:
    values = dict(
        key="KEY1234567",
        title="Bài Hát Mẫu",
        artist="Nghệ Sĩ Mẫu",
        artists=["Nghệ Sĩ Mẫu"],
        album="Album Mẫu",
        album_artist="Nghệ Sĩ Mẫu",
        duration_seconds=200,
        page_url="https://www.nhaccuatui.com/song/KEY1234567",
        genre="Nhạc Trẻ",
        cover_url="https://image-cdn.nct.vn/song/fake_1000.jpg",
    )
    values.update(overrides)
    return Song(**values)


def deezer_fetch(calls: list[str]):
    def fetch(url: str, headers=None):
        calls.append(url)
        if "api.deezer.com/search" in url:
            return {
                "data": [
                    {
                        "id": 111,
                        "title": "Bài Hát Mẫu",
                        "duration": 201,
                        "artist": {"name": "Nghệ Sĩ Mẫu"},
                        "album": {"id": 222, "title": "Album Mẫu"},
                    },
                    {
                        "id": 999,
                        "title": "Outra Coisa",
                        "duration": 180,
                        "artist": {"name": "Outro"},
                        "album": {"id": 333, "title": "Outro Álbum"},
                    },
                ]
            }
        if "api.deezer.com/track/111" in url:
            return {
                "id": 111,
                "title": "Bài Hát Mẫu",
                "duration": 201,
                "isrc": "VNDEEZER12345",
                "bpm": 118,
                "explicit_lyrics": True,
                "track_position": 4,
                "disk_number": 1,
                "release_date": "2026-02-28",
                "contributors": [
                    {"name": "Nghệ Sĩ Mẫu", "role": "Main"},
                    {"name": "Compositor DZ", "role": "Composer"},
                ],
                "album": {"id": 222, "title": "Album Mẫu"},
            }
        if "api.deezer.com/album/222" in url:
            return {
                "id": 222,
                "title": "Album Mẫu",
                "label": "DZ Label",
                "cover_xl": "https://e-cdns-images.dzcdn.net/cover/1000.jpg",
                "nb_tracks": 9,
                "genres": {"data": [{"name": "Pop"}]},
                "contributors": [{"name": "Nghệ Sĩ Mẫu", "role": "Main"}],
            }
        return {}

    return fetch


def test_enrich_fills_missing_from_deezer_without_overwriting():
    calls: list[str] = []
    service = EnrichmentService(deezer_fetch(calls))
    enriched = service.enrich(base_song(album=None, genre=None, cover_url=None))
    # campos do NCT preservados...
    assert enriched.title == "Bài Hát Mẫu"
    assert enriched.artist == "Nghệ Sĩ Mẫu"
    # Campos da faixa (seguros por match estrito) preenchem...
    assert enriched.genre == "Pop"
    assert enriched.composer == "Compositor DZ"
    assert enriched.isrc == "VNDEEZER12345"
    assert enriched.bpm == 118
    assert enriched.explicit is True
    assert enriched.release_date == "2026-02-28"
    # ...mas álbum/posição/label/capa de um lançamento NÃO confirmado pelo
    # NCT ficam ausentes (nunca de uma compilação à escolha da fonte).
    # O disco entra (dado da faixa no match estrito, não do álbum).
    assert enriched.album is None
    assert enriched.track_number is None
    assert enriched.total_tracks is None
    assert enriched.disc_number == 1
    assert enriched.total_discs == 1
    assert enriched.publisher == ""
    assert enriched.label == ""
    assert enriched.cover_url is None


def test_enrich_guard_rejects_wrong_match():
    def fetch(url: str, headers=None):
        if "api.deezer.com/search" in url:
            return {
                "data": [
                    {
                        "id": 1,
                        "title": "Totalmente Outra",
                        "duration": 200,
                        "artist": {"name": "Alguém"},
                        "album": {"id": 2, "title": "X"},
                    }
                ]
            }
        if "lrclib" in url:
            return {}
        return {}

    enriched = EnrichmentService(fetch).enrich(base_song(album=None, genre=None))
    assert enriched.album is None
    assert enriched.isrc is None
    assert enriched.composer == ""


def test_enrich_musicbrainz_composer_and_lrclib_lyrics():
    calls: list[tuple[str, dict | None]] = []

    def fetch(url: str, headers=None):
        calls.append((url, headers))
        if "api.deezer.com" in url:
            return {"data": []} if "search" in url else {}
        if "itunes.apple.com" in url:
            return {"results": []}
        if "musicbrainz.org/ws/2/recording/?" in url:
            return {"recordings": [{"id": "mb1", "title": "Bài Hát Mẫu", "length": 200000}]}
        if "musicbrainz.org/ws/2/recording/mb1" in url:
            return {"relations": [{"work": {"id": "w1"}}]}
        if "musicbrainz.org/ws/2/work/w1" in url:
            return {
                "relations": [
                    {"type": "composer", "artist": {"name": "Compositor MB"}},
                    {"type": "performer", "artist": {"name": "Não entra"}},
                ]
            }
        if "lrclib.net/api/get" in url:
            return {"plainLyrics": "Letra via LRCLIB\nsegunda linha"}
        return {}

    service = EnrichmentService(fetch)
    song = base_song(genre="Nhạc Trẻ", cover_url="https://image-cdn.nct.vn/x.jpg", track_number=1)
    enriched = service.enrich(song)
    assert enriched.composer == "Compositor MB"
    assert enriched.lyrics == "Letra via LRCLIB\nsegunda linha"
    mb_calls = [h for u, h in calls if "musicbrainz.org" in u]
    assert mb_calls and all(h and h.get("User-Agent") == ENRICH_USER_AGENT for h in mb_calls)

    # cache: segunda chamada com a mesma música não refaz MusicBrainz
    before = len(calls)
    service.enrich(song)
    assert all("musicbrainz" not in u for u, _ in calls[before:])


def test_enrich_rejects_duration_mismatch():
    def fetch(url: str, headers=None):
        if "api.deezer.com/search" in url:
            return {
                "data": [
                    {
                        "id": 555,
                        "title": "Bài Hát Mẫu",
                        "duration": 999,
                        "artist": {"name": "Nghệ Sĩ Mẫu"},
                        "album": {"id": 666, "title": "Album Errado"},
                    }
                ]
            }
        if "api.deezer.com/track/555" in url:
            return {"id": 555, "isrc": "ERRADO", "bpm": 60}
        if "lrclib" in url or "musicbrainz" in url or "itunes" in url:
            return {} if "search" in url else {"results": []}
        return {}

    enriched = EnrichmentService(fetch).enrich(base_song(album=None))
    assert enriched.isrc is None
    assert enriched.bpm is None
    assert enriched.album is None  # nada da fonte errada foi aceite


def test_enrich_lrclib_language_maps_to_id3_code():
    def fetch(url: str, headers=None):
        if "api.deezer.com" in url:
            return {"data": []}
        if "itunes.apple.com" in url:
            return {"results": []}
        if "musicbrainz.org" in url:
            return {"recordings": []}
        if "lrclib.net/api/get" in url:
            return {"plainLyrics": "Letra em português", "language": "pt"}
        return {}

    enriched = EnrichmentService(fetch).enrich(base_song(lyrics=None))
    assert enriched.lyrics == "Letra em português"
    assert enriched.language == "por"


def test_enrich_official_date_wins_and_nct_date_becomes_original():
    def fetch(url: str, headers=None):
        if "api.deezer.com/search" in url:
            return {"data": []}
        if "itunes.apple.com/search" in url:
            return {
                "results": [
                    {
                        "trackName": "Bài Hát Mẫu",
                        "artistName": "Nghệ Sĩ Mẫu",
                        "collectionName": "Album Mẫu",
                        "collectionId": 4242,
                        "releaseDate": "2026-02-26T12:00:00Z",
                        "trackTimeMillis": 200000,
                        "trackNumber": 1,
                    }
                ]
            }
        if "itunes.apple.com/lookup" in url:
            return {
                "results": [
                    {
                        "wrapperType": "collection",
                        "collectionCopyright": "℗ 2026 Label Oficial",
                    }
                ]
            }
        if "lrclib" in url or "musicbrainz" in url:
            return {}
        return {}

    enriched = EnrichmentService(fetch).enrich(
        base_song(release_date="2026-02-28", album_artist="")
    )
    assert enriched.release_date == "2026-02-26"  # iTunes (oficial) manda
    assert enriched.original_date == "2026-02-28"  # data NCT preservada como original
    assert enriched.copyright == "℗ 2026 Label Oficial"


def test_enrich_album_artist_not_derived_from_participants():
    def fetch(url: str, headers=None):
        if "api.deezer.com/search" in url:
            return {
                "data": [
                    {
                        "id": 777,
                        "title": "Bài Hát Mẫu",
                        "duration": 200,
                        "artist": {"name": "Nghệ Sĩ Mẫu"},
                        "album": {"id": 888, "title": "Coletânea de Verão"},
                    }
                ]
            }
        if "api.deezer.com/track/777" in url:
            return {
                "id": 777,
                "track_position": 9,
                "disk_number": 2,
                "album": {"id": 888, "title": "Coletânea de Verão"},
                "contributors": [{"name": "Nghệ Sĩ Mẫu", "role": "Main"}],
            }
        if "api.deezer.com/album/888" in url:
            return {
                "id": 888,
                "title": "Coletânea de Verão",
                "nb_tracks": 20,
                "contributors": [{"name": "Vários Artistas", "role": "Main"}],
            }
        if "lrclib" in url or "musicbrainz" in url or "itunes" in url:
            return {"results": []} if "itunes" in url else {}
        return {}

    enriched = EnrichmentService(fetch).enrich(base_song(album_artist=""))
    # Álbum da fonte != álbum conhecido ("Album Mẫu"): nem artista-do-álbum
    # nem posição na faixa são importados de um lançamento diferente.
    # (O disco da faixa no match estrito pode entrar — aqui vale 2.)
    assert enriched.album_artist == ""
    assert enriched.track_number is None
    assert enriched.disc_number == 2


def test_enrich_lrclib_get_404_falls_back_to_search():
    def fetch(url: str, headers=None):
        if "lrclib.net/api/get" in url:
            raise RuntimeError("404")
        if "lrclib.net/api/search" in url:
            return [
                {
                    "trackName": "Bài Hát Mẫu",
                    "artistName": "Nghệ Sĩ Mẫu",
                    "albumName": "Album Mẫu",
                    "duration": 200,
                    "language": "vi",
                    "plainLyrics": "Letra via search",
                }
            ]
        if "api.deezer.com" in url:
            return {"data": []}
        if "itunes.apple.com" in url:
            return {"results": []}
        return {}

    enriched = EnrichmentService(fetch).enrich(base_song(lyrics=None))
    assert enriched.lyrics == "Letra via search"
    assert enriched.language == "vie"


def test_enrich_musicbrainz_retries_on_transient_503(monkeypatch):
    monkeypatch.setattr("nhaccuatui_downloader.enrich.time.sleep", lambda s: None)
    attempts = {"search": 0}

    def fetch(url: str, headers=None):
        if "api.deezer.com" in url:
            return {"data": []}
        if "itunes.apple.com" in url:
            return {"results": []}
        if "musicbrainz.org/ws/2/recording/?" in url:
            attempts["search"] += 1
            if attempts["search"] < 3:
                raise RuntimeError("503")
            return {"recordings": [{"id": "mb1", "title": "Bài Hát Mẫu", "length": 200000}]}
        if "musicbrainz.org/ws/2/recording/mb1" in url:
            return {"relations": [{"work": {"id": "w1"}}]}
        if "musicbrainz.org/ws/2/work/w1" in url:
            return {"relations": [{"type": "composer", "artist": {"name": "Compositor MB"}}]}
        return {}

    enriched = EnrichmentService(fetch).enrich(base_song(composer=""))
    assert enriched.composer == "Compositor MB"
    assert attempts["search"] == 3


def test_enrich_single_release_fills_album_artist_and_disc():
    # Faixa sem álbum no NCT (ex.: single avulso): o match estrito do iTunes
    # ao lançamento identifica artista-do-álbum e disco, sem preencher
    # album/faixa (que seriam do lançamento...)
    def fetch(url: str, headers=None):
        if "api.deezer.com" in url:
            return {"data": []}
        if "itunes.apple.com/search" in url and "entity=album" not in url:
            return {
                "results": [
                    {
                        "trackName": "See You Again (feat. Charlie Puth)",
                        "artistName": "Wiz Khalifa",
                        "collectionName": "Furious 7 (Original Motion Picture Soundtrack)",
                        "collectionId": 966411595,
                        "trackTimeMillis": 229526,
                        "discNumber": 1,
                        "discCount": 1,
                        "trackNumber": 7,
                        "trackCount": 16,
                        "releaseDate": "2015-01-26T12:00:00Z",
                        "trackExplicitness": "explicit",
                    }
                ]
            }
        if "itunes.apple.com/lookup" in url:
            return {
                "results": [
                    {
                        "wrapperType": "collection",
                        "collectionCopyright": "℗ 2015 Atlantic Recording Corporation",
                    }
                ]
            }
        if "itunes.apple.com/search" in url:  # entity=album (copyright)
            return {
                "results": [
                    {
                        "collectionName": "Furious 7 (Original Motion Picture Soundtrack)",
                        "artistName": "Various Artists",
                        "copyright": "℗ 2015 Atlantic Recording Corporation for the United States",
                    }
                ]
            }
        return {}

    song = Song(
        key="AZKEY123456",
        title="See You Again",
        artist="Wiz Khalifa, Charlie Puth",
        artists=["Wiz Khalifa", "Charlie Puth"],
        duration_seconds=230,
        release_date="2016-01-28",
    )
    enriched = EnrichmentService(fetch).enrich(song)
    assert enriched.album_artist == "Wiz Khalifa"
    assert enriched.disc_number == 1
    assert enriched.total_discs == 1
    assert enriched.copyright.startswith("℗ 2015 Atlantic")
    assert enriched.release_date == "2015-01-26"  # iTunes manda
    assert enriched.original_date == "2016-01-28"  # data NCT preservada
    assert enriched.album is None  # lançamento não confirmado: não importa
    assert enriched.track_number is None
    assert enriched.explicit is True


def test_enrich_copyright_synthesized_from_confirmed_label():
    def fetch(url: str, headers=None):
        if "api.deezer.com/search" in url:
            return {
                "data": [
                    {
                        "id": 111,
                        "title": "Bài Hát Mẫu",
                        "duration": 200,
                        "artist": {"name": "Nghệ Sĩ Mẫu"},
                        "album": {"id": 222, "title": "Album Mẫu"},
                    }
                ]
            }
        if "api.deezer.com/track/111" in url:
            return {
                "id": 111,
                "release_date": "2026-02-28",
                "album": {"id": 222, "title": "Album Mẫu"},
            }
        if "api.deezer.com/album/222" in url:
            return {"id": 222, "title": "Album Mẫu", "label": "DZ Label", "nb_tracks": 9}
        if "itunes.apple.com" in url:
            return {"results": []}
        return {}

    enriched = EnrichmentService(fetch).enrich(base_song())  # álbum NCT casa c/ Deezer
    assert enriched.label == "DZ Label"
    assert enriched.copyright == "℗ 2026 DZ Label"


def test_enrich_itunes_fallback_artwork_upgrade():
    def fetch(url: str, headers=None):
        if "api.deezer.com" in url:
            return {"data": []} if "search" in url else {}
        if "itunes.apple.com" in url:
            return {
                "results": [
                    {
                        "trackName": "Bài Hát Mẫu",
                        "artistName": "Nghệ Sĩ Mẫu",
                        "collectionName": "Album iTunes",
                        "primaryGenreName": "V-Pop",
                        "artworkUrl100": "https://is1-ssl.mzstatic.com/image/thumb/Music/100x100bb.jpg",
                        "trackNumber": 7,
                        "trackCount": 12,
                        "discNumber": 1,
                        "discCount": 1,
                        "releaseDate": "2026-01-15T08:00:00Z",
                        "trackTimeMillis": 200000,
                        "trackExplicitness": "notExplicit",
                    }
                ]
            }
        if "lrclib" in url or "musicbrainz" in url:
            return {}
        return {}

    # Com o álbum do NCT a confirmar o mesmo lançamento, a fonte pode
    # preencher posição/capa; o nome do álbum continua a ser o do NCT.
    enriched = EnrichmentService(fetch).enrich(
        base_song(album="Album iTunes", genre=None, cover_url=None)
    )
    assert enriched.album == "Album iTunes"
    assert enriched.genre == "V-Pop"
    assert enriched.track_number == 7
    assert enriched.total_tracks == 12
    assert enriched.cover_url == "https://is1-ssl.mzstatic.com/image/thumb/Music/1000x1000bb.jpg"
    assert enriched.release_date == "2026-01-15"
    assert enriched.explicit is False
