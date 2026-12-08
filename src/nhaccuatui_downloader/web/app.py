"""App FastAPI da UI web: preview/search/jobs/download de ficheiros."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field

from .. import __version__
from ..client import NctClient
from ..config import Settings
from ..exceptions import ContentNotFoundError, InvalidURLError, NhacCuaTuiError
from ..export import format_copy_text, format_idm_text, idm_filename, resolve_listing
from ..extractor import NctExtractor
from ..urls import normalize_input
from .jobs import JobManager, JobRequest

_STATIC_DIR = Path(__file__).resolve().parent / "static"
_Quality = Literal["best", "128", "320", "lossless"]


class PreviewRequest(BaseModel):
    url: str
    quality: _Quality = "best"


class ExportRequest(BaseModel):
    url: str
    quality: _Quality = "best"
    format: Literal["copy", "txt"] = "copy"


class JobCreate(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=50)
    quality: _Quality = "best"
    embed_metadata: bool = True
    enrich: bool = True
    lyrics: bool = False
    workers: int = Field(default=1, ge=1, le=16)
    delay_seconds: float = Field(default=0.0, ge=0, le=3600)
    output_name: str = ""


def create_app(
    settings: Settings | None = None,
    client_factory: Callable[[], Any] | None = None,
) -> FastAPI:
    resolved = settings or Settings.from_env()
    factory: Callable[[], Any] = client_factory or (lambda: NctClient(resolved))
    manager = JobManager(factory, resolved.output_dir, resolved)

    app = FastAPI(title="NhacCuaTui Downloader", version=__version__)
    app.state.settings = resolved
    app.state.manager = manager
    app.state.client_factory = factory

    @contextmanager
    def _client():
        with factory() as client:
            yield client

    def _listing_or_400(url: str, quality: str):
        try:
            normalized = normalize_input(url)
        except InvalidURLError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            with _client() as client:
                return resolve_listing(NctExtractor(client), normalized, quality)
        except ContentNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except InvalidURLError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except NhacCuaTuiError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    # -- páginas -----------------------------------------------------------
    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(_STATIC_DIR / "index.html", media_type="text/html")

    @app.get("/static/style.css", include_in_schema=False)
    def stylesheet() -> FileResponse:
        return FileResponse(_STATIC_DIR / "style.css", media_type="text/css")

    @app.get("/static/app.js", include_in_schema=False)
    def script() -> FileResponse:
        return FileResponse(_STATIC_DIR / "app.js", media_type="text/javascript")

    # -- API -----------------------------------------------------------------
    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/search")
    def search(q: str, limit: int = 10, type: str = "all") -> dict[str, Any]:
        if not q.strip():
            raise HTTPException(status_code=400, detail="Consulta vazia.")
        if type not in {"all", "song", "album", "playlist"}:
            raise HTTPException(
                status_code=400, detail="type inválido. Use all, song, album ou playlist."
            )
        limit = max(1, min(limit, 50))
        try:
            with _client() as client:
                outcome = NctExtractor(client).search_all(q.strip(), limit=limit)
        except ContentNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except NhacCuaTuiError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        def song_dict(r: Any) -> dict[str, Any]:
            return {
                "key": r.key,
                "title": r.title,
                "artist": r.artist,
                "duration_seconds": r.duration_seconds,
                "image_url": r.image_url,
                "url": r.url,
            }

        def collection_dict(c: Any) -> dict[str, Any]:
            return {
                "kind": c.kind,
                "key": c.key,
                "title": c.title,
                "artist": c.artist,
                "image_url": c.image_url,
                "total_songs": c.total_songs,
                "url": c.url,
            }

        songs = [song_dict(r) for r in outcome.songs] if type in {"all", "song"} else []
        albums = [collection_dict(c) for c in outcome.albums] if type in {"all", "album"} else []
        playlists = (
            [collection_dict(c) for c in outcome.playlists] if type in {"all", "playlist"} else []
        )
        return {
            "query": q.strip(),
            "type": type,
            "songs": songs,
            "albums": albums,
            "playlists": playlists,
            # Compatibilidade: "results" continua a ser a lista de faixas.
            "results": songs,
        }

    @app.get("/api/suggestions")
    def suggestions(q: str = "") -> dict[str, Any]:
        """Termos em tendência (sem query) ou termos + artistas com capa."""
        try:
            with _client() as client:
                terms, artists = NctExtractor(client).suggestions(q.strip())
        except NhacCuaTuiError:
            terms, artists = [], []
        return {
            "terms": terms,
            "artists": [
                {
                    "name": a.name,
                    "key": a.key,
                    "image_url": a.image_url,
                    "total_songs": a.total_songs,
                }
                for a in artists
            ],
        }

    @app.post("/api/preview")
    def preview(payload: PreviewRequest) -> dict[str, Any]:
        listing = _listing_or_400(payload.url, payload.quality)
        return {
            "title": listing.title,
            "url": listing.url,
            "quality": listing.quality,
            "total": listing.total,
            "available": listing.available_count,
            "entries": [
                {
                    "index": e.index,
                    "title": e.title,
                    "artist": e.artist,
                    "duration_seconds": e.duration_seconds,
                    "quality": e.quality,
                    "url": e.url,
                    "file_size": e.file_size,
                    "image_url": e.image_url,
                    "error": e.error,
                }
                for e in listing.entries
            ],
        }

    @app.post("/api/export")
    def export(payload: ExportRequest) -> PlainTextResponse:
        listing = _listing_or_400(payload.url, payload.quality)
        if payload.format == "txt":
            return PlainTextResponse(
                format_idm_text(listing),
                headers={"Content-Disposition": f'attachment; filename="{idm_filename(listing)}"'},
            )
        return PlainTextResponse(format_copy_text(listing))

    @app.post("/api/jobs", status_code=202)
    def create_job(payload: JobCreate) -> dict[str, Any]:
        job = manager.create_job(
            JobRequest(
                urls=[u.strip() for u in payload.urls if u.strip()],
                quality=payload.quality,
                embed_metadata=payload.embed_metadata,
                enrich=payload.enrich,
                lyrics=payload.lyrics,
                workers=payload.workers,
                delay_seconds=payload.delay_seconds,
                output_name=payload.output_name,
            )
        )
        return manager.serialize(job)

    @app.get("/api/jobs")
    def list_jobs() -> dict[str, Any]:
        return {"jobs": [manager.serialize(job) for job in manager.list_jobs()]}

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str) -> dict[str, Any]:
        job = manager.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job não encontrado.")
        return manager.serialize(job)

    @app.delete("/api/jobs/{job_id}")
    def cancel_job(job_id: str) -> dict[str, Any]:
        job = manager.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job não encontrado.")
        return {"id": job_id, "cancelled": manager.cancel_job(job_id)}

    @app.get("/api/jobs/{job_id}/events")
    async def job_events(job_id: str) -> StreamingResponse:
        job = manager.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job não encontrado.")

        async def generate():
            last_seq = -1
            while True:
                snapshot = manager.serialize(job)
                if snapshot["seq"] != last_seq:
                    yield f"event: update\ndata: {json.dumps(snapshot, ensure_ascii=False)}\n\n"
                    last_seq = snapshot["seq"]
                if job.terminal:
                    yield f"event: done\ndata: {json.dumps(snapshot, ensure_ascii=False)}\n\n"
                    break
                await asyncio.sleep(0.25)

        return StreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/files/{file_path:path}")
    def serve_file(file_path: str) -> FileResponse:
        base = resolved.output_dir.resolve()
        target = (base / file_path).resolve()
        if target != base and base not in target.parents:
            raise HTTPException(status_code=404, detail="Ficheiro não encontrado.")
        if not target.is_file():
            raise HTTPException(status_code=404, detail="Ficheiro não encontrado.")
        return FileResponse(target)

    return app
