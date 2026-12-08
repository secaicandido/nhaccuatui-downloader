"""Utilidades puras: nomes de arquivo seguros, templates e durações."""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

_ILLEGAL_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_WHITESPACE = re.compile(r"\s+")
_KNOWN_EXTENSIONS = {
    "mp3",
    "m4a",
    "aac",
    "ogg",
    "opus",
    "flac",
    "wav",
    "mp4",
    "m4v",
    "webm",
    "m3u8",
}
_CONTENT_TYPE_EXTENSIONS = {
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/mp4": "m4a",
    "audio/x-m4a": "m4a",
    "audio/aac": "aac",
    "audio/ogg": "ogg",
    "audio/opus": "opus",
    "audio/flac": "flac",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "video/mp4": "mp4",
    "video/webm": "webm",
    "application/vnd.apple.mpegurl": "m3u8",
    "application/x-mpegurl": "m3u8",
}


def sanitize_filename(name: str, *, max_chars: int = 180) -> str:
    """Remove caracteres ilegais/perigosos e limita o tamanho.

    Impede path traversal: ``../`` vira texto comum sem separadores.
    """
    text = unicodedata.normalize("NFC", name or "")
    text = _ILLEGAL_CHARS.sub(" ", text)
    text = _WHITESPACE.sub(" ", text).strip(" .-")
    if len(text) > max_chars:
        text = text[:max_chars].rstrip(" .-")
    return text or "musica"


def render_output_template(template: str, values: dict[str, object]) -> Path:
    """Renderiza um template de caminho relativo, sem permitir escapar da pasta.

    Placeholders: ``{artist}``, ``{title}``, ``{album}``, ``{key}``,
    ``{index}`` (aceita formato, ex.: ``{index:02d}``). Subpastas são
    permitidas; caminhos absolutos e segmentos ``..`` são recusados.
    """
    template = template.strip()
    if not template:
        raise ValueError("O template de saída está vazio.")
    pure = PurePosixPath(template.replace("\\", "/"))
    if pure.is_absolute() or template.startswith(("/", "~")):
        raise ValueError("O template de saída deve ser um caminho relativo.")
    if any(part == ".." for part in pure.parts):
        raise ValueError("O template de saída não pode conter '..'.")
    try:
        rendered = template.format_map(defaultdict(str, values))
    except (KeyError, IndexError, ValueError) as exc:
        raise ValueError(f"Placeholder inválido no template {template!r}: {exc}") from exc
    parts = [sanitize_filename(part) for part in PurePosixPath(rendered).parts if part.strip()]
    if not parts:
        raise ValueError("O template de saída resultou em um nome vazio.")
    result = Path(*parts)
    if result.is_absolute() or ".." in result.parts:  # defesa em profundidade
        raise ValueError("O template de saída tentou escapar da pasta de destino.")
    return result


def thumbnail_url(url: str | None) -> str | None:
    """Versão pequena (_300) de uma capa _1000 do NCT, para listagens UI."""
    if not url:
        return None
    return url.replace("_1000.", "_300.", 1) if "_1000." in url else url


def infer_extension(url: str, content_type: str | None = None, *, default: str = "mp3") -> str:
    suffix = Path(urlsplit(url).path).suffix.lower().lstrip(".")
    if suffix in _KNOWN_EXTENSIONS:
        return suffix
    if content_type:
        media_type = content_type.split(";", 1)[0].strip().lower()
        if media_type in _CONTENT_TYPE_EXTENSIONS:
            return _CONTENT_TYPE_EXTENSIONS[media_type]
    return default


def format_duration(seconds: int | None) -> str:
    if seconds is None or seconds < 0:
        return "--:--"
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def parse_iso8601_duration(value: str | None) -> int | None:
    """Converte ``PT3M20S``/``PT1H2M3S`` (JSON-LD) em segundos."""
    if not value:
        return None
    match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value.strip())
    if not match:
        return None
    hours, minutes, seconds = (int(part) if part else 0 for part in match.groups())
    return hours * 3600 + minutes * 60 + seconds
