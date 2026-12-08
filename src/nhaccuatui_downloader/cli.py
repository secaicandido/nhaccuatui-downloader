"""CLI Typer/Rich do NhacCuaTui Downloader (mensagens em português)."""

from __future__ import annotations

import json
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

import typer
from rich.console import Console
from rich.progress import (
    BarColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)
from rich.table import Table

from . import __version__
from .client import NctClient
from .config import Settings
from .downloader import Downloader, DownloadOptions, PlaylistDownloadResult, SongDownloadResult
from .exceptions import NhacCuaTuiError
from .extractor import NctExtractor
from .models import Song
from .urls import normalize_input
from .utils import format_duration

app = typer.Typer(
    name="nhaccuatui-downloader",
    help="Baixa músicas, vídeos e playlists do NhacCuaTui (apenas conteúdo "
    "publicamente acessível ou autorizado na sua conta; sem contornar VIP).",
    add_completion=False,
    rich_markup_mode="rich",
)
console = Console()
err_console = Console(stderr=True)
_QUALITIES = {"best", "auto", "128", "320", "lossless"}


@app.callback(invoke_without_command=True)
def _main(
    ctx: typer.Context,
    version: bool = typer.Option(False, "--version", help="Mostra a versão e sai."),
) -> None:
    if version:
        typer.echo(f"nhaccuatui-downloader {__version__}")
        raise typer.Exit(0)
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())
        raise typer.Exit(2)


def _build_client(settings: Settings) -> NctClient:
    """Fábrica de cliente (ponto de injeção usado nos testes)."""
    return NctClient(settings)


def _settings_with(
    *,
    output: Path | None = None,
    quality: str | None = None,
    workers: int | None = None,
) -> Settings:
    settings = Settings.from_env()
    if output is not None:
        settings.output_dir = output.expanduser()
    if quality is not None:
        if quality.lower() not in _QUALITIES:
            err_console.print(
                f"[red]✗ Qualidade inválida: {quality!r}. Use best, 128, 320 ou lossless.[/red]"
            )
            raise typer.Exit(2)
        settings.quality = quality.lower()
    if workers is not None:
        settings.workers = workers
    return settings.validate()


def _format_bytes(size: int | None) -> str:
    if size is None:
        return "--"
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.1f} GB"  # pragma: no cover


def _redact_url(url: str) -> str:
    parts = urlsplit(url)
    name = Path(parts.path).name or parts.path
    return f"{parts.netloc}/{name} ?…"


class _Reporter:
    """Progresso Rich (stderr) alimentado pelos eventos do Downloader."""

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled
        self._progress: Progress | None = None
        self._tasks: dict[str, object] = {}
        self._lock = Lock()

    def __enter__(self) -> _Reporter:
        if self.enabled:
            self._progress = Progress(
                SpinnerColumn(),
                TextColumn("[progress.description]{task.description}"),
                BarColumn(),
                TaskProgressColumn(),
                TransferSpeedColumn(),
                TimeRemainingColumn(),
                console=err_console,
                transient=True,
            )
            self._progress.__enter__()
        return self

    def __exit__(self, *exc: object) -> None:
        if self._progress is not None:
            self._progress.__exit__(*exc)

    def callback(self, event: str, downloaded: int, total: int | None, path: Path) -> None:
        if not self.enabled or self._progress is None:
            return
        key = str(path)
        with self._lock:
            if event == "start":
                if key not in self._tasks:
                    self._tasks[key] = self._progress.add_task(
                        path.name, total=total if total else None, completed=downloaded
                    )
                else:
                    self._progress.update(self._tasks[key], total=total, completed=downloaded)  # type: ignore[arg-type]
            elif event == "progress" and key in self._tasks:
                self._progress.update(self._tasks[key], completed=downloaded)  # type: ignore[arg-type]
            elif event in {"done", "skipped"} and key in self._tasks:
                self._progress.remove_task(self._tasks.pop(key))  # type: ignore[arg-type]


