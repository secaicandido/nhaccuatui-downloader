"""Embutimento opcional de metadados ID3 (MP3) via mutagen."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from .models import Song


def embed_metadata(
    path: Path,
    song: Song,
    *,
    cover_bytes: bytes | None = None,
) -> bool:
    """Grava título/artista/álbum/capa no MP3. Retorna False se não aplicável.

    Nunca levanta exceção: metadados são um bônus, não devem derrubar um
    download já concluído.
    """
    if path.suffix.lower() != ".mp3":
        return False
    try:
        from mutagen.id3 import APIC, ID3, TALB, TIT2, TPE1  # type: ignore[import-untyped]
        from mutagen.mp3 import MP3
    except Exception:
        return False
    try:
        try:
            audio = MP3(path, ID3=ID3)
            tags = audio.tags
            if tags is None:
                audio.add_tags()
                tags = audio.tags
        except Exception:
            audio = MP3(path)
            audio.add_tags()
            tags = audio.tags
        if tags is None:
            return False
        if song.title:
            tags.add(TIT2(encoding=3, text=song.title))
        if song.artist:
            tags.add(TPE1(encoding=3, text=song.artist))
        if song.album:
            tags.add(TALB(encoding=3, text=song.album))
        if cover_bytes:
            tags.add(
                APIC(
                    encoding=3,
                    mime="image/jpeg",
                    type=3,
                    desc="Cover",
                    data=cover_bytes,
                )
            )
        audio.save()
        return True
    except Exception:
        return False


CoverFetcher = Callable[[str], bytes]
