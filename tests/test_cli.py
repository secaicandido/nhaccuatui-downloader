import json
from pathlib import Path

import pytest
from conftest import fixture_router, make_client
from typer.testing import CliRunner

from nhaccuatui_downloader import __version__
from nhaccuatui_downloader.cli import app

runner = CliRunner()
SONG_URL = "https://www.nhaccuatui.com/song/bai-hat-mau-FAKEKEY1234"


@pytest.fixture()
def patched_client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        "nhaccuatui_downloader.cli._build_client",
        lambda settings: make_client(fixture_router),
    )


def test_help_lists_commands():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for command in ("download", "info", "search", "playlist"):
        assert command in result.output


def test_version():
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.output


def test_info_shows_metadata_without_signed_url(patched_client):
    result = runner.invoke(app, ["info", SONG_URL])
    assert result.exit_code == 0, result.output
    assert "Bài Hát Mẫu" in result.output
    assert "Nghệ Sĩ Mẫu" in result.output
    assert "st=fake" not in result.output  # URL assinada é ocultada por padrão


def test_info_json(patched_client):
    result = runner.invoke(app, ["info", SONG_URL, "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["key"] == "FAKEKEY1234"
    assert data["streams"][1]["quality"] == "320"
    assert "download=true" in data["streams"][1]["url"]


def test_search_json(patched_client):
    result = runner.invoke(app, ["search", "bài mẫu", "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert {item["key"] for item in data} == {"FAKEKEY1234", "RELKEY00001"}


def test_download_rejects_foreign_host():
    result = runner.invoke(app, ["download", "https://example.com/song/FAKEKEY1234"])
    assert result.exit_code == 1
    assert "não permitido" in result.output


def test_download_dry_run(patched_client, tmp_path: Path):
    result = runner.invoke(
        app,
        ["download", SONG_URL, "--dry-run", "--no-progress", "-o", str(tmp_path)],
    )
    assert result.exit_code == 0, result.output
    assert "dry-run" in result.output
    assert not list(tmp_path.rglob("*.mp3"))


def test_download_invalid_quality():
    result = runner.invoke(app, ["download", SONG_URL, "--quality", "wma"])
    assert result.exit_code == 2


def test_info_playlist_table(patched_client):
    result = runner.invoke(
        app,
        ["info", "https://www.nhaccuatui.com/playlist/playlist-mau-PLAYKEY12345"],
    )
    assert result.exit_code == 0, result.output
    assert "Playlist Mẫu" in result.output
    assert "Bài Một" in result.output


def test_search_table(patched_client):
    result = runner.invoke(app, ["search", "bài mẫu"])
    assert result.exit_code == 0, result.output
    assert "Bài Hát Mẫu" in result.output


def test_download_from_file_without_positional_url(patched_client, tmp_path: Path):
    url_file = tmp_path / "urls.txt"
    url_file.write_text(f"# comentário\n{SONG_URL}\n", encoding="utf-8")
    result = runner.invoke(
        app,
        [
            "download",
            "--from-file",
            str(url_file),
            "--dry-run",
            "--no-progress",
            "-o",
            str(tmp_path),
        ],
    )
    assert result.exit_code == 0, result.output
    assert "dry-run" in result.output
