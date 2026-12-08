"""Exportação de links estilo nct.phanmem.me: listar, copiar e TXT para IDM.

Fluxo (o mesmo da ferramenta web de referência, executado localmente e sem
usar o backend dela): resolve a lista de músicas, escolhe a qualidade por
faixa (com fallback para a melhor não-VIP quando a pedida não existe) e
formata o resultado para copiar para a área de transferência ou importar
no IDM (Internet Download Manager) a partir de um arquivo de texto.
"""

from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Protocol

from .exceptions import NhacCuaTuiError
from .extractor import select_stream
from .models import SongRef, StreamOption
from .urls import NormalizedURL, canonical_song_url, normalize_input
from .utils import sanitize_filename, thumbnail_url

QUALITY_LABELS = {
    "128": "128 kbps",
    "320": "320 kbps",
    "lossless": "Lossless (FLAC)",
    "best": "Melhor disponível (não-VIP)",
    "auto": "Melhor disponível (não-VIP)",
}
_PLACEHOLDER = "(sem link para esta qualidade)"
_SEPARATOR = "=" * 70


class _ExtractorProtocol(Protocol):
    def get_song(self, normalized: NormalizedURL): ...
    def get_playlist(self, normalized: NormalizedURL): ...
    def get_chart(self, normalized: NormalizedURL): ...


@dataclass(slots=True)
class ListingEntry:
    index: int
    title: str
    artist: str = ""
    duration_seconds: int | None = None
    quality: str | None = None
    url: str | None = None
    file_size: int | None = None
    image_url: str | None = None  # thumbnail (_300) da capa da faixa
    error: str | None = None

    @property
    def available(self) -> bool:
        return bool(self.url)


@dataclass(slots=True)
class Listing:
    title: str
    url: str
    quality: str
    entries: list[ListingEntry] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.entries)

    @property
    def available_count(self) -> int:
        return sum(1 for entry in self.entries if entry.available)

    @property
    def skipped_count(self) -> int:
        return self.total - self.available_count


def _choose_stream(streams: list[StreamOption], quality: str) -> StreamOption:
    """Qualidade pedida; se indisponível/VIP, melhor não-VIP (como na web)."""
    try:
        return select_stream(streams, quality)
    except NhacCuaTuiError:
        return select_stream(streams, "best")


def resolve_listing(
    extractor: _ExtractorProtocol,
    normalized: NormalizedURL,
    quality: str = "best",
) -> Listing:
    """Resolve música/playlist/chart em entradas com URL na qualidade escolhida."""
    refs: list[SongRef]
    title = ""
    if normalized.kind == "playlist":
        collection = extractor.get_playlist(normalized)
        refs, title = collection.songs, collection.title
    elif normalized.kind == "chart":
        chart = extractor.get_chart(normalized)
        refs, title = chart.songs, chart.title
    else:
        refs = [SongRef(key=normalized.key, url=normalized.url)]

    entries: list[ListingEntry] = []
    for index, ref in enumerate(refs, start=1):
        entry_title = ref.title or ref.key
        entry_artist = ref.artist or ""
        try:
            song = extractor.get_song(normalize_input(ref.url))
        except NhacCuaTuiError as exc:
            entries.append(
                ListingEntry(
                    index=index,
                    title=entry_title,
                    artist=entry_artist,
                    duration_seconds=ref.duration_seconds,
                    error=str(exc),
                )
            )
            continue
        title = title or song.title
        try:
            stream = _choose_stream(song.streams, quality)
        except NhacCuaTuiError as exc:
            entries.append(
                ListingEntry(
                    index=index,
                    title=song.title or entry_title,
                    artist=song.artist or entry_artist,
                    duration_seconds=(
                        song.duration_seconds
                        if song.duration_seconds is not None
                        else ref.duration_seconds
                    ),
                    error=str(exc),
                )
            )
            continue
        entries.append(
            ListingEntry(
                index=index,
                title=song.title or entry_title,
                artist=song.artist or entry_artist,
                duration_seconds=(
                    song.duration_seconds
                    if song.duration_seconds is not None
                    else ref.duration_seconds
                ),
                quality=stream.quality,
                url=stream.url,
                file_size=stream.file_size,
                image_url=thumbnail_url(song.cover_url),
            )
        )
    return Listing(
        title=title or normalized.key,
        url=normalized.url if normalized.kind != "song" else canonical_song_url(normalized.key),
        quality=quality.lower(),
        entries=entries,
    )


def slugify(text: str) -> str:
    """Slug ASCII para nomes de arquivo (sem acentos, só [a-z0-9-])."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    ascii_text = decomposed.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    return slug[:60].strip("-") or "nct"


def _entry_heading(entry: ListingEntry) -> str:
    if entry.artist:
        return f"{entry.index}. {entry.title} - {entry.artist}"
    return f"{entry.index}. {entry.title}"


def format_copy_text(listing: Listing) -> str:
    """Texto para colar no IDM/clipboard: título + URL por faixa."""
    blocks = [f"{_entry_heading(entry)}\n{entry.url or _PLACEHOLDER}" for entry in listing.entries]
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def quality_label(quality: str) -> str:
    return QUALITY_LABELS.get(quality.lower(), quality)


def format_idm_text(listing: Listing, *, generated_at: datetime | None = None) -> str:
    """Arquivo TXT no mesmo espírito do 'Tải file TXT (IDM)' do site de referência."""
    when = generated_at or datetime.now()
    lines = [
        f"Álbum: {listing.title}",
        f"Qualidade: {quality_label(listing.quality)}",
        f"Total: {listing.available_count}/{listing.total} músicas",
        f"Data: {when.strftime('%d/%m/%Y %H:%M')}",
        "",
        _SEPARATOR,
        "",
    ]
    for entry in listing.entries:
        lines.append(_entry_heading(entry))
        lines.append(entry.url or _PLACEHOLDER)
        lines.append("")
    lines += [
        _SEPARATOR,
        "",
        "Como usar com o IDM:",
        "1. Abra o IDM",
        "2. Tasks → Import → From Text File",
        "3. Selecione este arquivo",
        "4. O IDM adiciona todos os links; clique em Start para baixar",
        "",
        "Gerado por nhaccuatui-downloader (list --format txt)",
    ]
    return "\n".join(lines) + "\n"


def idm_filename(listing: Listing, *, timestamp: int | None = None) -> str:
    """Nome no padrão do site: nct-<album>-<qualidade>-<timestamp>.txt"""
    stamp = int(time.time()) if timestamp is None else int(timestamp)
    stem = sanitize_filename(f"nct-{slugify(listing.title)}-{listing.quality}-{stamp}")
    return f"{stem}.txt"


def write_idm_file(listing: Listing, output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / idm_filename(listing)
    path.write_text(format_idm_text(listing), encoding="utf-8")
    return path
