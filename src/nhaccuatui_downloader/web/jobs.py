"""Jobs de download em background para a UI web.

Cada job corre num thread próprio com o Downloader existente; o callback
de progresso atualiza um snapshot thread-safe consumido pela UI via
polling/SSE. Cancelar = flag verificada no callback de progresso.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import Settings
from ..downloader import ChartDownloadResult, Downloader, DownloadOptions, PlaylistDownloadResult
from ..exceptions import NhacCuaTuiError
from ..extractor import NctExtractor
from ..utils import sanitize_filename

_TERMINAL = {"done", "failed", "cancelled"}


class JobCancelled(Exception):
    """Levantada pelo callback de progresso quando o utilizador cancela."""


@dataclass(slots=True)
class JobRequest:
    urls: list[str]
    quality: str = "best"
    embed_metadata: bool = True
    enrich: bool = True
    lyrics: bool = False
    workers: int = 1
    delay_seconds: float = 0.0
    output_name: str = ""


@dataclass(slots=True)
class Job:
    id: str
    request: JobRequest
    output_dir: Path
    status: str = "queued"  # queued|running|done|failed|cancelled
    seq: int = 0
    error: str | None = None
    results: list[dict[str, Any]] = field(default_factory=list)
    current_name: str = ""
    current_downloaded: int = 0
    current_total: int | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event)

    @property
    def terminal(self) -> bool:
        return self.status in _TERMINAL


class JobManager:
    """Cria/serve jobs; cada job obtém o seu cliente via factory."""

    def __init__(
        self,
        client_factory: Callable[[], Any],
        base_output_dir: Path,
        settings: Settings,
    ) -> None:
        self._client_factory = client_factory
        self._base_output_dir = Path(base_output_dir)
        self._settings = settings
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    # -- API ---------------------------------------------------------------
    def create_job(self, request: JobRequest) -> Job:
        output_dir = self._base_output_dir
        if request.output_name.strip():
            output_dir = output_dir / sanitize_filename(request.output_name.strip())
        job = Job(id=uuid.uuid4().hex[:12], request=request, output_dir=output_dir)
        with self._lock:
            self._jobs[job.id] = job
        thread = threading.Thread(
            target=self._run, args=(job,), daemon=True, name=f"nct-job-{job.id}"
        )
        thread.start()
        return job

    def get_job(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list_jobs(self) -> list[Job]:
        with self._lock:
            return sorted(self._jobs.values(), key=lambda j: j.id, reverse=True)

    def cancel_job(self, job_id: str) -> bool:
        job = self.get_job(job_id)
        if job is None or job.terminal:
            return False
        job.cancel_event.set()
        return True

    def serialize(self, job: Job) -> dict[str, Any]:
        percent = None
        if job.current_total:
            percent = round(100 * job.current_downloaded / job.current_total, 1)
        return {
            "id": job.id,
            "status": job.status,
            "seq": job.seq,
            "urls": list(job.request.urls),
            "quality": job.request.quality,
            "error": job.error,
            "results": list(job.results),
            "current": {
                "name": job.current_name,
                "downloaded": job.current_downloaded,
                "total": job.current_total,
                "percent": percent,
            },
        }

    # -- execução ------------------------------------------------------------
    def _make_callback(self, job: Job) -> Callable[[str, int, int | None, Path], None]:
        def callback(event: str, downloaded: int, total: int | None, path: Path) -> None:
            if job.cancel_event.is_set():
                raise JobCancelled("Download cancelado pelo utilizador.")
            with self._lock:
                job.current_name = path.name
                job.current_downloaded = downloaded
                if total is not None:
                    job.current_total = total
                job.seq += 1

        return callback

    def _run(self, job: Job) -> None:
        with self._lock:
            job.status = "running"
            job.seq += 1
        try:
            with self._client_factory() as client:
                extractor = NctExtractor(client)
                options = DownloadOptions(
                    output_dir=job.output_dir,
                    quality=job.request.quality,
                    embed_metadata=job.request.embed_metadata,
                    enrich=job.request.enrich,
                    download_lyrics=job.request.lyrics,
                    workers=job.request.workers,
                    delay_seconds=job.request.delay_seconds,
                    retries=self._settings.retries,
                    progress_callback=self._make_callback(job),
                )
                downloader = Downloader(extractor, client, options)
                for url in job.request.urls:
                    if job.cancel_event.is_set():
                        raise JobCancelled("Download cancelado pelo utilizador.")
                    try:
                        result = downloader.download_url(url)
                    except (NhacCuaTuiError, ValueError) as exc:
                        with self._lock:
                            job.results.append(
                                {
                                    "status": "failed",
                                    "url": url,
                                    "error": str(exc),
                                    "path": None,
                                    "size": None,
                                }
                            )
                            job.seq += 1
                        continue
                    self._append_result(job, result)
            with self._lock:
                job.status = "done"
                job.seq += 1
        except JobCancelled:
            with self._lock:
                job.status = "cancelled"
                job.seq += 1
        except Exception as exc:  # job em thread: nunca derrubar o servidor
            with self._lock:
                job.status = "failed"
                job.error = str(exc)
                job.seq += 1

    def _append_result(self, job: Job, result: Any) -> None:
        items = (
            result.results
            if isinstance(result, (PlaylistDownloadResult, ChartDownloadResult))
            else [result]
        )
        with self._lock:
            for item in items:
                rel = None
                if getattr(item, "path", None) is not None:
                    try:
                        rel = str(Path(item.path).relative_to(job.output_dir))
                    except ValueError:
                        try:
                            rel = str(Path(item.path).relative_to(self._base_output_dir))
                        except ValueError:
                            rel = Path(item.path).name
                job.results.append(
                    {
                        "status": item.status,
                        "title": item.song.title if getattr(item, "song", None) else None,
                        "path": rel,
                        "size": item.size_bytes,
                        "error": item.error,
                    }
                )
            job.seq += 1
