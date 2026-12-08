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
    """Metadados completos de uma música/vídeo, com streams disponíveis.

    Campos além dos básicos do NCT (composer, ISRC, bpm, posição no álbum…)
    são preenchidos pelo enriquecimento opcional (Deezer/iTunes/MusicBrainz/
    LRCLIB), sempre sem sobrescrever o que o NCT já forneceu.
    """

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
    artists: list[str] = field(default_factory=list)
    album_artist: str = ""
    composer: str = ""
    publisher: str = ""
    label: str = ""
    copyright: str = ""
    original_date: str | None = None
    track_number: int | None = None
    total_tracks: int | None = None
    disc_number: int | None = None
    total_discs: int | None = None
    isrc: str | None = None
    bpm: int | None = None
    explicit: bool | None = None
    language: str | None = None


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
    artist: str = ""  # artista(s) da coleção (álbum), quando declarado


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
    image_url: str | None = None  # thumbnail (_300) para listagens UI


@dataclass(slots=True)
class SearchArtistResult:
    name: str
    key: str = ""
    image_url: str | None = None
    total_songs: int | None = None


@dataclass(slots=True)
class SearchCollectionResult:
    """Álbum ou playlist encontrado na pesquisa da plataforma."""

    kind: str  # "album" | "playlist"
    key: str
    title: str
    url: str
    artist: str = ""
    image_url: str | None = None
    total_songs: int | None = None


@dataclass(slots=True)
class SearchOutcome:
    """Resultado tipado de uma pesquisa (faixas + álbuns + playlists)."""

    songs: list[SearchResult] = field(default_factory=list)
    albums: list[SearchCollectionResult] = field(default_factory=list)
    playlists: list[SearchCollectionResult] = field(default_factory=list)
    artists: list[SearchArtistResult] = field(default_factory=list)