def _print_result(result: SongDownloadResult, *, quiet: bool) -> bool:
    """Imprime uma linha de resultado; retorna True se não falhou."""
    if result.status == "failed":
        label = (
            result.song.title
            if result.song and result.song.title
            else (str(result.path) if result.path else "item")
        )
        err_console.print(f"[red]✗ {label}: {result.error}[/red]")
        return False
    if quiet:
        return True
    if result.status == "downloaded":
        console.print(
            f"[green]✓[/green] {result.path} [dim]({_format_bytes(result.size_bytes)})[/dim]"
        )
    elif result.status == "skipped":
        console.print(f"[yellow]↷ já existe:[/yellow] {result.path}")
    elif result.status == "dry-run":
        console.print(f"[cyan]🔍 dry-run:[/cyan] {result.path} [dim](nada foi baixado)[/dim]")
    return True


def _run_download(
    urls: list[str],
    *,
    output: Path | None,
    quality: str | None,
    overwrite: bool,
    embed_metadata_flag: bool,
    lyrics: bool,
    template: str | None,
    workers: int,
    dry_run: bool,
    quiet: bool,
    no_progress: bool,
) -> int:
    settings = _settings_with(output=output, quality=quality, workers=workers)
    failures = 0
    reporter = _Reporter(enabled=not quiet and not no_progress)
    with _build_client(settings) as client:
        extractor = NctExtractor(client)
        options = DownloadOptions(
            output_dir=settings.output_dir,
            quality=settings.quality,
            overwrite=overwrite,
            embed_metadata=embed_metadata_flag,
            download_lyrics=lyrics,
            output_template=template,
            workers=workers,
            dry_run=dry_run,
            retries=settings.retries,
            progress_callback=reporter.callback if reporter.enabled else None,
        )
        with reporter:
            for url in urls:
                try:
                    result = Downloader(extractor, client, options).download_url(url)
                except (NhacCuaTuiError, ValueError) as exc:
                    err_console.print(f"[red]✗ {url}: {exc}[/red]")
                    failures += 1
                    continue
                if isinstance(result, PlaylistDownloadResult):
                    if not quiet:
                        console.print(
                            f"[bold]{result.playlist.title}[/bold] "
                            f"[dim]({len(result.playlist.songs)} músicas)[/dim]"
                        )
                    for item in result.results:
                        failures += 0 if _print_result(item, quiet=quiet) else 1
                else:
                    failures += 0 if _print_result(result, quiet=quiet) else 1
    if failures and not quiet:
        err_console.print(f"[red]Concluído com {failures} falha(s).[/red]")
    return 1 if failures else 0


def _read_url_file(path: Path) -> list[str]:
    urls: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if text and not text.startswith("#"):
            urls.append(text)
    return urls


@app.command(help="Baixa uma música, vídeo ou playlist (URL do NhacCuaTui).")
def download(
    urls: list[str] | None = typer.Argument(
        None, help="URL(s) do NhacCuaTui ou chave (opcional com --from-file)."
    ),
    output: Path | None = typer.Option(None, "--output", "-o", help="Pasta de saída."),
    quality: str | None = typer.Option(
        None, "--quality", "-q", help="best (padrão), 128, 320 ou lossless."
    ),
    overwrite: bool = typer.Option(
        False, "--overwrite", help="Substitui arquivos existentes (e retoma .part)."
    ),
    embed_metadata_flag: bool = typer.Option(
        False, "--embed-metadata", help="Embute título/artista/álbum/capa no MP3 (ID3)."
    ),
    lyrics: bool = typer.Option(
        False, "--lyrics", help="Salva a letra em arquivo .lyrics.txt ao lado do áudio."
    ),
    template: str | None = typer.Option(
        None,
        "--template",
        "-t",
        help="Template do nome: {artist} {title} {album} {key} {index:02d}.",
    ),
    workers: int = typer.Option(
        1, "--workers", "-j", min=1, max=16, help="Downloads paralelos em playlists."
    ),
    from_file: Path | None = typer.Option(
        None, "--from-file", help="Arquivo texto com uma URL por linha (# comenta)."
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Só resolve metadados e mostra o destino; não baixa."
    ),
    quiet: bool = typer.Option(
        False, "--quiet", help="Silencioso (apenas erros). Bom para scripts."
    ),
    no_progress: bool = typer.Option(False, "--no-progress", help="Desliga a barra de progresso."),
) -> None:
    all_urls = list(urls or [])
    if from_file is not None:
        if not from_file.is_file():
            err_console.print(f"[red]✗ Arquivo não encontrado: {from_file}[/red]")
            raise typer.Exit(2)
        all_urls.extend(_read_url_file(from_file))
    if not all_urls:
        err_console.print("[red]✗ Nenhuma URL informada.[/red]")
        raise typer.Exit(2)
    code = _run_download(
        all_urls,
        output=output,
        quality=quality,
        overwrite=overwrite,
        embed_metadata_flag=embed_metadata_flag,
        lyrics=lyrics,
        template=template,
        workers=workers,
        dry_run=dry_run,
        quiet=quiet,
        no_progress=no_progress,
    )
    raise typer.Exit(code)


