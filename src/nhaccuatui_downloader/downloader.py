"""Motor de download: streaming com retomada, playlists e HLS via ffmpeg.

 invariantes:
- escrita sempre em arquivo ``.part`` e promoção atômica com ``os.replace``;
- destino final é conferido para estar dentro da pasta de saída;
- falha de um item de playlist não interrompe os demais.
"""

from __future__ import annotations

import shutil
import subprocess
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import httpx

from .config import Settings
from .enrich import EnrichmentService
from .exceptions import (
    ContentUnavailableError,
    DownloadError,
    HlsError,
    InvalidURLError,
    NhacCuaTuiError,
)
from .extractor import NctExtractor, select_stream
from .metadata import embed_metadata
from .models import ChartInfo, PlaylistInfo, Song, SongRef, StreamOption
from .urls import NormalizedURL, canonical_song_url, is_allowed_media_url, normalize_input
from .utils import infer_extension, render_output_template, sanitize_filename, thumbnail_url

ProgressCallback = Callable[[str, int, int | None, Path], None]
_CHUNK_SIZE = 64 * 1024


@dataclass(slots=True)
class DownloadOptions:
    output_dir: Path
    quality: str = "best"
    overwrite: bool = False
    embed_metadata: bool = True  # todos os metadados embutidos, como no spotify-downloader
    enrich: bool = True  # completa composer/ISRC/etc. via Deezer/iTunes/MB/LRCLIB
    download_lyrics: bool = False
    output_template: str | None = None
    workers: int = 1
    playlist_subdir: bool = True
    dry_run: bool = False
    retries: int = 3
    delay_seconds: float = 0.0  # pausa entre itens em downloads sequenciais de coleção
    progress_callback: ProgressCallback | None = None

    def validate(self) -> DownloadOptions:
        if not 1 <= self.workers <= 16:
            raise ValueError("workers deve estar entre 1 e 16.")
        if self.retries < 0:
            raise ValueError("retries não pode ser negativo.")
        if not 0 <= self.delay_seconds <= 3600:
            raise ValueError("delay_seconds deve estar entre 0 e 3600.")
        return self


@dataclass(slots=True)
class SongDownloadResult:
    status: str  # downloaded | skipped | dry-run | failed
    path: Path | None = None
    song: Song | None = None
    stream: StreamOption | None = None
    error: str | None = None
    size_bytes: int | None = None


@dataclass(slots=True)
class PlaylistDownloadResult:
    playlist: PlaylistInfo
    results: list[SongDownloadResult]

    @property
    def succeeded(self) -> int:
        return sum(1 for r in self.results if r.status in {"downloaded", "skipped", "dry-run"})


@dataclass(slots=True)
class ChartDownloadResult:
    chart: ChartInfo
    results: list[SongDownloadResult]

    @property
    def succeeded(self) -> int:
        return sum(1 for r in self.results if r.status in {"downloaded", "skipped", "dry-run"})


