import pytest

from nhaccuatui_downloader.config import Settings
from nhaccuatui_downloader.utils import (
    format_duration,
    infer_extension,
    parse_iso8601_duration,
    render_output_template,
    sanitize_filename,
    thumbnail_url,
)


def test_settings_defaults():
    settings = Settings.from_env({})
    assert settings.quality == "best"
    assert settings.workers == 1
    assert settings.cookie is None
    # Regressão: sem NCT_OUTPUT_DIR, output_dir tem de ser um Path real
    # (num slots dataclass, Settings.output_dir é um member_descriptor).
    from pathlib import Path

    assert isinstance(settings.output_dir, Path)
    assert settings.output_dir == Path.home() / "Music" / "NhacCuaTui"


def test_settings_from_env():
    settings = Settings.from_env(
        {
            "NCT_QUALITY": "320",
            "NCT_WORKERS": "4",
            "NCT_RETRIES": "5",
            "NCT_COOKIE": "sessao-do-usuario",
            "NCT_OUTPUT_DIR": "~/Musica NCT",
        }
    )
    assert settings.quality == "320"
    assert settings.workers == 4
    assert settings.retries == 5
    assert settings.cookie == "sessao-do-usuario"
    assert settings.output_dir.name == "Musica NCT"


@pytest.mark.parametrize(
    "env",
    [
        {"NCT_WORKERS": "0"},
        {"NCT_WORKERS": "abc"},
        {"NCT_RETRIES": "99"},
        {"NCT_QUALITY": "wma"},
        {"NCT_TIMEOUT": "-1"},
    ],
)
def test_settings_rejects_invalid_env(env):
    with pytest.raises(ValueError):
        Settings.from_env(env)


def test_sanitize_filename_blocks_traversal_and_illegal_chars():
    cleaned = sanitize_filename('../../etc/passwd <>:"|?*')
    assert "/" not in cleaned
    assert "\\" not in cleaned
    assert ".." not in cleaned
    assert cleaned


def test_sanitize_filename_preserves_unicode_and_truncates():
    assert sanitize_filename("Bài Hát Mẫu") == "Bài Hát Mẫu"
    assert len(sanitize_filename("a" * 500)) == 180
    assert sanitize_filename("   ") == "musica"


def test_render_output_template():
    path = render_output_template(
        "{index:02d} - {artist} - {title}",
        {"index": 3, "artist": "Artista", "title": "Música"},
    )
    assert str(path) == "03 - Artista - Música"


@pytest.mark.parametrize("template", ["../{title}", "/tmp/{title}", "~/Musica/{title}", ""])
def test_render_output_template_rejects_escapes(template):
    with pytest.raises(ValueError):
        render_output_template(template, {"title": "X"})


def _minimal_mp3_bytes() -> bytes:
    # Quadro MPEG1 Layer III válido (128 kbps, 44.1 kHz): header + padding.
    frame = b"\xff\xfb\x90\x00" + b"\x00" * 413
    return frame * 10


