import time
from pathlib import Path

import httpx
import pytest
from conftest import fixture_router, make_client
from fastapi.testclient import TestClient

from nhaccuatui_downloader.config import Settings
from nhaccuatui_downloader.web import create_app
from nhaccuatui_downloader.web.jobs import Job, JobCancelled, JobManager, JobRequest

SONG_URL = "https://www.nhaccuatui.com/song/bai-hat-mau-FAKEKEY1234"
MP3_BYTES = (b"\xff\xfb\x90\x00" + b"\x00" * 413) * 10


def web_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/api/v3/search/top-key/list":
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {"topKeyList": [{"key": "Supercar"}, {"key": "Museu"}]},
            },
        )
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
                            "image": "https://image-cdn.nct.vn/song/fake_300.jpg",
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
                            "artistName": "Trono Oficial",
                            "totalSongs": 10,
                            "isAlbum": True,
                            "image": "https://image-cdn.nct.vn/album/x_300.jpg",
                        }
                    ],
                    "playlists": [
                        {
                            "key": "PLAYKEY9999",
                            "name": "Mix Manhã",
                            "artistName": "DJ Teste",
                            "totalSongs": 12,
                        }
                    ],
                },
            },
        )
    host = request.url.host or ""
    if host in {"api.deezer.com", "itunes.apple.com", "lrclib.net", "musicbrainz.org"}:
        return httpx.Response(404, json={})
    if "image-cdn.nct.vn" in str(request.url):
        return httpx.Response(200, content=b"\xff\xd8\xff\xe0fakejpeg")
    if host.endswith("nct.vn") and request.url.path.endswith(".mp3"):
        return httpx.Response(
            200, content=MP3_BYTES, headers={"Content-Length": str(len(MP3_BYTES))}
        )
    return fixture_router(request)


@pytest.fixture()
def client_and_app(tmp_path: Path):
    settings = Settings(output_dir=tmp_path, retries=0, retry_backoff=0.0)
    app = create_app(settings, client_factory=lambda: make_client(web_handler))
    return TestClient(app), tmp_path


def test_index_and_health(client_and_app):
    client, _tmp = client_and_app
    home = client.get("/")
    assert home.status_code == 200
    assert "NhacCuaTui Downloader" in home.text
    assert "/static/app.js" in home.text

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    assert client.get("/static/style.css").status_code == 200
    assert client.get("/static/app.js").status_code == 200


def test_search_endpoint(client_and_app):
    client, _tmp = client_and_app
    response = client.get("/api/search", params={"q": "bài mẫu"})
    assert response.status_code == 200
    keys = {r["key"] for r in response.json()["results"]}
    assert "FAKEKEY1234" in keys


def test_search_typed_sections_and_filter(client_and_app):
    client, _tmp = client_and_app
    data = client.get("/api/search", params={"q": "Museu"}).json()
    assert data["albums"][0]["url"] == "https://www.nhaccuatui.com/album/ALBUMKEY777"
    assert data["albums"][0]["total_songs"] == 10
    assert data["playlists"][0]["title"] == "Mix Manhã"
    assert data["results"][0]["key"] == "FAKEKEY1234"

    only_albums = client.get("/api/search", params={"q": "Museu", "type": "album"}).json()
    assert only_albums["albums"] and only_albums["songs"] == [] and only_albums["playlists"] == []

    assert client.get("/api/search", params={"q": "x", "type": "video"}).status_code == 400


def test_search_results_include_cover_thumbnails(client_and_app):
    client, _tmp = client_and_app
    data = client.get("/api/search", params={"q": "Museu"}).json()
    assert data["songs"][0]["image_url"] == "https://image-cdn.nct.vn/song/fake_300.jpg"
    assert data["albums"][0]["image_url"] == "https://image-cdn.nct.vn/album/x_300.jpg"


def test_suggestions_endpoint(client_and_app):
    client, _tmp = client_and_app
    trending = client.get("/api/suggestions").json()
    assert "Supercar" in trending["terms"]

    typed = client.get("/api/suggestions", params={"q": "Museu"}).json()
    assert "Museu" in typed["terms"]
    assert typed["artists"][0]["name"] == "Museu de Ciències"
    assert typed["artists"][0]["image_url"].endswith("museu_300.jpg")
    assert typed["artists"][0]["total_songs"] == 42


