"""Extração de metadados e streams das páginas do NhacCuaTui.

Estratégias (em ordem):
1. Payload ``__NUXT_DATA__`` descompactado — o objeto da música é
   selecionado pela **chave** (a página contém fila/relacionadas com
   outros streams; pegar a primeira URL seria um erro silencioso).
2. JSON-LD (MusicRecording/AudioObject/VideoObject).
3. Meta tags ``og:audio``/``og:video``/``twitter:player:stream`` e
   elementos ``<audio>``/``<source>``/``<video>``.
4. Varredura textual por URLs de mídia (último recurso).

Nenhuma técnica contorna login, VIP ou CAPTCHA: só são usados streams
que a página pública (ou a sessão do próprio usuário) já expõe.
"""

from __future__ import annotations

import json
import re
from typing import Any, Protocol
from urllib.parse import quote_plus

from bs4 import BeautifulSoup

from .exceptions import (
    ContentNotFoundError,
    ContentUnavailableError,
    ExtractionError,
    NhacCuaTuiError,
)
from .models import (
    ChartInfo,
    PlaylistInfo,
    SearchArtistResult,
    SearchCollectionResult,
    SearchOutcome,
    SearchResult,
    Song,
    SongRef,
    StreamOption,
    bitrate_of,
)
from .nuxt import iter_nodes, parse_nuxt_data
from .urls import NormalizedURL, canonical_song_url, canonical_url, key_from_href
from .utils import parse_iso8601_duration, thumbnail_url

_MEDIA_URL_RE = re.compile(
    r"https?://[^\s\"'<>\\]+?\.(?:mp3|m4a|aac|ogg|opus|flac|mp4|m4v|webm|m3u8)"
    r"(?:\?[^\s\"'<>\\]*)?",
    re.IGNORECASE,
)
_SONG_LIKE_FIELDS = ("streamURL", "qualityDownload", "artistName", "duration", "artistId")


class _TextClient(Protocol):
    def get_text(self, url: str) -> str: ...

    def get_graph_json(self, path: str, params: Any = None) -> Any: ...


