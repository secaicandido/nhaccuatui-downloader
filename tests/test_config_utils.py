import pytest

from nhaccuatui_downloader.config import Settings
from nhaccuatui_downloader.utils import (
    format_duration,
    infer_extension,
    parse_iso8601_duration,
    render_output_template,
    sanitize_filename,
)


def test_settings_defaults():
    settings = Settings.from_env({})
    assert settings.quality == "best"
    assert settings.workers == 1
    assert settings.cookie is None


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


def test_embed_metadata_never_raises(tmp_path):
    from nhaccuatui_downloader.metadata import embed_metadata
    from nhaccuatui_downloader.models import Song

    song = Song(key="FAKEKEY1234", title="T", artist="A")
    assert embed_metadata(tmp_path / "x.txt", song) is False
    garbage = tmp_path / "x.mp3"
    garbage.write_bytes(b"isto nao e um mp3")
    assert embed_metadata(garbage, song) is False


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