def test_embed_metadata_mp3_full_tags(tmp_path):
    from mutagen.id3 import ID3

    from nhaccuatui_downloader.metadata import embed_metadata
    from nhaccuatui_downloader.models import Song

    path = tmp_path / "musica.mp3"
    path.write_bytes(_minimal_mp3_bytes())
    song = Song(
        key="FAKEKEY1234",
        title="Bài Hát Mẫu",
        artist="Nghệ Sĩ Mẫu, Nghệ Sĩ Hai",
        artists=["Nghệ Sĩ Mẫu", "Nghệ Sĩ Hai"],
        album="Album Mẫu",
        album_artist="Nghệ Sĩ Mẫu",
        genre="Nhạc Trẻ",
        release_date="2026-02-28",
        composer="Compositor Teste",
        publisher="BELIEVE MUSIC",
        label="Label Teste",
        copyright="℗ 2026 Label Teste",
        original_date="2026-02-25",
        lyrics="Lời bài hát mẫu",
        page_url="https://www.nhaccuatui.com/song/FAKEKEY1234",
        isrc="VNTEST123456",
        bpm=120,
        explicit=False,
    )
    ok = embed_metadata(
        path,
        song,
        cover_bytes=b"\xff\xd8\xff\xe0fakejpeg",
        track_number=3,
        total_tracks=10,
    )
    assert ok is True
    tags = ID3(str(path))

    def text(frame_id: str) -> str:
        frame = tags.get(frame_id)
        return str(frame.text[0]) if frame is not None and getattr(frame, "text", None) else ""

    assert text("TIT2") == "Bài Hát Mẫu"
    # ID3v2.3 serializa múltiplos valores separados por "/"
    assert text("TPE1").replace("/", ", ") == "Nghệ Sĩ Mẫu, Nghệ Sĩ Hai"
    assert text("TPE2") == "Nghệ Sĩ Mẫu"
    assert text("TALB") == "Album Mẫu"
    assert text("TCON") == "Nhạc Trẻ"
    assert text("TDRC") == "2026-02-28"
    assert text("TRCK") == "3/10"
    assert text("TCOM") == "Compositor Teste"
    assert text("TPUB") == "Label Teste"  # label editorial manda sobre a distribuidora
    assert text("TCOP") == "℗ 2026 Label Teste"
    assert text("TDOR") == "2026-02-25"
    assert text("TSRC") == "VNTEST123456"
    assert text("TBPM") == "120"
    uslt_key = next(k for k in tags if k.startswith("USLT"))
    assert tags[uslt_key].lang == "und"  # sem idioma conhecido: nunca adivinhar "vie"
    assert "Lời bài hát mẫu" in str(next(tags[k] for k in tags if k.startswith("USLT")).text)
    assert any(k.startswith("APIC") for k in tags)
    assert tags["WOAS"].url == "https://www.nhaccuatui.com/song/FAKEKEY1234"
    assert str(tags.get("TXXX:NCT_KEY").text[0]) == "FAKEKEY1234"  # type: ignore[union-attr]


def test_embed_metadata_flac_and_m4a(tmp_path):
    import math
    import shutil
    import subprocess
    import wave

    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg indisponível para gerar fixture FLAC/M4A")

    from mutagen._file import File as MutagenFile

    from nhaccuatui_downloader.metadata import embed_metadata
    from nhaccuatui_downloader.models import Song

    wav_path = tmp_path / "tone.wav"
    with wave.open(str(wav_path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(44100)
        frames = b"".join(
            int(8000 * math.sin(2 * math.pi * 440 * i / 44100)).to_bytes(2, "little", signed=True)
            for i in range(4410)
        )
        wav.writeframes(frames)

    song = Song(
        key="FLACKEY1234",
        title="Faixa FLAC",
        artist="Artista FLAC",
        artists=["Artista FLAC"],
        album="Álbum FLAC",
        genre="Pop",
        release_date="2024-05-01",
        composer="Compositor FLAC",
        lyrics="Letra FLAC",
        page_url="https://www.nhaccuatui.com/song/FLACKEY1234",
    )
    cover = b"\x89PNG\r\n\x1a\n" + b"fakepng"

    flac_path = tmp_path / "faixa.flac"
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(wav_path), "-metadata", "watermark=lixo", str(flac_path)],
        capture_output=True,
        check=True,
        timeout=60,
    )
    assert (
        embed_metadata(flac_path, song, cover_bytes=cover, track_number=2, total_tracks=8) is True
    )
    flac_tags = MutagenFile(str(flac_path))
    assert flac_tags["title"] == ["Faixa FLAC"]
    assert flac_tags["album"] == ["Álbum FLAC"]
    assert flac_tags["tracknumber"] == ["2"]
    assert flac_tags["lyrics"] == ["Letra FLAC"]
    assert all(k.lower() != "watermark" for k in flac_tags)  # folha limpa
    assert flac_tags.pictures and flac_tags.pictures[0].mime == "image/png"
    # Reembutir substitui a capa em vez de acumular uma segunda imagem.
    assert embed_metadata(flac_path, song, cover_bytes=b"\x89PNG\r\n\x1a\nother") is True
    assert len(MutagenFile(str(flac_path)).pictures) == 1

    m4a_path = tmp_path / "faixa.m4a"
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(wav_path), "-c:a", "aac", str(m4a_path)],
        capture_output=True,
        check=True,
        timeout=60,
    )
    assert embed_metadata(m4a_path, song, cover_bytes=cover, track_number=2, total_tracks=8) is True
    mp4_tags = MutagenFile(str(m4a_path))
    assert mp4_tags["\xa9nam"] == ["Faixa FLAC"]
    assert mp4_tags["\xa9alb"] == ["Álbum FLAC"]
    assert mp4_tags["trkn"] == [(2, 8)]
    assert mp4_tags["\xa9lyr"] == ["Letra FLAC"]
    assert mp4_tags["covr"]