def test_preview_and_export(client_and_app):
    client, _tmp = client_and_app
    preview = client.post("/api/preview", json={"url": SONG_URL, "quality": "best"})
    assert preview.status_code == 200, preview.text
    data = preview.json()
    assert data["total"] == 1
    assert data["entries"][0]["quality"] == "320"
    assert data["entries"][0]["url"] is not None
    assert data["entries"][0]["image_url"].endswith("fake_300.jpg")

    copy = client.post("/api/export", json={"url": SONG_URL, "quality": "320", "format": "copy"})
    assert copy.status_code == 200
    assert "main_hq.mp3" in copy.text

    txt = client.post("/api/export", json={"url": SONG_URL, "quality": "320", "format": "txt"})
    assert txt.status_code == 200
    assert "Tasks → Import → From Text File" in txt.text
    assert 'filename="nct-' in txt.headers.get("content-disposition", "")


def test_preview_invalid_url_is_400(client_and_app):
    client, _tmp = client_and_app
    response = client.post("/api/preview", json={"url": "https://example.com/song/x"})
    assert response.status_code == 400


def test_job_download_end_to_end_and_file_serving(client_and_app):
    client, tmp_path = client_and_app
    created = client.post(
        "/api/jobs",
        json={"urls": [SONG_URL], "quality": "128", "embed_metadata": False, "enrich": False},
    )
    assert created.status_code == 202, created.text
    job_id = created.json()["id"]

    deadline = time.time() + 15
    snapshot = {}
    while time.time() < deadline:
        snapshot = client.get(f"/api/jobs/{job_id}").json()
        if snapshot["status"] in {"done", "failed", "cancelled"}:
            break
        time.sleep(0.1)
    assert snapshot["status"] == "done", snapshot
    assert snapshot["results"][0]["status"] == "downloaded"
    rel = snapshot["results"][0]["path"]
    assert rel and (tmp_path / rel).is_file()

    download = client.get(f"/api/files/{rel}")
    assert download.status_code == 200
    assert download.content == MP3_BYTES

    listing = client.get("/api/jobs").json()
    assert any(j["id"] == job_id for j in listing["jobs"])


def test_job_validation_and_not_found(client_and_app):
    client, _tmp = client_and_app
    assert client.post("/api/jobs", json={"urls": [], "quality": "wma"}).status_code == 422
    assert client.get("/api/jobs/naoexiste").status_code == 404
    assert client.delete("/api/jobs/naoexiste").status_code == 404


def test_file_serving_blocks_traversal(client_and_app):
    client, _tmp = client_and_app
    response = client.get("/api/files/%2e%2e%2f%2e%2e%2fetc%2fpasswd")
    assert response.status_code == 404


def test_job_events_sse_stream(client_and_app):
    client, _tmp = client_and_app
    created = client.post(
        "/api/jobs",
        json={"urls": [SONG_URL], "quality": "128", "embed_metadata": False, "enrich": False},
    )
    job_id = created.json()["id"]
    # espera terminar para o stream fechar logo após o snapshot final
    deadline = time.time() + 15
    while time.time() < deadline:
        if client.get(f"/api/jobs/{job_id}").json()["status"] == "done":
            break
        time.sleep(0.1)
    with client.stream("GET", f"/api/jobs/{job_id}/events") as response:
        assert response.status_code == 200
        body = ""
        for line in response.iter_lines():
            body += line + "\n"
            if "event: done" in body:
                break
    assert "event: update" in body
    assert "event: done" in body
    assert '"status": "done"' in body


def test_job_cancel_callback_raises():
    settings = Settings(retries=0, retry_backoff=0.0)
    manager = JobManager(lambda: None, Path("/tmp"), settings)
    import threading

    job = Job(id="x", request=JobRequest(urls=[]), output_dir=Path("/tmp"))
    job.cancel_event.set()
    callback = manager._make_callback(job)  # noqa: SLF001 - teste unitário interno
    with pytest.raises(JobCancelled):
        callback("progress", 1, 10, Path("f.mp3"))
    assert threading.Event() is not None
