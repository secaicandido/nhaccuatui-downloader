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
from .downloader import (
    ChartDownloadResult,
    Downloader,
    DownloadOptions,
    PlaylistDownloadResult,
    SongDownloadResult,
)
from .exceptions import NhacCuaTuiError
from .export import (
    format_copy_text,
    format_idm_text,
    quality_label,
    resolve_listing,
    write_idm_file,
)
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
    delay_seconds: float = 0.0,
    enrich: bool = True,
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
            enrich=enrich,
            download_lyrics=lyrics,
            output_template=template,
            workers=workers,
            dry_run=dry_run,
            retries=settings.retries,
            delay_seconds=delay_seconds,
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
                if isinstance(result, (PlaylistDownloadResult, ChartDownloadResult)):
                    collection = (
                        result.playlist
                        if isinstance(result, PlaylistDownloadResult)
                        else result.chart
                    )
                    if not quiet:
                        console.print(
                            f"[bold]{collection.title}[/bold] "
                            f"[dim]({len(collection.songs)} músicas)[/dim]"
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


@app.command(help="Baixa uma música, vídeo, playlist ou chart (URL do NhacCuaTui).")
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
        True,
        "--embed-metadata/--no-embed-metadata",
        help="Embute todos os metadados no arquivo (padrão: sim).",
    ),
    enrich: bool = typer.Option(
        True,
        "--enrich/--no-enrich",
        help="Completa metadados via Deezer/iTunes/MusicBrainz/LRCLIB (padrão: sim).",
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
    delay: float = typer.Option(
        0.0, "--delay", min=0.0, help="Pausa (segundos) entre faixas em modo sequencial."
    ),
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
        delay_seconds=delay,
        enrich=enrich,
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
    embed_metadata_flag: bool = typer.Option(
        True, "--embed-metadata/--no-embed-metadata", help="Embute metadados (padrão: sim)."
    ),
    enrich: bool = typer.Option(
        True, "--enrich/--no-enrich", help="Enriquece metadados via fontes públicas (padrão: sim)."
    ),
    workers: int = typer.Option(1, "--workers", "-j", min=1, max=16, help="Downloads paralelos."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Só lista o que seria baixado."),
    quiet: bool = typer.Option(False, "--quiet", help="Silencioso (apenas erros)."),
    no_progress: bool = typer.Option(False, "--no-progress", help="Desliga a barra de progresso."),
    delay: float = typer.Option(
        0.0, "--delay", min=0.0, help="Pausa (segundos) entre faixas em modo sequencial."
    ),
) -> None:
    code = _run_download(
        [url],
        output=output,
        quality=quality,
        overwrite=overwrite,
        embed_metadata_flag=embed_metadata_flag,
        lyrics=lyrics,
        template=None,
        workers=workers,
        dry_run=dry_run,
        quiet=quiet,
        no_progress=no_progress,
        delay_seconds=delay,
        enrich=enrich,
    )
    raise typer.Exit(code)


@app.command(help="Baixa um chart (ranking) sequencialmente, com pausa entre faixas.")
def chart(
    url: str = typer.Argument(..., help="URL do chart, ex.: /chart/1-5-d352-2025."),
    output: Path | None = typer.Option(None, "--output", "-o", help="Pasta de saída."),
    quality: str | None = typer.Option(
        None, "--quality", "-q", help="best (padrão), 128, 320 ou lossless."
    ),
    overwrite: bool = typer.Option(False, "--overwrite", help="Substitui arquivos existentes."),
    lyrics: bool = typer.Option(False, "--lyrics", help="Salva as letras ao lado do áudio."),
    embed_metadata_flag: bool = typer.Option(
        True, "--embed-metadata/--no-embed-metadata", help="Embute metadados (padrão: sim)."
    ),
    enrich: bool = typer.Option(
        True, "--enrich/--no-enrich", help="Enriquece metadados via fontes públicas (padrão: sim)."
    ),
    workers: int = typer.Option(1, "--workers", "-j", min=1, max=16, help="Downloads paralelos."),
    delay: float = typer.Option(
        1.0,
        "--delay",
        min=0.0,
        help="Pausa (segundos) entre faixas (padrão: 1s, como na referência web).",
    ),
    dry_run: bool = typer.Option(False, "--dry-run", help="Só lista o que seria baixado."),
    quiet: bool = typer.Option(False, "--quiet", help="Silencioso (apenas erros)."),
    no_progress: bool = typer.Option(False, "--no-progress", help="Desliga a barra de progresso."),
) -> None:
    code = _run_download(
        [url],
        output=output,
        quality=quality,
        overwrite=overwrite,
        embed_metadata_flag=embed_metadata_flag,
        lyrics=lyrics,
        template=None,
        workers=workers,
        dry_run=dry_run,
        quiet=quiet,
        no_progress=no_progress,
        delay_seconds=delay,
        enrich=enrich,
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
    try:
        normalized = normalize_input(url)
    except (NhacCuaTuiError, ValueError) as exc:
        err_console.print(f"[red]✗ {exc}[/red]")
        raise typer.Exit(1) from exc
    settings = _settings_with()
    try:
        with _build_client(settings) as client:
            extractor = NctExtractor(client)
            if normalized.kind in {"playlist", "chart"}:
                if normalized.kind == "chart":
                    collection = extractor.get_chart(normalized)
                    collection_key = collection.chart_id
                else:
                    collection = extractor.get_playlist(normalized)
                    collection_key = collection.key
                if as_json:
                    typer.echo(
                        json.dumps(
                            {
                                "type": normalized.kind,
                                "key": collection_key,
                                "title": collection.title,
                                "url": collection.url,
                                "songs": [
                                    {
                                        "key": s.key,
                                        "title": s.title,
                                        "artist": s.artist,
                                        "duration_seconds": s.duration_seconds,
                                        "url": s.url,
                                    }
                                    for s in collection.songs
                                ],
                            },
                            ensure_ascii=False,
                            indent=2,
                        )
                    )
                    return
                table = Table(title=collection.title, show_lines=False)
                table.add_column("#", justify="right")
                table.add_column("Música")
                table.add_column("Artista")
                table.add_column("Duração")
                for i, ref in enumerate(collection.songs, start=1):
                    table.add_row(
                        str(i),
                        ref.title or ref.key,
                        ref.artist or "",
                        format_duration(ref.duration_seconds),
                    )
                console.print(table)
                console.print(f"[dim]{len(collection.songs)} música(s) — {collection.url}[/dim]")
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


@app.command(
    "list",
    help="Lista música/playlist/chart com links na qualidade escolhida "
    "(tabela, copiar, TXT para IDM ou JSON) — sem baixar os arquivos.",
)
def list_command(
    url: str = typer.Argument(..., help="URL de música, playlist/álbum ou chart."),
    quality: str | None = typer.Option(
        None, "--quality", "-q", help="best (padrão), 128, 320 ou lossless."
    ),
    output_format: str = typer.Option("table", "--format", "-f", help="table | copy | txt | json."),
    output: Path | None = typer.Option(
        None, "--output", "-o", help="Arquivo de saída (copy/txt/json) ou pasta (txt)."
    ),
    output_dir: Path | None = typer.Option(
        None, "--output-dir", help="Pasta do TXT para IDM (padrão: pasta atual)."
    ),
) -> None:
    if output_format not in {"table", "copy", "txt", "json"}:
        err_console.print(
            f"[red]✗ Formato inválido: {output_format!r}. Use table, copy, txt ou json.[/red]"
        )
        raise typer.Exit(2)
    if output_format == "table" and output is not None:
        err_console.print("[red]✗ --output não é aceito com --format table.[/red]")
        raise typer.Exit(2)
    try:
        normalized = normalize_input(url)
    except (NhacCuaTuiError, ValueError) as exc:
        err_console.print(f"[red]✗ {exc}[/red]")
        raise typer.Exit(1) from exc
    settings = _settings_with(quality=quality)
    try:
        with _build_client(settings) as client:
            listing = resolve_listing(NctExtractor(client), normalized, settings.quality)
    except NhacCuaTuiError as exc:
        err_console.print(f"[red]✗ {exc}[/red]")
        raise typer.Exit(1) from exc
    if listing.skipped_count:
        err_console.print(
            f"[yellow]⚠ {listing.skipped_count} item(ns) sem link na qualidade pedida "
            f"(VIP/indisponível) — {listing.available_count}/{listing.total} com link.[/yellow]"
        )
    if output_format == "json":
        payload = json.dumps(
            {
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
                        "error": e.error,
                    }
                    for e in listing.entries
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
        if output is not None:
            _write_text_output(output, payload + "\n")
            console.print(f"[green]✓[/green] JSON salvo em {output}")
        else:
            typer.echo(payload)
        return
    if output_format == "copy":
        text = format_copy_text(listing)
        if output is not None:
            _write_text_output(output, text)
            console.print(f"[green]✓[/green] Links salvos em {output}")
        else:
            typer.echo(text.rstrip("\n"))
        return
    if output_format == "txt":
        if output is not None and output.suffix.lower() == ".txt":
            dest = _write_text_output(output, format_idm_text(listing))
        elif output is not None:
            dest = write_idm_file(listing, output)
        else:
            dest = write_idm_file(listing, output_dir or Path.cwd())
        console.print(
            f"[green]✓[/green] TXT para IDM criado: {dest} "
            f"[dim]({listing.available_count} links — IDM: Tasks → Import → From Text File)[/dim]"
        )
        return
    table = Table(title=f"{listing.title} — {quality_label(listing.quality)}")
    table.add_column("#", justify="right")
    table.add_column("Música")
    table.add_column("Artista")
    table.add_column("Duração")
    table.add_column("Qualidade")
    table.add_column("Tamanho")
    for entry in listing.entries:
        badge = "—"
        if entry.quality:
            badge = "FLAC" if entry.quality.lower().startswith("loss") else f"{entry.quality} kbps"
        table.add_row(
            str(entry.index),
            entry.title,
            entry.artist or "--",
            format_duration(entry.duration_seconds),
            badge,
            _format_bytes(entry.file_size),
        )
    console.print(table)
    console.print(
        f"[dim]{listing.available_count}/{listing.total} links "
        f"({quality_label(listing.quality)}) — {listing.url}[/dim]"
    )


def _write_text_output(path: Path, content: str) -> Path:
    if path.parent and str(path.parent) not in {"", "."}:
        path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


@app.command(help="Busca faixas, álbuns e playlists no NhacCuaTui.")
def search(
    query: list[str] = typer.Argument(..., help="Texto da busca (pode ter espaços)."),
    limit: int = typer.Option(10, "--limit", "-n", min=1, max=50, help="Máximo por tipo."),
    as_json: bool = typer.Option(False, "--json", help="Saída JSON."),
    search_type: str = typer.Option(
        "song", "--type", help="song (padrão), album, playlist ou all."
    ),
) -> None:
    if search_type not in {"song", "album", "playlist", "all"}:
        err_console.print("[red]✗ --type inválido. Use song, album, playlist ou all.[/red]")
        raise typer.Exit(2)
    text = " ".join(query).strip()
    if not text:
        err_console.print("[red]✗ Consulta vazia.[/red]")
        raise typer.Exit(2)
    settings = _settings_with()
    try:
        with _build_client(settings) as client:
            outcome = NctExtractor(client).search_all(text, limit=limit)
    except NhacCuaTuiError as exc:
        err_console.print(f"[red]✗ {exc}[/red]")
        raise typer.Exit(1) from exc
    songs = outcome.songs if search_type in {"song", "all"} else []
    albums = outcome.albums if search_type in {"album", "all"} else []
    playlists = outcome.playlists if search_type in {"playlist", "all"} else []

    def song_dict(r) -> dict:  # type: ignore[no-untyped-def]
        return {
            "key": r.key,
            "title": r.title,
            "artist": r.artist,
            "duration_seconds": r.duration_seconds,
            "url": r.url,
        }

    def collection_dict(c) -> dict:  # type: ignore[no-untyped-def]
        return {
            "kind": c.kind,
            "key": c.key,
            "title": c.title,
            "artist": c.artist,
            "image_url": c.image_url,
            "total_songs": c.total_songs,
            "url": c.url,
        }

    if as_json:
        if search_type == "song":
            typer.echo(json.dumps([song_dict(r) for r in songs], ensure_ascii=False, indent=2))
        else:
            typer.echo(
                json.dumps(
                    {
                        "songs": [song_dict(r) for r in songs],
                        "albums": [collection_dict(c) for c in albums],
                        "playlists": [collection_dict(c) for c in playlists],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
        return
    if search_type == "song":
        table = Table(title=f"Busca: {text}")
        table.add_column("#", justify="right")
        table.add_column("Música")
        table.add_column("Artista")
        table.add_column("Duração")
        table.add_column("URL")
        for i, result in enumerate(songs, start=1):
            table.add_row(
                str(i),
                result.title,
                result.artist or "--",
                format_duration(result.duration_seconds),
                result.url,
            )
        console.print(table)
        return
    if songs:
        table = Table(title=f"🎵 Faixas — {text}")
        table.add_column("#", justify="right")
        table.add_column("Música")
        table.add_column("Artista")
        table.add_column("Duração")
        table.add_column("URL")
        for i, result in enumerate(songs, start=1):
            table.add_row(
                str(i),
                result.title,
                result.artist or "--",
                format_duration(result.duration_seconds),
                result.url,
            )
        console.print(table)
    for label, items in (("📀 Álbuns", albums), ("📂 Playlists", playlists)):
        if not items:
            continue
        table = Table(title=f"{label} — {text}")
        table.add_column("#", justify="right")
        table.add_column("Título")
        table.add_column("Artista")
        table.add_column("Faixas")
        table.add_column("URL")
        for i, item in enumerate(items, start=1):
            table.add_row(
                str(i),
                item.title,
                item.artist or "--",
                str(item.total_songs) if item.total_songs is not None else "--",
                item.url,
            )
        console.print(table)
    if not songs and not albums and not playlists:
        err_console.print(f"[yellow]Sem resultados para “{text}”.[/yellow]")


@app.command(help="Abre a interface web local (browser) para baixar com preview e progresso.")
def web(
    host: str = typer.Option("127.0.0.1", "--host", help="Endereço de escuta (padrão: só local)."),
    port: int = typer.Option(8000, "--port", "-p", min=1, max=65535, help="Porta."),
    no_open: bool = typer.Option(False, "--no-open", help="Não abre o browser automaticamente."),
) -> None:
    import socket
    import threading
    import webbrowser

    import uvicorn

    from .web import create_app

    url = f"http://{host}:{port}"
    console.print(f"[bold]🎵 NhacCuaTui Downloader[/bold] → {url}  [dim](Ctrl+C para parar)[/dim]")
    console.print(
        "[dim]Mantém este terminal aberto enquanto usas a UI — "
        "se o browser mostrar ERR_CONNECTION_REFUSED, o servidor ainda "
        "não arrancou ou este terminal foi fechado.[/dim]"
    )
    # O uvicorn trata o erro de bind internamente (log + exit); verificamos
    # a porta nós mesmos para dar uma mensagem clara em português.
    with socket.socket() as probe:
        # SO_REUSEADDR: sem isto, um TIME_WAIT de um arranque anterior faz
        # a sonda falhar mesmo com a porta livre (falso positivo).
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((host, port))
        except OSError as exc:
            err_console.print(
                f"[red]✗ Não foi possível iniciar o servidor em {url}: {exc}. "
                "A porta pode estar em uso — tenta outra com --port.[/red]"
            )
            raise typer.Exit(1) from exc
    if not no_open:
        # Pequeno atraso para a pagina so abrir quando o servidor ja escuta.
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    try:
        uvicorn.run(create_app(), host=host, port=port, log_level="warning")
    except OSError as exc:
        err_console.print(
            f"[red]✗ Não foi possível iniciar o servidor em {url}: {exc}. "
            "A porta pode estar em uso — tenta outra com --port.[/red]"
        )
        raise typer.Exit(1) from exc


def main() -> None:
    app()


if __name__ == "__main__":  # pragma: no cover
    main()