def test_embed_metadata_clean_slate_removes_watermarks(tmp_path):
    from mutagen.id3 import ID3, TALB, TENC, TIT2

    from nhaccuatui_downloader.metadata import embed_metadata
    from nhaccuatui_downloader.models import Song

    path = tmp_path / "sujo.mp3"
    path.write_bytes(_minimal_mp3_bytes())
    dirty = ID3()
    dirty.add(TIT2(encoding=3, text=["Título Velho"]))
    dirty.add(TALB(encoding=3, text=["NhacCuaTui.com"]))
    dirty.add(TENC(encoding=3, text=["watermark"]))
    dirty.save(str(path), v2_version=3)

    song = Song(
        key="CLEANKEY123",
        title="Título Novo",
        artist="Artista Novo",
        artists=["Artista Novo"],
        page_url="https://www.nhaccuatui.com/song/CLEANKEY123",
    )
    assert embed_metadata(path, song) is True
    tags = ID3(str(path))
    assert str(tags["TIT2"].text[0]) == "Título Novo"
    assert "TPE2" not in tags  # sem artista-de-álbum conhecido: omite, não inventa
    assert "TALB" not in tags  # watermark removido (sem álbum conhecido)
    assert "TENC" not in tags  # folha limpa: nada do ficheiro original fica


def test_embed_metadata_converts_webp_cover_to_jpeg(tmp_path):
    from mutagen.id3 import ID3

    from nhaccuatui_downloader.metadata import embed_metadata
    from nhaccuatui_downloader.models import Song

    pillow_image = pytest.importorskip("PIL.Image")
    import io

    buffer = io.BytesIO()
    pillow_image.new("RGB", (8, 8), (200, 30, 30)).save(buffer, "WEBP")
    webp_bytes = buffer.getvalue()
    assert webp_bytes[:4] == b"RIFF"

    path = tmp_path / "cover.mp3"
    path.write_bytes(_minimal_mp3_bytes())
    song = Song(key="COVERKEY123", title="T", artist="A", artists=["A"])
    assert embed_metadata(path, song, cover_bytes=webp_bytes) is True
    tags = ID3(str(path))
    apic_key = next(k for k in tags if k.startswith("APIC"))
    assert tags[apic_key].mime == "image/jpeg"
    assert tags[apic_key].data[:2] == b"\xff\xd8"  # JPEG, legível em todo o lado


def test_embed_metadata_never_raises(tmp_path):
    from nhaccuatui_downloader.metadata import embed_metadata
    from nhaccuatui_downloader.models import Song

    song = Song(key="FAKEKEY1234", title="T", artist="A")
    assert embed_metadata(tmp_path / "x.txt", song) is False
    garbage = tmp_path / "x.mp3"
    garbage.write_bytes(b"isto nao e um mp3")
    assert embed_metadata(garbage, song) is False


def test_thumbnail_url():
    assert thumbnail_url("https://image-cdn.nct.vn/song/x_1000.jpg") == (
        "https://image-cdn.nct.vn/song/x_300.jpg"
    )
    assert thumbnail_url("https://image-cdn.nct.vn/song/x_300.jpg") == (
        "https://image-cdn.nct.vn/song/x_300.jpg"
    )
    assert thumbnail_url("https://example.com/plain.jpg") == "https://example.com/plain.jpg"
    assert thumbnail_url(None) is None


def test_infer_extension_and_duration_helpers():
    assert infer_extension("https://stream.nct.vn/x/y.mp3?st=1") == "mp3"
    assert infer_extension("https://stream.nct.vn/x/y", "audio/mp4") == "m4a"
    assert infer_extension("https://stream.nct.vn/x/y", None, default="mp4") == "mp4"
    assert format_duration(200) == "3:20"
    assert format_duration(3661) == "1:01:01"
    assert format_duration(None) == "--:--"
    assert parse_iso8601_duration("PT3M20S") == 200
    assert parse_iso8601_duration("PT1H2M3S") == 3723
    assert parse_iso8601_duration("invalid") is None
