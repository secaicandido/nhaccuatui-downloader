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
    for command in ("download", "info", "search", "playlist", "chart", "list", "web"):
        assert command in result.output


def test_version():
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.output


def test_main_py_entrypoint():
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[1]
    assert (root / "main.py").is_file()
    assert (root / "run.sh").is_file()
    completed = subprocess.run(
        [sys.executable, "main.py", "--version"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0
    assert __version__ in completed.stdout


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


def test_search_type_album_and_all_json(monkeypatch: pytest.MonkeyPatch):
    import httpx
    from conftest import fixture_router, make_client

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v3/search/all":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "songs": [
                            {
                                "key": "FAKEKEY1234",
                                "name": "Bài Hát Mẫu",
                                "artistName": "Nghệ Sĩ Mẫu",
                                "duration": 200,
                            }
                        ],
                        "albums": [
                            {
                                "key": "ALBUMKEY777",
                                "name": "Museu",
                                "artistName": "Trono Oficial",
                                "totalSongs": 10,
                                "isAlbum": True,
                            }
                        ],
                        "playlists": [
                            {"key": "PLAYKEY9999", "name": "Mix Manhã", "totalSongs": 12}
                        ],
                    },
                },
            )
        return fixture_router(request)

    monkeypatch.setattr(
        "nhaccuatui_downloader.cli._build_client",
        lambda settings: make_client(handler),
    )
    albums = runner.invoke(app, ["search", "Museu", "--type", "album"])
    assert albums.exit_code == 0, albums.output
    assert "Álbuns" in albums.output
    assert "ALBU" in albums.output  # URL pode ser truncada pela largura da tabela

    all_json = runner.invoke(app, ["search", "Museu", "--type", "all", "--json"])
    assert all_json.exit_code == 0, all_json.output
    data = json.loads(all_json.output)
    assert data["albums"][0]["key"] == "ALBUMKEY777"
    assert data["playlists"][0]["key"] == "PLAYKEY9999"
    assert data["songs"][0]["key"] == "FAKEKEY1234"


def test_download_rejects_foreign_host():
    result = runner.invoke(app, ["download", "https://example.com/song/FAKEKEY1234"])
    assert result.exit_code == 1
    assert "não permitido" in result.output


def test_list_table_copy_and_idm_txt(patched_client, tmp_path: Path):
    playlist_url = "https://www.nhaccuatui.com/playlist/playlist-mau-PLAYKEY12345"

    table = runner.invoke(app, ["list", playlist_url])
    assert table.exit_code == 0, table.output
    assert "Bài Một" in table.output
    assert "128 kbps" in table.output

    copy = runner.invoke(app, ["list", playlist_url, "--format", "copy"])
    assert copy.exit_code == 0, copy.output
    assert "1. Bài Một - Nghệ Sĩ A" in copy.output
    assert "a1.mp3" in copy.output

    txt = runner.invoke(
        app, ["list", playlist_url, "--format", "txt", "--output-dir", str(tmp_path)]
    )
    assert txt.exit_code == 0, txt.output
    files = list(tmp_path.glob("nct-*.txt"))
    assert len(files) == 1
    content = files[0].read_text(encoding="utf-8")
    assert "Álbum: Playlist Mẫu" in content
    assert "Tasks → Import → From Text File" in content


def test_list_chart_json_and_chart_dry_run(patched_client, tmp_path: Path):
    chart_url = "https://www.nhaccuatui.com/chart/1-5-d352-2025"
    listed = runner.invoke(app, ["list", chart_url, "--format", "json"])
    assert listed.exit_code == 0, listed.output
    data = json.loads(listed.output)
    assert data["title"] == "Top 50 Bài Hát Thịnh Hành"
    assert data["available"] == 2
    assert "a1.mp3" in data["entries"][0]["url"]

    dry = runner.invoke(
        app, ["chart", chart_url, "--dry-run", "--no-progress", "-o", str(tmp_path)]
    )
    assert dry.exit_code == 0, dry.output
    assert "dry-run" in dry.output
    assert not list(tmp_path.rglob("*.mp3"))


def test_list_invalid_format():
    result = runner.invoke(app, ["list", SONG_URL, "--format", "yaml"])
    assert result.exit_code == 2


def test_info_chart(patched_client):
    result = runner.invoke(app, ["info", "https://www.nhaccuatui.com/chart/1-5-d352-2025"])
    assert result.exit_code == 0, result.output
    assert "Top 50 Bài Hát Thịnh Hành" in result.output
    assert "Bài Một" in result.output


def test_download_dry_run(patched_client, tmp_path: Path):
    result = runner.invoke(
        app,
        ["download", SONG_URL, "--dry-run", "--no-progress", "-o", str(tmp_path)],
    )
    assert result.exit_code == 0, result.output
    assert "dry-run" in result.output
    assert not list(tmp_path.rglob("*.mp3"))


def test_web_port_in_use_friendly_error(monkeypatch: pytest.MonkeyPatch):
    import sys
    import types

    fake_uvicorn = types.ModuleType("uvicorn")

    def _boom(*args, **kwargs):
        raise OSError(98, "Address already in use")

    fake_uvicorn.run = _boom  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "uvicorn", fake_uvicorn)
    result = runner.invoke(app, ["web", "--port", "8765", "--no-open"])
    assert result.exit_code == 1
    assert "porta pode estar em uso" in result.output
    assert "Traceback" not in result.output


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