class Downloader:
    """Baixa músicas/playlists usando extractor + client injetados."""

    def __init__(self, extractor: NctExtractor, client: object, options: DownloadOptions) -> None:
        self._extractor = extractor
        self._client = client  # NctClient (duck-typed para testes)
        self.options = options.validate()
        fetch_json = getattr(client, "get_json_external", None)
        self._enricher = EnrichmentService(fetch_json) if callable(fetch_json) else None

    # -- API pública -------------------------------------------------------
    def download_url(
        self, raw_url: str
    ) -> SongDownloadResult | PlaylistDownloadResult | ChartDownloadResult:
        normalized = normalize_input(raw_url)
        if normalized.kind == "playlist":
            return self.download_playlist(normalized)
        if normalized.kind == "chart":
            return self.download_chart(normalized)
        return self.download_song(normalized)

    def resolve_song(self, normalized: NormalizedURL) -> tuple[Song, StreamOption]:
        song = self._extractor.get_song(normalized)
        return song, select_stream(song.streams, self.options.quality)

    def download_song(
        self,
        normalized: NormalizedURL,
        *,
        index: int | None = None,
        track_total: int | None = None,
        parent_dir: Path | None = None,
        album_hint: str | None = None,
        album_artist_hint: str = "",
        disc_hint: tuple[int, int] | None = None,
    ) -> SongDownloadResult:
        try:
            song, stream = self.resolve_song(normalized)
            dest = self._destination_for(song, stream, index=index, parent_dir=parent_dir)
        except (NhacCuaTuiError, ValueError) as exc:
            return SongDownloadResult(status="failed", error=str(exc))
        if self.options.dry_run:
            return SongDownloadResult(status="dry-run", path=dest, song=song, stream=stream)
        try:
            try:
                result = self._fetch_stream(stream, dest)
            except ContentUnavailableError:
                # URLs assinadas do CDN expiram: resolve a página de novo
                # uma única vez e tenta com o link recém-emitido.
                fresh_song, fresh_stream = self.resolve_song(normalized)
                if fresh_stream.url == stream.url:
                    raise
                song, stream = fresh_song, fresh_stream
                dest = self._destination_for(song, stream, index=index, parent_dir=parent_dir)
                result = self._fetch_stream(stream, dest)
            result.song = song
            result.stream = stream
            if result.status == "downloaded":
                self._post_process(
                    result.path,
                    song,
                    track_number=index,
                    track_total=track_total,
                    album_hint=album_hint,
                    album_artist_hint=album_artist_hint,
                    disc_hint=disc_hint,
                )  # type: ignore[arg-type]
            elif result.status == "skipped":
                self._save_lyrics(result.path, song)  # type: ignore[arg-type]
            return result
        except NhacCuaTuiError as exc:
            return SongDownloadResult(
                status="failed", path=dest, song=song, stream=stream, error=str(exc)
            )

    def download_playlist(self, normalized: NormalizedURL) -> PlaylistDownloadResult:
        playlist = self._extractor.get_playlist(normalized)
        parent = self._collection_dir(playlist.title or playlist.key)
        # Hints de coleção só para ÁLBUMS (urls /album/): TALB = título do
        # álbum, album-artist = artista declarado do álbum, disco 1/1.
        # Em playlists, cada faixa mantém o seu álbum/artista próprios.
        is_album = normalized.source_segment == "album"
        results = self._download_refs(
            playlist.songs,
            parent,
            album_hint=playlist.title if is_album else None,
            album_artist_hint=playlist.artist if is_album else "",
            disc_hint=(1, 1) if is_album else None,
        )
        return PlaylistDownloadResult(playlist=playlist, results=results)

    def download_chart(self, normalized: NormalizedURL) -> ChartDownloadResult:
        chart = self._extractor.get_chart(normalized)
        parent = self._collection_dir(chart.title or chart.chart_id)
        results = self._download_refs(chart.songs, parent)
        return ChartDownloadResult(chart=chart, results=results)

    def _collection_dir(self, title: str) -> Path:
        if self.options.playlist_subdir:
            return self.options.output_dir / sanitize_filename(title)
        return self.options.output_dir

    def _download_refs(
        self,
        refs: list[SongRef],
        parent: Path,
        album_hint: str | None = None,
        album_artist_hint: str = "",
        disc_hint: tuple[int, int] | None = None,
    ) -> list[SongDownloadResult]:
        def task(item: tuple[int, SongRef]) -> SongDownloadResult:
            index, ref = item
            ref_normalized = normalize_input(ref.url)
            return self.download_song(
                ref_normalized,
                index=index,
                track_total=len(refs),
                parent_dir=parent,
                album_hint=album_hint,
                album_artist_hint=album_artist_hint,
                disc_hint=disc_hint,
            )

        items = list(enumerate(refs, start=1))
        if self.options.workers > 1 and len(items) > 1:
            with ThreadPoolExecutor(max_workers=self.options.workers) as pool:
                return list(pool.map(task, items))
        results: list[SongDownloadResult] = []
        for position, item in enumerate(items):
            if position > 0 and self.options.delay_seconds > 0:
                time.sleep(self.options.delay_seconds)
            results.append(task(item))
        return results

    # -- caminhos ----------------------------------------------------------
    def _destination_for(
        self,
        song: Song,
        stream: StreamOption,
        *,
        index: int | None,
        parent_dir: Path | None,
    ) -> Path:
        base = parent_dir or self.options.output_dir
        extension = infer_extension(stream.url, default="mp3")
        if extension == "m3u8":
            extension = "mp4" if "video" in song.page_url else "m4a"
        template = self.options.output_template
        if template is None:
            if index is not None:
                template = "{index:02d} - {artist} - {title}"
            elif song.album:
                template = "{artist} - {title}"
            else:
                template = "{artist} - {title}"
        relative = render_output_template(
            template,
            {
                "artist": song.artist or "Artista desconhecido",
                "title": song.title or song.key,
                "album": song.album or "",
                "key": song.key,
                "index": index if index is not None else "",
            },
        )
        # Não usar with_suffix: ele substitui tudo após o último ponto do
        # nome (ex.: "feat. Leila" apagaria o resto do título). Anexar a
        # extensão, removendo uma já presente no template.
        dest = base / relative
        name = dest.name
        for known in ("mp3", "m4a", "aac", "ogg", "opus", "flac", "wav", "mp4", "webm"):
            if name.lower().endswith(f".{known}"):
                name = name[: -(len(known) + 1)]
                break
        dest = dest.with_name(f"{name}.{extension}")
        self._ensure_within(dest, self.options.output_dir)
        return dest

    @staticmethod
    def _ensure_within(dest: Path, base: Path) -> None:
        base_resolved = base.resolve()
        dest_resolved = dest.resolve()
        if dest_resolved != base_resolved and base_resolved not in dest_resolved.parents:
            raise InvalidURLError(f"Destino fora da pasta de saída recusado: {dest}")

    # -- transferência -------------------------------------------------------
    def _fetch_stream(self, stream: StreamOption, dest: Path) -> SongDownloadResult:
        if dest.exists() and dest.stat().st_size > 0 and not self.options.overwrite:
            self._progress("skipped", 0, None, dest)
            return SongDownloadResult(status="skipped", path=dest, size_bytes=dest.stat().st_size)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.suffix.lower() == ".m3u8" or stream.url.split("?", 1)[0].lower().endswith(".m3u8"):
            self._download_hls(stream.url, dest)
        else:
            self._download_direct(stream.url, dest)
        size = dest.stat().st_size if dest.exists() else 0
        return SongDownloadResult(status="downloaded", path=dest, size_bytes=size)

    def _download_direct(self, url: str, dest: Path) -> None:
        if not is_allowed_media_url(url):
            raise InvalidURLError("URL de stream fora do CDN do NhacCuaTui recusada.")
        part = dest.with_suffix(dest.suffix + ".part")
        last_exc: Exception | None = None
        for attempt in range(self.options.retries + 1):
            resume_from = part.stat().st_size if part.exists() else 0
            headers = {"Range": f"bytes={resume_from}-"} if resume_from > 0 else {}
            try:
                with self._client.stream(url, headers=headers) as response:  # type: ignore[attr-defined]
                    if response.status_code in {401, 403}:
                        raise ContentUnavailableError(
                            "O servidor recusou o download do áudio (401/403). "
                            "O link pode ter expirado ou o conteúdo exige a sua conta VIP."
                        )
                    if response.status_code == 404:
                        raise DownloadError(
                            "Stream não encontrado (404). O link expirou; rode de novo."
                        )
                    if response.status_code == 416 and resume_from > 0:
                        self._progress("done", resume_from, resume_from, dest)
                        part.replace(dest)
                        return
                    if response.status_code in {200, 206}:
                        content_type = response.headers.get("content-type", "")
                        if content_type.lower().startswith("text/html"):
                            raise ContentUnavailableError(
                                "O servidor retornou uma página HTML em vez do áudio "
                                "(link expirado ou bloqueio). Rode o comando de novo."
                            )
                        append = response.status_code == 206 and resume_from > 0
                        downloaded = resume_from if append else 0
                        length = response.headers.get("content-length")
                        content_len = int(length) if length and length.isdigit() else None
                        total = (
                            (downloaded + content_len)
                            if (append and content_len is not None)
                            else content_len
                        )
                        self._progress("start", downloaded, total, dest)
                        mode = "ab" if append else "wb"
                        with part.open(mode) as handle:
                            for chunk in response.iter_bytes(_CHUNK_SIZE):
                                if not chunk:
                                    continue
                                handle.write(chunk)
                                downloaded += len(chunk)
                                self._progress("progress", downloaded, total, dest)
                        if total is not None and downloaded != total:
                            raise DownloadError(
                                f"Download incompleto: {downloaded} de {total} bytes. "
                                "O arquivo .part foi mantido para retomada."
                            )
                        self._progress("done", downloaded, total, dest)
                        part.replace(dest)
                        return
                    if response.status_code == 429 or response.status_code >= 500:
                        last_exc = DownloadError(f"HTTP {response.status_code} ao baixar o áudio.")
                        if attempt < self.options.retries:
                            time.sleep(0.5 * (2**attempt))
                            continue
                        raise last_exc
                    raise DownloadError(f"HTTP {response.status_code} ao baixar o áudio.")
            except (ContentUnavailableError, InvalidURLError):
                raise
            except (httpx.HTTPError, DownloadError, OSError) as exc:
                last_exc = exc
                if attempt < self.options.retries:
                    time.sleep(0.5 * (2**attempt))
                    continue
                if isinstance(exc, DownloadError):
                    raise
                raise DownloadError(f"Falha de rede no download: {exc}") from exc
        raise DownloadError(f"Falha no download após tentativas: {last_exc}")  # pragma: no cover

    def _download_hls(self, url: str, dest: Path) -> None:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise HlsError(
                "Este conteúdo é HLS (.m3u8) e requer ffmpeg instalado no PATH "
                "(ex.: sudo apt install ffmpeg). Instale e rode novamente."
            )
        if not is_allowed_media_url(url):
            raise InvalidURLError("URL HLS fora do CDN do NhacCuaTui recusada.")
        self._progress("start", 0, None, dest)
        tmp = dest.with_suffix(dest.suffix + ".tmp")
        command = [ffmpeg, "-y", "-i", url, "-c", "copy", str(tmp)]
        try:
            completed = subprocess.run(
                command, check=False, capture_output=True, text=True, timeout=3600
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise HlsError(f"Falha ao executar o ffmpeg para o stream HLS: {exc}") from exc
        if completed.returncode != 0 or not tmp.exists() or tmp.stat().st_size == 0:
            tmp.unlink(missing_ok=True)
            raise HlsError(
                "O ffmpeg falhou ao converter o stream HLS. "
                "Verifique sua conexão e tente novamente."
            )
        tmp.replace(dest)
        self._progress("done", dest.stat().st_size, None, dest)

    # -- pós-processamento ----------------------------------------------------
    def _post_process(
        self,
        path: Path | None,
        song: Song,
        *,
        track_number: int | None = None,
        track_total: int | None = None,
        album_hint: str | None = None,
        album_artist_hint: str = "",
        disc_hint: tuple[int, int] | None = None,
    ) -> None:
        if path is None:
            return
        effective = song
        if self.options.enrich and self._enricher is not None:
            try:
                effective = self._enricher.enrich(song)
            except Exception:
                effective = song
        if album_hint and not effective.album:
            from dataclasses import replace as _replace

            effective = _replace(effective, album=album_hint)
        if album_artist_hint and not effective.album_artist:
            from dataclasses import replace as _replace

            effective = _replace(effective, album_artist=album_artist_hint)
        if disc_hint and effective.disc_number is None:
            from dataclasses import replace as _replace

            effective = _replace(effective, disc_number=disc_hint[0], total_discs=disc_hint[1])
        self._save_lyrics(path, effective)
        if self.options.embed_metadata:
            cover_bytes = self._fetch_cover(effective.cover_url)
            embed_metadata(
                path,
                effective,
                cover_bytes=cover_bytes,
                track_number=track_number,
                total_tracks=track_total,
                disc_number=effective.disc_number,
                total_discs=effective.total_discs,
            )

    def _fetch_cover(self, cover_url: str | None) -> bytes | None:
        """Baixa a capa; se a variante _1000 falhar, tenta a _300."""
        if not cover_url:
            return None
        candidates = [cover_url]
        thumb = thumbnail_url(cover_url)
        if thumb and thumb != cover_url:
            candidates.append(thumb)
        for candidate in candidates:
            try:
                return self._client.get_bytes(candidate)  # type: ignore[attr-defined]
            except Exception:
                continue
        return None

    def _save_lyrics(self, path: Path | None, song: Song) -> None:
        if not self.options.download_lyrics or path is None or not song.lyrics:
            return
        lyrics_path = path.with_name(path.stem + ".lyrics.txt")
        if lyrics_path.exists() and not self.options.overwrite:
            return
        lyrics_path.write_text(song.lyrics, encoding="utf-8")

    def _progress(self, event: str, downloaded: int, total: int | None, path: Path) -> None:
        if self.options.progress_callback is not None:
            self.options.progress_callback(event, downloaded, total, path)


def download_url(
    raw_url: str,
    *,
    output_dir: Path | str | None = None,
    quality: str | None = None,
    settings: Settings | None = None,
    transport: httpx.BaseTransport | None = None,
    **options: object,
) -> SongDownloadResult | PlaylistDownloadResult | ChartDownloadResult:
    """Atalho de biblioteca: baixa uma URL sem montar a CLI."""
    resolved_settings = settings or Settings.from_env()
    if output_dir is not None:
        resolved_settings.output_dir = Path(output_dir)
    if quality is not None:
        resolved_settings.quality = quality.lower()
    from .client import NctClient  # import local evita ciclo em tempo de import

    with NctClient(resolved_settings, transport=transport) as client:
        extractor = NctExtractor(client)
        downloader = Downloader(
            extractor,
            client,
            DownloadOptions(
                output_dir=resolved_settings.output_dir,
                quality=resolved_settings.quality,
                **options,  # type: ignore[arg-type]
            ),
        )
        return downloader.download_url(raw_url)


__all__ = [
    "DownloadOptions",
    "SongDownloadResult",
    "PlaylistDownloadResult",
    "ChartDownloadResult",
    "Downloader",
    "download_url",
    "canonical_song_url",
]
