"""Modelos de dados (dataclasses) usados pela biblioteca e pela CLI."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_LOSSLESS_WORDS = ("lossless", "flac", "ape", "wav", "alac")


def bitrate_of(label: str | None) -> int:
    """Extrai um ranking numérico de qualidade de um rótulo como ``320kbps``.

    Lossless recebe ranking maior que qualquer bitrate com perdas.
    """
    text = (label or "").strip().lower()
    if any(word in text for word in _LOSSLESS_WORDS):
        return 9999
    match = re.search(r"(\d{2,4})", text)
    return int(match.group(1)) if match else 0


@dataclass(slots=True)
class StreamOption:
    """Uma URL de stream empacotada numa qualidade específica."""

    quality: str
    url: str
    only_vip: bool = False
    file_size: int | None = None
    order: int | None = None

    @property
    def bitrate_kbps(self) -> int:
        return bitrate_of(self.quality)


@dataclass(slots=True)
class Song:
    """Metadados completos de uma música/vídeo, com streams disponíveis."""

    key: str
    title: str
    artist: str = ""
    album: str | None = None
    duration_seconds: int | None = None
    cover_url: str | None = None
    page_url: str = ""
    genre: str | None = None
    release_date: str | None = None
    lyrics: str | None = None
    streams: list[StreamOption] = field(default_factory=list)
    extraction_source: str = ""


@dataclass(slots=True)
class SongRef:
    """Referência leve a uma música dentro de playlist/busca."""

    key: str
    url: str
    title: str | None = None
    artist: str | None = None
    duration_seconds: int | None = None


@dataclass(slots=True)
class PlaylistInfo:
    key: str
    title: str
    url: str
    songs: list[SongRef] = field(default_factory=list)


@dataclass(slots=True)
class ChartInfo:
    """Ranking (chart) resolvido: título e referências às músicas."""

    chart_id: str
    title: str
    url: str
    songs: list[SongRef] = field(default_factory=list)


@dataclass(slots=True)
class SearchResult:
    key: str
    title: str
    url: str
    artist: str | None = None
    duration_seconds: int | None = None
