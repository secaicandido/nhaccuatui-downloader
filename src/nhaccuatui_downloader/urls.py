"""Validação e normalização de URLs do NhacCuaTui.

Apenas hosts do NhacCuaTui são aceitos como páginas. Isso protege quem usa
a biblioteca de ser usado como cliente HTTP genérico (SSRF) e evita baixar
URLs arbitrárias fornecidas por terceiros.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from .exceptions import InvalidURLError, UnsupportedURLError

SITE_HOST = "www.nhaccuatui.com"
_BASE = "https://www.nhaccuatui.com"

# Primeiros segmentos de caminho suportados -> tipo interno.
_KIND_BY_SEGMENT = {
    "song": "song",
    "bai-hat": "song",
    "video": "video",
    "mv": "video",
    "playlist": "playlist",
    "album": "playlist",
}
_CANONICAL_SEGMENT = {"song": "song", "video": "video", "playlist": "playlist"}

_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{5,64}$")
_MEDIA_SUFFIXES = (".nct.vn", ".nhaccuatui.com")


@dataclass(frozen=True, slots=True)
class NormalizedURL:
    kind: str  # "song" | "video" | "playlist"
    key: str
    url: str  # URL canônica para requisição


def is_allowed_page_host(host: str | None) -> bool:
    if not host:
        return False
    host = host.lower()
    return (
        host == "nhaccuatui.com"
        or host.endswith(".nhaccuatui.com")
        or host == "lumomusic.id"
        or host.endswith(".lumomusic.id")
    )


def is_allowed_media_url(url: str) -> bool:
    """Streams só podem vir do CDN do NCT e apenas via HTTPS."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or parts.username or parts.password:
        return False
    return host == "nct.vn" or host.endswith(_MEDIA_SUFFIXES)


def extract_key(segment: str) -> str:
    """Extrai a chave NCT do último segmento de um slug.

    Ex.: ``anh-oi-o-lai-son-...-idb7iH9`` -> ``idb7iH9``;
    ``kw18GUIa7Mxb`` -> ``kw18GUIa7Mxb``.
    """
    slug = segment.removesuffix(".html").strip("/")
    if "-" in slug:
        candidate = slug.rsplit("-", 1)[-1]
        if _KEY_RE.match(candidate):
            return candidate
    return slug


def canonical_url(kind: str, key: str) -> str:
    segment = _CANONICAL_SEGMENT.get(kind, kind)
    return f"{_BASE}/{segment}/{key}"


def canonical_song_url(key: str) -> str:
    return canonical_url("song", key)


def normalize_input(raw: str) -> NormalizedURL:
    """Normaliza URL colada pelo usuário, URL sem esquema ou chave solta."""
    text = (raw or "").strip().strip("<>")
    if not text:
        raise InvalidURLError("URL vazia.")

    # Chave solta (ex.: saída de busca): vira URL de música.
    if "/" not in text and _KEY_RE.match(text):
        return NormalizedURL("song", text, canonical_song_url(text))

    if "://" not in text:
        text = "https://" + text.lstrip("/")

    parts = urlsplit(text)
    if parts.scheme not in {"http", "https"}:
        raise InvalidURLError(f"Esquema não suportado: {parts.scheme!r}. Use http(s).")
    if parts.username or parts.password:
        raise InvalidURLError("URLs com credenciais embutidas não são aceitas.")
    if not is_allowed_page_host(parts.hostname):
        raise InvalidURLError(
            f"Host não permitido: {parts.hostname!r}. Aceito apenas nhaccuatui.com (e subdomínios)."
        )

    segments = [s for s in parts.path.split("/") if s]
    if len(segments) < 2:
        raise InvalidURLError(f"URL incompleta, falta o segmento da música: {text!r}")

    first = segments[0].lower()
    kind = _KIND_BY_SEGMENT.get(first)
    if kind is None:
        raise UnsupportedURLError(
            f"Tipo de página não suportado: /{segments[0]}/. "
            "Suportados: música (/song/, /bai-hat/), vídeo (/video/) e "
            "playlist/álbum (/playlist/, /album/)."
        )

    query_key = parse_qs(parts.query).get("key", [None])[0]
    key = query_key if query_key and _KEY_RE.match(query_key) else extract_key(segments[1])
    if not _KEY_RE.match(key):
        raise InvalidURLError(f"Não foi possível extrair a chave do conteúdo: {text!r}")

    segment = _CANONICAL_SEGMENT[kind]
    original_slug = segments[1].removesuffix(".html")
    url = f"{_BASE}/{segment}/{original_slug}"
    return NormalizedURL(kind=kind, key=key, url=url)


def key_from_href(href: str) -> str | None:
    """Extrai a chave de um href interno de música (para playlists/busca)."""
    try:
        parts = urlsplit(href.strip())
    except ValueError:
        return None
    segments = [s for s in parts.path.split("/") if s]
    if len(segments) < 2 or segments[0].lower() not in {"song", "bai-hat"}:
        return None
    key = extract_key(segments[1])
    return key if _KEY_RE.match(key) else None