def select_stream(streams: list[StreamOption], preference: str = "best") -> StreamOption:
    """Escolhe um stream respeitando a preferência de qualidade.

    ``best`` = maior bitrate disponível **não-VIP**. Se só houver VIP,
    levanta :class:`ContentUnavailableError` orientando sobre a sessão
    do próprio usuário — sem tentar nenhum bypass.
    """
    pref = (preference or "best").strip().lower()
    if pref == "auto":
        pref = "best"
    if not streams:
        raise ExtractionError("Nenhuma qualidade de stream foi encontrada para esta música.")
    if pref != "best":
        wanted = bitrate_of(pref)
        for option in streams:
            if option.quality.strip().lower() == pref:
                return option
            if wanted and option.bitrate_kbps == wanted:
                return option
        available = ", ".join(sorted({o.quality for o in streams}))
        raise ExtractionError(
            f"Qualidade {preference!r} não disponível. Qualidades encontradas: {available}."
        )
    public = [o for o in streams if not o.only_vip]
    if not public:
        raise ContentUnavailableError(
            "Todas as qualidades desta música são VIP. Faça login com a sua "
            "própria conta (variável NCT_COOKIE) apenas para conteúdo que você "
            "tem direito de acessar — este downloader não contorna VIP."
        )
    return max(public, key=lambda o: (o.bitrate_kbps, o.order or 0))


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _str_or_none(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _artist_name(data: dict[str, Any]) -> str:
    direct = _str_or_none(data.get("artistName")) or _str_or_none(data.get("artist"))
    if direct:
        return direct
    for field in ("listArtist", "artist", "artists"):
        value = data.get(field)
        names: list[str] = []
        if isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    name = _str_or_none(item.get("name") or item.get("artistName"))
                    if name:
                        names.append(name)
                elif isinstance(item, str) and item.strip():
                    names.append(item.strip())
        elif isinstance(value, dict):
            name = _str_or_none(value.get("name") or value.get("artistName"))
            if name:
                names.append(name)
        if names:
            return ", ".join(names)
    return ""


def _artists_list(data: dict[str, Any]) -> list[str]:
    """Lista de artistas participantes (campo ``artist`` do NCT ou split do nome)."""
    for field in ("artist", "listArtist", "artists"):
        value = data.get(field)
        names: list[str] = []
        if isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    name = _str_or_none(item.get("name") or item.get("artistName"))
                    if name:
                        names.append(name)
                elif isinstance(item, str) and item.strip():
                    names.append(item.strip())
        elif isinstance(value, dict):
            name = _str_or_none(value.get("name") or value.get("artistName"))
            if name:
                names.append(name)
        if names:
            return names
    direct = _artist_name(data)
    return [part.strip() for part in direct.split(",") if part.strip()] if direct else []


def _album_artist(data: dict[str, Any], artists: list[str]) -> str:
    """Artista do álbum só quando o álbum o declara.

    Nunca derivar do primeiro artista participante: numa coletânea ou
    faixa com features, o artista da faixa NÃO é o artista do álbum.
    Desconhecido fica vazio (e o embed omite TPE2/albumartist).
    """
    album = data.get("album")
    if isinstance(album, dict):
        name = _str_or_none(album.get("artistName") or album.get("artist"))
        if name:
            return name
        album_artists = album.get("artist")
        if isinstance(album_artists, list):
            names = [
                str(item["name"]).strip()
                for item in album_artists
                if isinstance(item, dict) and _str_or_none(item.get("name"))
            ]
            if names:
                return ", ".join(names)
    return ""


def _publisher_name(data: dict[str, Any]) -> str:
    direct = _str_or_none(data.get("publisher") or data.get("label"))
    if direct:
        return direct
    provider = data.get("provider")
    if isinstance(provider, dict):
        return _str_or_none(provider.get("name")) or ""
    return _str_or_none(provider) or ""


def _composer_name(data: dict[str, Any]) -> str:
    lowered = {str(key).lower(): value for key, value in data.items()}
    for field in ("composer", "author", "writer", "lyricist", "sáng tác", "nhạc sĩ"):
        value = _str_or_none(lowered.get(field))
        if value:
            return value
    return ""


def _normalize_release_date(value: Any) -> str | None:
    """Normaliza dateRelease (ms epoch, segundos ou string) para YYYY-MM-DD."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        stamp = float(value) / 1000.0 if float(value) > 1e11 else float(value)
        if stamp < 1e9:
            return None
        from datetime import datetime, timezone

        return datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%d")
    text = _str_or_none(value)
    if not text:
        return None
    if text.isdigit() and len(text) >= 10:
        return _normalize_release_date(int(text))
    match = re.search(r"(\d{4}-\d{2}-\d{2})", text)
    if match:
        return match.group(1)
    return text if re.fullmatch(r"\d{4}", text) else None


def _cover_url(data: dict[str, Any]) -> str | None:
    """Capa em alta: thumbnail _300 vira _1000; senão bgImage (original)."""
    image = _str_or_none(data.get("image") or data.get("imageShare") or data.get("cover"))
    if image:
        if "_300." in image:
            return image.replace("_300.", "_1000.", 1)
        return image
    return _str_or_none(data.get("bgImage"))


def _collection_artist(data: dict[str, Any]) -> str:
    """Artista(s) declarados de uma coleção (álbum/playlist)."""
    direct = _str_or_none(data.get("artistName"))
    if direct:
        return direct
    name = _artist_name(data)
    if name:
        return name
    description = str(data.get("description") or "")
    match = re.match(r"\s*Artist:\s*([^<]+)", description, re.IGNORECASE)
    return re.sub(r"\s+", " ", match.group(1)).strip() if match else ""


def _album_name(data: dict[str, Any]) -> str | None:
    for field in ("albumName", "album_title"):
        name = _str_or_none(data.get(field))
        if name:
            return name
    album = data.get("album")
    if isinstance(album, dict):
        return _str_or_none(album.get("name") or album.get("title"))
    return _str_or_none(album)


def _lyrics_from(data: dict[str, Any]) -> str | None:
    for field in ("LyricDetail", "lyricDetail", "lyrics", "lyric"):
        value = data.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict):
            for key in ("content", "text", "lyrics", "lyric"):
                text = _str_or_none(value.get(key))
                if text:
                    return text
    return None


def _parse_stream_options(data: dict[str, Any]) -> list[StreamOption]:
    file_sizes: dict[str, int] = {}
    qualities = data.get("qualityDownload")
    if isinstance(qualities, list):
        for entry in qualities:
            if not isinstance(entry, dict):
                continue
            size = _as_int(entry.get("fileSize"))
            if size is None:
                continue
            for key_field in ("key", "value", "name", "type"):
                label = entry.get(key_field)
                if isinstance(label, (str, int)):
                    file_sizes[str(label).lower()] = size

    raw_streams: list[Any] = []
    stream_url = data.get("streamURL") or data.get("streamUrl") or data.get("streams")
    if isinstance(stream_url, list):
        raw_streams = stream_url
    elif isinstance(stream_url, (dict, str)):
        raw_streams = [stream_url]

    options: list[StreamOption] = []
    seen_urls: set[str] = set()
    for position, entry in enumerate(raw_streams):
        if isinstance(entry, str):
            url, quality, only_vip, order = entry, "128", False, position
        elif isinstance(entry, dict):
            url = (
                _str_or_none(entry.get("download"))
                or _str_or_none(entry.get("stream"))
                or _str_or_none(entry.get("url"))
                or _str_or_none(entry.get("src"))
            )
            if not url:
                continue
            quality = (
                _str_or_none(entry.get("type"))
                or _str_or_none(entry.get("typeUI"))
                or _str_or_none(entry.get("quality"))
                or _str_or_none(entry.get("key"))
                or "128"
            )
            only_vip = bool(entry.get("onlyVIP") or entry.get("only_vip") or entry.get("vip"))
            order = _as_int(entry.get("order"))
        else:
            continue
        # Nota: o campo "status" das entradas NÃO filtra disponibilidade —
        # na Graph API, 128/320 vêm com status=1 e funcionam; quem valida
        # é o servidor no download (403 → refresh de link).
        if url in seen_urls:
            continue
        seen_urls.add(url)
        options.append(
            StreamOption(
                quality=quality,
                url=url,
                only_vip=only_vip,
                file_size=file_sizes.get(quality.lower()),
                order=order if order is not None else position,
            )
        )
    return options


def _is_song_dict(node: Any) -> bool:
    # Contêineres de coleção (ex.: meta do chart, com "items" de músicas)
    # têm key/name próprios mas não são músicas.
    return (
        isinstance(node, dict)
        and "items" not in node
        and isinstance(node.get("key"), str)
        and isinstance(node.get("name"), str)
        and any(field in node for field in _SONG_LIKE_FIELDS)
    )


def _song_dicts(payload: Any) -> list[dict[str, Any]]:
    return [node for node in iter_nodes(payload) if _is_song_dict(node)]


def _dict_to_song(data: dict[str, Any], page_url: str, source: str) -> Song:
    artists = _artists_list(data)
    explicit_value = data.get("explicit")
    return Song(
        key=str(data.get("key", "")),
        title=str(data.get("name") or data.get("title") or ""),
        artist=_artist_name(data),
        album=_album_name(data),
        duration_seconds=_as_int(data.get("duration")),
        cover_url=_cover_url(data),
        page_url=page_url,
        genre=_str_or_none(data.get("genreName") or data.get("genre")),
        release_date=_normalize_release_date(data.get("dateRelease")),
        lyrics=_lyrics_from(data),
        streams=_parse_stream_options(data),
        extraction_source=source,
        artists=artists,
        album_artist=_album_artist(data, artists),
        composer=_composer_name(data),
        publisher=_publisher_name(data),
        explicit=explicit_value if isinstance(explicit_value, bool) else None,
    )


def _clean_page_title(raw: str) -> tuple[str, str]:
    """'<título> - <artista> - mp3 download | lyric - NhacCuaTui' -> (título, artista)."""
    text = re.sub(r"\s+", " ", raw or "").strip()
    text = re.split(r"\s+-\s+mp3 download", text, flags=re.IGNORECASE)[0]
    text = re.split(r"\|\s*lyric\b", text, flags=re.IGNORECASE)[0].strip()
    text = re.split(r"\|\s*NhacCuaTui\b.*$", text, flags=re.IGNORECASE)[0].strip()
    parts = [p.strip() for p in text.split(" - ") if p.strip()]
    if not parts:
        return "", ""
    title = parts[0]
    artist = parts[1] if len(parts) > 1 else ""
    return title, artist


class NctExtractor:
    """Extrai Song/PlaylistInfo/SearchResult usando um cliente de texto HTTP."""

    def __init__(self, client: _TextClient) -> None:
        self._client = client

    # -- música/vídeo ----------------------------------------------------
    def get_song(self, normalized: NormalizedURL) -> Song:
        html = self._client.get_text(normalized.url)
        soup = BeautifulSoup(html, "html.parser")
        payload = parse_nuxt_data(html)

        song_dicts = _song_dicts(payload) if payload is not None else []
        if self._payload_says_unavailable(payload) and not song_dicts:
            raise ContentNotFoundError("O NhacCuaTui informou que este conteúdo está indisponível.")

        chosen: dict[str, Any] | None = None
        for candidate in song_dicts:
            if str(candidate.get("key")) == normalized.key and _parse_stream_options(candidate):
                chosen = candidate
                break
        if chosen is None:
            for candidate in song_dicts:
                if str(candidate.get("key")) == normalized.key:
                    chosen = candidate
                    break
        if chosen is None:
            for candidate in song_dicts:
                if _parse_stream_options(candidate):
                    chosen = candidate
                    break

        metadata_song: Song | None = None
        if chosen is not None:
            metadata_song = _dict_to_song(chosen, normalized.url, "nuxt-payload")
            if metadata_song.streams:
                return metadata_song

        fallback = self._fallback_song(soup, html, normalized)
        if metadata_song is not None and fallback is not None and fallback.streams:
            metadata_song.streams = fallback.streams
            metadata_song.extraction_source += "+fallback-streams"
            return metadata_song
        if fallback is not None and fallback.streams:
            if metadata_song is not None:
                fallback.lyrics = fallback.lyrics or metadata_song.lyrics
                fallback.cover_url = fallback.cover_url or metadata_song.cover_url
            return fallback
        graph_song = self._graph_song(normalized.key)
        if graph_song is not None and graph_song.streams:
            if metadata_song is not None and metadata_song.lyrics and not graph_song.lyrics:
                graph_song.lyrics = metadata_song.lyrics
            return graph_song
        homepage_song = self._song_from_homepage(normalized.key)
        if homepage_song is not None and homepage_song.streams:
            if metadata_song is not None and metadata_song.lyrics and not homepage_song.lyrics:
                homepage_song.lyrics = metadata_song.lyrics
            return homepage_song
        if metadata_song is not None and metadata_song.title:
            return metadata_song  # metadados ok, mas sem stream (info ainda útil)
        if "Unavailable content" in soup.get_text():
            raise ContentNotFoundError("O NhacCuaTui informou que este conteúdo está indisponível.")
        raise ExtractionError(
            "Não foi possível extrair o stream desta página. O site pode ter "
            "mudado o formato; verifique com 'info --json' e a URL direta."
        )

    def _graph_getter(self):
        getter = getattr(self._client, "get_graph_json", None)
        return getter if callable(getter) else None

    def _graph_collection(
        self, normalized: NormalizedURL
    ) -> tuple[str | None, str, list[SongRef]] | None:
        """Fallback Graph API para playlist/album/chart (mesmos endpoints
        que o site usa: /api/v1/playlist/detail/{key} e /charts/{key})."""
        getter = self._graph_getter()
        if getter is None:
            return None
        if normalized.kind == "chart":
            path = f"/api/v1/playlist/charts/{normalized.key}"
            params: dict[str, Any] = {"pageindex": 1, "pagesize": 100, "key": normalized.key}
        else:
            path = f"/api/v1/playlist/detail/{normalized.key}"
            params = {"pageindex": 1, "pagesize": 1000, "key": normalized.key}
        try:
            data = getter(path, params)
        except NhacCuaTuiError:
            return None
        if not isinstance(data, dict):
            return None
        entries: list[Any] = []
        for field in ("listSong", "listSongs", "songs", "tracks", "items"):
            candidate = data.get(field)
            if isinstance(candidate, list) and candidate:
                entries = candidate
                break
        refs: list[SongRef] = []
        seen: set[str] = set()
        for entry in entries:
            if _is_song_dict(entry) and str(entry["key"]) != normalized.key:
                key = str(entry["key"])
                if key not in seen:
                    seen.add(key)
                    refs.append(
                        SongRef(
                            key=key,
                            url=canonical_song_url(key),
                            title=_str_or_none(entry.get("name")),
                            artist=_artist_name(entry) or None,
                            duration_seconds=_as_int(entry.get("duration")),
                        )
                    )
        if not refs:
            return None
        if normalized.kind == "chart":
            title = _str_or_none(data.get("titleDetail") or data.get("title") or data.get("name"))
        else:
            title = _str_or_none(data.get("name") or data.get("title"))
        return title, _collection_artist(data), refs

    def _graph_song(self, key: str) -> Song | None:
        """GET /api/v1/song/detail/{key} — dict completo com streams."""
        getter = self._graph_getter()
        if getter is None:
            return None
        try:
            data = getter(f"/api/v1/song/detail/{key}", {"key": key})
        except NhacCuaTuiError:
            return None
        if not isinstance(data, dict):
            return None
        nested = data.get("songDetail")
        song_data = nested if isinstance(nested, dict) and _is_song_dict(nested) else data
        if not _is_song_dict(song_data):
            return None
        song = _dict_to_song(song_data, canonical_song_url(key), "graph-api")
        if not song.lyrics:
            # O detalhe Graph não traz LyricDetail; a letra vem do endpoint
            # de letra (parâmetro songKey, como no site).
            try:
                lyric_data = getter("/api/v1/song/lyric/detail", {"songKey": key})
            except NhacCuaTuiError:
                lyric_data = None
            if isinstance(lyric_data, dict):
                content = _str_or_none(lyric_data.get("content"))
                if content:
                    song.lyrics = content
        return song

    def _song_from_homepage(self, key: str) -> Song | None:
        """Fallback resiliente: a discovery SSR traz dicts completos (com
        streams) das músicas em tendência. Usado quando a página de detalhe
        vem truncada/indisponível, mas a música está na homepage."""
        try:
            html = self._client.get_text("https://www.nhaccuatui.com/")
        except NhacCuaTuiError:
            return None
        payload = parse_nuxt_data(html)
        if payload is None:
            return None
        for candidate in _song_dicts(payload):
            if str(candidate.get("key")) == key and _parse_stream_options(candidate):
                return _dict_to_song(candidate, canonical_song_url(key), "homepage-payload")
        return None

    # -- playlist/álbum/chart ----------------------------------------------
    def get_playlist(self, normalized: NormalizedURL) -> PlaylistInfo:
        return self._get_collection(normalized)

    def get_chart(self, normalized: NormalizedURL) -> ChartInfo:
        """Resolve um ranking `/chart/<slug>` para referências de músicas.

        O payload SSR da página de chart traz as primeiras posições; como
        no nct.phanmem.me, nem toda colocação é necessariamente acessível
        (VIP/indisponível) — as demais são resolvidas item a item ao baixar
        ou exportar links.
        """
        collection = self._get_collection(normalized)
        return ChartInfo(
            chart_id=normalized.key,
            title=collection.title,
            url=collection.url,
            songs=collection.songs,
        )

    def _get_collection(self, normalized: NormalizedURL) -> PlaylistInfo:
        html = self._client.get_text(normalized.url)
        soup = BeautifulSoup(html, "html.parser")
        payload = parse_nuxt_data(html)

        refs: list[SongRef] = []
        seen: set[str] = set()
        title: str | None = None
        collection_artist = ""

        if payload is not None:
            for node in iter_nodes(payload):
                if not isinstance(node, dict):
                    continue
                for field in ("listSong", "listSongs", "songs", "tracks", "items"):
                    entries = node.get(field)
                    if not isinstance(entries, list):
                        continue
                    if field == "items":
                        # Meta de chart: "name" é a data de atualização;
                        # o título do ranking está em title/titleDetail.
                        playlist_title = _str_or_none(
                            node.get("titleDetail") or node.get("title") or node.get("name")
                        )
                    else:
                        playlist_title = _str_or_none(node.get("name") or node.get("title"))
                    if playlist_title:
                        title = playlist_title
                        collection_artist = collection_artist or _collection_artist(node)
                    for entry in entries:
                        if _is_song_dict(entry):
                            self._append_ref(
                                refs,
                                seen,
                                SongRef(
                                    key=str(entry["key"]),
                                    url=canonical_song_url(str(entry["key"])),
                                    title=_str_or_none(entry.get("name")),
                                    artist=_artist_name(entry) or None,
                                    duration_seconds=_as_int(entry.get("duration")),
                                ),
                            )
                    if refs:
                        break
                if refs:
                    break

        if not refs and payload is not None:
            for entry in _song_dicts(payload):
                key = str(entry["key"])
                self._append_ref(
                    refs,
                    seen,
                    SongRef(
                        key=key,
                        url=canonical_song_url(key),
                        title=_str_or_none(entry.get("name")),
                        artist=_artist_name(entry) or None,
                        duration_seconds=_as_int(entry.get("duration")),
                    ),
                )

        for anchor in soup.find_all("a", href=True):
            key = key_from_href(str(anchor["href"]))
            if key:
                self._append_ref(
                    refs,
                    seen,
                    SongRef(
                        key=key,
                        url=canonical_song_url(key),
                        title=_str_or_none(anchor.get_text()) or None,
                    ),
                )

        # O dict-meta da própria coleção (key == chave da coleção, ex.: o
        # álbum) não é uma música — pode ter sido colhido como song-like.
        refs = [ref for ref in refs if ref.key != normalized.key]
        if not refs:
            graph = self._graph_collection(normalized)
            if graph is not None:
                graph_title, graph_artist, refs = graph
                title = title or graph_title
                collection_artist = collection_artist or graph_artist

        if title is None:
            og_title = self._meta_content(soup, "og:title")
            raw_title = og_title
            if not raw_title and soup.title is not None:
                raw_title = soup.title.get_text()
            title_text, _ = _clean_page_title(raw_title or "")
            title = title_text or None
        if not refs:
            raise ExtractionError(
                "Não foi possível listar as músicas desta página. "
                "O site pode ter mudado o formato da página."
            )
        return PlaylistInfo(
            key=normalized.key,
            title=title or f"playlist-{normalized.key}",
            url=normalized.url,
            songs=refs,
            artist=collection_artist,
        )

    # -- busca -------------------------------------------------------------
    def search(self, query: str, limit: int = 10) -> list[SearchResult]:
        results: list[SearchResult] = []
        seen: set[str] = set()
        errors: list[str] = []
        for template in ("/tim-kiem?q={}", "/search?q={}"):
            url = f"https://www.nhaccuatui.com{template.format(quote_plus(query))}"
            try:
                html = self._client.get_text(url)
            except NhacCuaTuiError as exc:
                errors.append(str(exc))
                continue
            soup = BeautifulSoup(html, "html.parser")
            payload = parse_nuxt_data(html)
            if payload is not None:
                for entry in _song_dicts(payload):
                    key = str(entry["key"])
                    if key in seen:
                        continue
                    seen.add(key)
                    results.append(
                        SearchResult(
                            key=key,
                            title=str(entry.get("name") or key),
                            url=canonical_song_url(key),
                            artist=_artist_name(entry) or None,
                            duration_seconds=_as_int(entry.get("duration")),
                            image_url=thumbnail_url(_cover_url(entry)),
                        )
                    )
                    if len(results) >= limit:
                        return results
            for anchor in soup.find_all("a", href=True):
                key = key_from_href(str(anchor["href"]))
                if not key or key in seen:
                    continue
                seen.add(key)
                results.append(
                    SearchResult(
                        key=key,
                        title=_str_or_none(anchor.get_text()) or key,
                        url=canonical_song_url(key),
                    )
                )
                if len(results) >= limit:
                    return results
            if results:
                return results
        detail = f" Detalhes: {errors[0]}" if errors else ""
        raise ExtractionError(
            "A busca não retornou músicas (o site pode exigir JavaScript para "
            f"buscar).{detail} Tente buscar no site e usar a URL direta da música."
        )

    def search_all(self, query: str, limit: int = 10) -> SearchOutcome:
        """Pesquisa tipada (faixas + álbuns + playlists) via Graph API.

        Usa POST /api/v3/search/all (o mesmo da pesquisa do site). Se a
        Graph falhar, recua para a pesquisa SSR de faixas existente.
        """
        outcome = SearchOutcome()
        poster = getattr(self._client, "post_graph_json", None)
        data: Any = None
        if callable(poster):
            try:
                data = poster(
                    "/api/v3/search/all",
                    {"keyword": query, "correct": "true"},
                    {"keyword": query, "correct": True},
                )
            except NhacCuaTuiError:
                data = None
        if isinstance(data, dict):
            seen_songs: set[str] = set()
            for entry in data.get("songs") or []:
                if _is_song_dict(entry):
                    key = str(entry["key"])
                    if key not in seen_songs:
                        seen_songs.add(key)
                        outcome.songs.append(
                            SearchResult(
                                key=key,
                                title=str(entry.get("name") or key),
                                url=canonical_song_url(key),
                                artist=_artist_name(entry) or None,
                                duration_seconds=_as_int(entry.get("duration")),
                                image_url=thumbnail_url(_cover_url(entry)),
                            )
                        )
            seen_collections: set[tuple[str, str]] = set()
            for field, kind in (("albums", "album"), ("playlists", "playlist")):
                for entry in data.get(field) or []:
                    result = self._collection_search_result(entry, kind)
                    if result is None:
                        continue
                    # Um item marcado isAlbum na lista de playlists vai para álbuns.
                    if (
                        result.kind == "playlist"
                        and isinstance(entry, dict)
                        and entry.get("isAlbum")
                    ):
                        result = self._collection_search_result(entry, "album") or result
                    identity = (result.kind, result.key)
                    if identity not in seen_collections:
                        seen_collections.add(identity)
                        target = outcome.albums if result.kind == "album" else outcome.playlists
                        target.append(result)
            for entry in data.get("artists") or []:
                if isinstance(entry, dict) and _str_or_none(entry.get("name")):
                    outcome.artists.append(
                        SearchArtistResult(
                            name=str(entry["name"]),
                            key=str(entry.get("key") or ""),
                            image_url=thumbnail_url(_cover_url(entry)),
                            total_songs=_as_int(entry.get("totalSong") or entry.get("totalSongs")),
                        )
                    )
            outcome.songs = outcome.songs[:limit]
            outcome.albums = outcome.albums[:limit]
            outcome.playlists = outcome.playlists[:limit]
            outcome.artists = outcome.artists[:limit]
            return outcome
        outcome.songs = self.search(query, limit=limit)
        return outcome

    def suggestions(
        self, query: str, limit: int = 10
    ) -> tuple[list[str], list[SearchArtistResult]]:
        """Sugestões para a caixa de pesquisa: termos em tendência + artistas.

        Termos vêm de /api/v3/search/top-key/list (filtrados pela query);
        artistas vêm da secção ``artists`` do search/all (com capa).
        Best-effort: falhas devolvem listas vazias.
        """
        terms: list[str] = []
        getter = getattr(self._client, "get_graph_json", None)
        if callable(getter):
            try:
                data = getter("/api/v3/search/top-key/list", {})
                raw = (data or {}).get("topKeyList") or [] if isinstance(data, dict) else []
                normalized_query = query.strip().lower()
                for item in raw:
                    term = _str_or_none(item.get("key")) if isinstance(item, dict) else None
                    if term and (not normalized_query or normalized_query in term.lower()):
                        terms.append(term)
                    if len(terms) >= limit:
                        break
            except NhacCuaTuiError:
                terms = []
        artists: list[SearchArtistResult] = []
        if query.strip():
            try:
                artists = self.search_all(query.strip(), limit=3).artists
            except NhacCuaTuiError:
                artists = []
        return terms, artists

    @staticmethod
    def _collection_search_result(entry: Any, kind: str) -> SearchCollectionResult | None:
        if not isinstance(entry, dict):
            return None
        key = _str_or_none(entry.get("key"))
        title = _str_or_none(entry.get("name") or entry.get("title"))
        if not key or not title:
            return None
        artist = _artist_name(entry)
        if not artist:
            # Formato real: "Artist: Nome, Outro<br>bio..." — parar na 1ª tag.
            match = re.match(
                r"\s*Artist:\s*([^<]+)", str(entry.get("description") or ""), re.IGNORECASE
            )
            if match:
                artist = re.sub(r"\s+", " ", match.group(1)).strip()
        total = _as_int(entry.get("totalSongs") or entry.get("totalSong"))
        if total is None and isinstance(entry.get("listSong"), list):
            total = len(entry["listSong"])
        return SearchCollectionResult(
            kind=kind,
            key=key,
            title=title,
            url=canonical_url(kind, key),
            artist=artist,
            image_url=thumbnail_url(_cover_url(entry)),
            total_songs=total,
        )

    # -- fallbacks ----------------------------------------------------------
    @staticmethod
    def _append_ref(refs: list[SongRef], seen: set[str], ref: SongRef) -> None:
        if ref.key and ref.key not in seen:
            seen.add(ref.key)
            refs.append(ref)

    @staticmethod
    def _payload_says_unavailable(payload: Any) -> bool:
        if payload is None:
            return False
        for node in iter_nodes(payload):
            if isinstance(node, dict) and node.get("__detailUnavailable") is True:
                return True
        return False

    @staticmethod
    def _meta_content(soup: BeautifulSoup, prop: str) -> str | None:
        tag = soup.find("meta", attrs={"property": prop}) or soup.find("meta", attrs={"name": prop})
        content = tag.get("content") if tag else None
        return str(content).strip() if content else None

    def _fallback_song(
        self, soup: BeautifulSoup, html: str, normalized: NormalizedURL
    ) -> Song | None:
        title_text, artist_text = _clean_page_title(soup.title.get_text() if soup.title else "")
        cover = self._meta_content(soup, "og:image")
        stream_url: str | None = None
        source = ""
        lyrics: str | None = None

        jsonld_url, jsonld_meta = self._jsonld_media(soup)
        if jsonld_url:
            stream_url, source = jsonld_url, "json-ld"
            title_text = title_text or jsonld_meta.get("title", "")
            artist_text = artist_text or jsonld_meta.get("artist", "")
            cover = cover or jsonld_meta.get("cover")
            lyrics = jsonld_meta.get("lyrics")
        if not stream_url:
            media_suffix = re.compile(r"\.(mp3|m4a|mp4|m3u8)(\?|$)", re.IGNORECASE)
            for prop in ("og:audio", "og:audio:url", "og:video", "twitter:player:stream"):
                candidate = self._meta_content(soup, prop)
                if candidate and media_suffix.search(candidate):
                    stream_url, source = candidate, f"meta:{prop}"
                    break
        if not stream_url:
            for selector in ("audio[src]", "source[src]", "video[src]"):
                tag = soup.select_one(selector)
                src = tag.get("src") if tag else None
                if src and re.search(r"\.(mp3|m4a|aac|mp4|m3u8)(\?|$)", str(src), re.I):
                    stream_url, source = str(src), "media-tag"
                    break
        if not stream_url:
            generic = _MEDIA_URL_RE.findall(html)
            deduped = list(dict.fromkeys(generic))
            audio_first = [u for u in deduped if re.search(r"\.(mp3|m4a|aac)(\?|$)", u, re.I)]
            video_first = [u for u in deduped if re.search(r"\.(mp4|m3u8)(\?|$)", u, re.I)]
            preferred_download = [u for u in deduped if "&download=true" in u]
            pool = video_first if normalized.kind == "video" else audio_first
            chosen_pool = pool or deduped
            if chosen_pool:
                with_download = [u for u in chosen_pool if u in preferred_download]
                stream_url = with_download[0] if with_download else chosen_pool[0]
                source = "regex-fallback"
        if not stream_url and not title_text:
            return None
        streams = [StreamOption(quality="128", url=stream_url, order=0)] if stream_url else []
        return Song(
            key=normalized.key,
            title=title_text or normalized.key,
            artist=artist_text,
            duration_seconds=None,
            cover_url=cover,
            page_url=normalized.url,
            lyrics=lyrics,
            streams=streams,
            extraction_source=source or "page-title",
        )

    @staticmethod
    def _jsonld_media(soup: BeautifulSoup) -> tuple[str | None, dict[str, str]]:
        meta: dict[str, str] = {}
        wanted_types = {"MusicRecording", "AudioObject", "VideoObject"}
        for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
            try:
                data = json.loads(script.get_text() or "")
            except (ValueError, TypeError):
                continue
            candidates = data if isinstance(data, list) else [data]
            if isinstance(data, dict) and isinstance(data.get("@graph"), list):
                candidates.extend(data["@graph"])
            for entry in candidates:
                if not isinstance(entry, dict) or entry.get("@type") not in wanted_types:
                    continue
                url = None
                # Só URLs com extensão de mídia: o campo "url" do JSON-LD é
                # normalmente a URL da própria página (não o áudio).
                for field in ("contentUrl", "encodingUrl", "embedUrl", "url"):
                    value = entry.get(field)
                    if isinstance(value, str) and re.search(
                        r"\.(mp3|m4a|aac|ogg|opus|flac|mp4|m4v|webm|m3u8)(\?|$)",
                        value.strip(),
                        re.IGNORECASE,
                    ):
                        url = value.strip()
                        break
                meta["title"] = str(entry.get("name") or "")
                by_artist = entry.get("byArtist") or entry.get("author")
                if isinstance(by_artist, dict):
                    meta["artist"] = str(by_artist.get("name") or "")
                elif isinstance(by_artist, str):
                    meta["artist"] = by_artist
                image = entry.get("thumbnailUrl") or entry.get("image")
                if isinstance(image, str):
                    meta["cover"] = image
                duration = parse_iso8601_duration(str(entry.get("duration") or ""))
                if duration is not None:
                    meta["duration"] = str(duration)
                if url:
                    return url, meta
        return None, meta