@app.command(help="Baixa uma playlist/álbum para uma subpasta com o título dela.")
def playlist(
    url: str = typer.Argument(..., help="URL da playlist/álbum."),
    output: Path | None = typer.Option(None, "--output", "-o", help="Pasta de saída."),
    quality: str | None = typer.Option(
        None, "--quality", "-q", help="best (padrão), 128, 320 ou lossless."
    ),
    overwrite: bool = typer.Option(False, "--overwrite", help="Substitui arquivos existentes."),
    lyrics: bool = typer.Option(False, "--lyrics", help="Salva as letras ao lado do áudio."),
    workers: int = typer.Option(1, "--workers", "-j", min=1, max=16, help="Downloads paralelos."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Só lista o que seria baixado."),
    quiet: bool = typer.Option(False, "--quiet", help="Silencioso (apenas erros)."),
    no_progress: bool = typer.Option(False, "--no-progress", help="Desliga a barra de progresso."),
) -> None:
    code = _run_download(
        [url],
        output=output,
        quality=quality,
        overwrite=overwrite,
        embed_metadata_flag=False,
        lyrics=lyrics,
        template=None,
        workers=workers,
        dry_run=dry_run,
        quiet=quiet,
        no_progress=no_progress,
    )
    raise typer.Exit(code)


@app.command(help="Mostra metadados e qualidades disponíveis, sem baixar nada.")
def info(
    url: str = typer.Argument(..., help="URL do NhacCuaTui ou chave da música."),
    as_json: bool = typer.Option(
        False, "--json", help="Saída JSON (inclui URLs assinadas, de curta duração)."
    ),
    show_url: bool = typer.Option(
        False, "--show-url", help="Mostra as URLs completas das qualidades."
    ),
) -> None:
    normalized = normalize_input(url)
    settings = _settings_with()
    try:
        with _build_client(settings) as client:
            extractor = NctExtractor(client)
            if normalized.kind == "playlist":
                playlist_info = extractor.get_playlist(normalized)
                if as_json:
                    typer.echo(
                        json.dumps(
                            {
                                "type": "playlist",
                                "key": playlist_info.key,
                                "title": playlist_info.title,
                                "url": playlist_info.url,
                                "songs": [
                                    {
                                        "key": s.key,
                                        "title": s.title,
                                        "artist": s.artist,
                                        "url": s.url,
                                    }
                                    for s in playlist_info.songs
                                ],
                            },
                            ensure_ascii=False,
                            indent=2,
                        )
                    )
                    return
                table = Table(title=playlist_info.title, show_lines=False)
                table.add_column("#", justify="right")
                table.add_column("Música")
                table.add_column("Artista")
                for i, ref in enumerate(playlist_info.songs, start=1):
                    table.add_row(str(i), ref.title or ref.key, ref.artist or "")
                console.print(table)
                console.print(
                    f"[dim]{len(playlist_info.songs)} música(s) — {playlist_info.url}[/dim]"
                )
                return

            song_info: Song = extractor.get_song(normalized)
            if as_json:
                typer.echo(
                    json.dumps(
                        {
                            "type": normalized.kind,
                            "key": song_info.key,
                            "title": song_info.title,
                            "artist": song_info.artist,
                            "album": song_info.album,
                            "duration_seconds": song_info.duration_seconds,
                            "genre": song_info.genre,
                            "release_date": song_info.release_date,
                            "cover_url": song_info.cover_url,
                            "page_url": song_info.page_url,
                            "extraction_source": song_info.extraction_source,
                            "streams": [
                                {
                                    "quality": s.quality,
                                    "only_vip": s.only_vip,
                                    "file_size": s.file_size,
                                    "url": s.url,
                                }
                                for s in song_info.streams
                            ],
                        },
                        ensure_ascii=False,
                        indent=2,
                    )
                )
                return
            table = Table(title=f"{song_info.title} — {song_info.artist}".strip(" —"))
            table.add_column("Campo")
            table.add_column("Valor")
            rows = [
                ("Chave", song_info.key),
                ("Artista", song_info.artist or "--"),
                ("Álbum", song_info.album or "--"),
                ("Duração", format_duration(song_info.duration_seconds)),
                ("Gênero", song_info.genre or "--"),
                ("Lançamento", song_info.release_date or "--"),
                ("Fonte da extração", song_info.extraction_source or "--"),
                ("URL", song_info.page_url),
            ]
            for label, value in rows:
                table.add_row(label, str(value))
            console.print(table)
            if song_info.streams:
                streams_table = Table(title="Qualidades disponíveis")
                streams_table.add_column("Qualidade")
                streams_table.add_column("VIP")
                streams_table.add_column("Tamanho")
                streams_table.add_column("Stream")
                for stream in song_info.streams:
                    streams_table.add_row(
                        stream.quality,
                        "sim" if stream.only_vip else "não",
                        _format_bytes(stream.file_size),
                        stream.url if show_url else _redact_url(stream.url),
                    )
                console.print(streams_table)
            else:
                err_console.print(
                    "[yellow]Nenhum stream público encontrado para esta página.[/yellow]"
                )
    except NhacCuaTuiError as exc:
        err_console.print(f"[red]✗ {exc}[/red]")
        raise typer.Exit(1) from exc


@app.command(help="Busca músicas no NhacCuaTui e lista título/artista/duração.")
def search(
    query: list[str] = typer.Argument(..., help="Texto da busca (pode ter espaços)."),
    limit: int = typer.Option(10, "--limit", "-n", min=1, max=50, help="Máximo de resultados."),
    as_json: bool = typer.Option(False, "--json", help="Saída JSON."),
) -> None:
    text = " ".join(query).strip()
    if not text:
        err_console.print("[red]✗ Consulta vazia.[/red]")
        raise typer.Exit(2)
    settings = _settings_with()
    try:
        with _build_client(settings) as client:
            results = NctExtractor(client).search(text, limit=limit)
    except NhacCuaTuiError as exc:
        err_console.print(f"[red]✗ {exc}[/red]")
        raise typer.Exit(1) from exc
    if as_json:
        typer.echo(
            json.dumps(
                [
                    {
                        "key": r.key,
                        "title": r.title,
                        "artist": r.artist,
                        "duration_seconds": r.duration_seconds,
                        "url": r.url,
                    }
                    for r in results
                ],
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    table = Table(title=f"Busca: {text}")
    table.add_column("#", justify="right")
    table.add_column("Música")
    table.add_column("Artista")
    table.add_column("Duração")
    table.add_column("URL")
    for i, result in enumerate(results, start=1):
        table.add_row(
            str(i),
            result.title,
            result.artist or "--",
            format_duration(result.duration_seconds),
            result.url,
        )
    console.print(table)


def main() -> None:
    app()


if __name__ == "__main__":  # pragma: no cover
    main()
