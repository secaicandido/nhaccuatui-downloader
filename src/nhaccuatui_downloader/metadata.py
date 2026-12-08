"""Embutimento completo de metadados no arquivo de áudio (como o companion
do spotify-downloader): MP3 via ID3v2.3, FLAC/Ogg via Vorbis comments e
M4A/MP4 via tags MP4. Best-effort — retorna False em vez de levantar."""

from __future__ import annotations

from contextlib import suppress
from pathlib import Path

from .models import Song


def _image_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:3] == b"GIF":
        return "image/gif"
    return "image/jpeg"


def _texts(value: object) -> list[str]:
    if value is None:
        return []
    raw = list(value) if isinstance(value, (list, tuple, set)) else [value]
    return [str(item).strip() for item in raw if str(item).strip()]


def _artists(song: Song) -> list[str]:
    artists = _texts(song.artists)
    if artists:
        return artists
    return _texts(song.artist)


def _album_artists(song: Song) -> list[str]:
    # Só o artista-do-álbum declarado (álbum/fonte confiante). Nunca derivar
    # do primeiro artista participante: feat./coletâneas têm álbum-artista
    # próprio ou nenhum — e aí TPE2/albumartist fica ausente, não errado.
    values = _texts(song.album_artist)
    if len(values) == 1 and ", " in values[0]:
        values = [part.strip() for part in values[0].split(",") if part.strip()]
    return values


def _cover_for_embed(data: bytes) -> tuple[bytes, str]:
    """Bytes+mime prontos para embutir; WebP vira JPEG (muitos players
    ignoram capas WebP em APIC/Vorbis, embora a extensão diga .jpg)."""
    mime = _image_mime(data)
    if mime != "image/webp":
        return data, mime
    try:
        from io import BytesIO

        from PIL import Image

        image = Image.open(BytesIO(data))
        image.load()
        out = BytesIO()
        image.convert("RGB").save(out, "JPEG", quality=90)
        return out.getvalue(), "image/jpeg"
    except Exception:
        return data, mime


def embed_metadata(
    path: Path,
    song: Song,
    *,
    cover_bytes: bytes | None = None,
    track_number: int | None = None,
    total_tracks: int | None = None,
    disc_number: int | None = None,
    total_discs: int | None = None,
) -> bool:
    """Grava todos os metadados disponíveis. False se formato/falha."""
    suffix = path.suffix.lower()
    try:
        if suffix == ".mp3":
            return _embed_id3(
                path, song, cover_bytes, track_number, total_tracks, disc_number, total_discs
            )
        if suffix in {".flac", ".ogg", ".opus"}:
            return _embed_vorbis(
                path, song, cover_bytes, track_number, total_tracks, disc_number, total_discs
            )
        if suffix in {".m4a", ".mp4", ".m4v", ".aac"}:
            return _embed_mp4(
                path, song, cover_bytes, track_number, total_tracks, disc_number, total_discs
            )
    except Exception:
        return False
    return False


def _effective_track(song: Song, track_number: int | None) -> tuple[int | None, int | None]:
    number = track_number if track_number is not None else song.track_number
    return number, song.total_tracks


def _embed_id3(
    path: Path,
    song: Song,
    cover_bytes: bytes | None,
    track_number: int | None,
    total_tracks: int | None,
    disc_number: int | None,
    total_discs: int | None,
) -> bool:
    from mutagen.id3 import (
        APIC,
        COMM,
        ID3,
        TALB,
        TBPM,
        TCOM,
        TCON,
        TCOP,
        TDOR,
        TDRC,
        TIT2,
        TLAN,
        TPE1,
        TPE2,
        TPOS,
        TPUB,
        TRCK,
        TSRC,
        TXXX,
        USLT,
        WOAS,
    )
    from mutagen.mp3 import MP3

    # Tags novas do zero (como o companion, cujo ficheiro yt-dlp/ffmpeg já
    # vem praticamente sem tags): nada do que o NCT embutiu no ficheiro
    # (TALB "NhacCuaTui.com", TENC, etc.) sobrevive para misturar com os
    # nossos valores e causar campos errados/duplicados.
    MP3(str(path))  # valida que é MP3 de verdade (evita carimbar lixo)
    audio = ID3()

    def set_text(frame: type, *values: object) -> None:
        items: list[str] = []
        for value in values:
            items.extend(_texts(value))
        if not items:
            return
        audio.delall(frame.__name__)
        audio.add(frame(encoding=3, text=items))  # type: ignore[operator]

    def set_single(frame: type, value: object) -> None:
        items = _texts(value)
        if items:
            audio.delall(frame.__name__)
            audio.add(frame(encoding=3, text=[items[0]]))  # type: ignore[operator]

    artists = _artists(song)
    set_text(TIT2, song.title)
    set_text(TPE1, artists)
    set_text(TPE2, _album_artists(song))
    if _texts(song.album):
        set_text(TALB, song.album)
    else:
        # Sem álbum conhecido, remove o TALB pré-existente do ficheiro
        # (muitos MP3 do NCT trazem a watermark "NhacCuaTui.com" como álbum).
        audio.delall("TALB")
    set_text(TDRC, song.release_date)
    set_text(TDOR, song.original_date)
    number, total = _effective_track(song, track_number)
    if track_number is not None and total_tracks is not None:
        total = total_tracks
    if number is not None:
        set_single(TRCK, f"{number}/{total}" if total else str(number))
    disc = disc_number if disc_number is not None else song.disc_number
    discs = total_discs if total_discs is not None else song.total_discs
    if disc is not None:
        set_single(TPOS, f"{disc}/{discs}" if discs else str(disc))
    set_text(TCON, song.genre)
    set_text(TCOM, song.composer)
    set_text(TCOP, song.copyright)
    # TPUB = label editorial; a editora/distribuidora (publisher NCT) é reserva.
    set_text(TPUB, song.label or song.publisher)
    set_text(TSRC, song.isrc)
    if song.bpm:
        set_single(TBPM, str(song.bpm))
    set_text(TLAN, song.language)

    audio.delall("WOAS")
    if song.page_url:
        audio.add(WOAS(encoding=3, url=song.page_url))
    if song.page_url:
        audio.delall("COMM")
        audio.add(COMM(encoding=3, lang="eng", desc="source", text=[song.page_url]))
    if song.explicit is not None:
        audio.delall("TXXX:EXPLICIT")
        audio.add(TXXX(encoding=3, desc="EXPLICIT", text=["1" if song.explicit else "0"]))
    if song.key:
        audio.delall("TXXX:NCT_KEY")
        audio.add(TXXX(encoding=3, desc="NCT_KEY", text=[song.key]))
    if len(artists) > 1:
        audio.delall("TXXX:ARTISTS")
        audio.add(TXXX(encoding=3, desc="ARTISTS", text=artists))

    lyrics = (song.lyrics or "").strip()
    if lyrics:
        audio.delall("USLT")
        # Sem idioma conhecido: "und" (undefined) em vez de adivinhar "vie".
        audio.add(USLT(encoding=3, lang=(song.language or "und")[:3], desc="", text=lyrics))
    if cover_bytes:
        audio.delall("APIC")
        cover_data, cover_mime = _cover_for_embed(cover_bytes)
        audio.add(
            APIC(
                encoding=3,
                mime=cover_mime,
                type=3,
                desc="Cover",
                data=cover_data,
            )
        )
    # filename explícito: um ID3() recém-criado não tem nome associado.
    audio.save(str(path), v2_version=3)
    return True


def _embed_vorbis(
    path: Path,
    song: Song,
    cover_bytes: bytes | None,
    track_number: int | None,
    total_tracks: int | None,
    disc_number: int | None,
    total_discs: int | None,
) -> bool:
    from mutagen._file import File as MutagenFile
    from mutagen.flac import Picture

    audio = MutagenFile(str(path))
    if audio is None:
        return False
    # Folha limpa: remove comentários pré-existentes do ficheiro (watermarks
    # do NCT como copyright/encodedby/url) antes de escrever os nossos.
    for existing_key in list(audio.keys()):
        del audio[existing_key]
    artists = _artists(song)
    album_artists = _album_artists(song)
    number, total = _effective_track(song, track_number)
    if track_number is not None and total_tracks is not None:
        total = total_tracks
    disc = disc_number if disc_number is not None else song.disc_number
    discs = total_discs if total_discs is not None else song.total_discs

    def put(key: str, *values: object) -> None:
        texts: list[str] = []
        for value in values:
            texts.extend(_texts(value))
        if texts:
            audio[key] = texts

    put("artist", artists)
    put("albumartist", album_artists)
    put("title", song.title)
    put("album", song.album)
    put("date", song.release_date)
    put("genre", song.genre)
    put("composer", song.composer)
    put("organization", song.label or song.publisher)
    put("copyright", song.copyright)
    put("originaldate", song.original_date)
    put("isrc", song.isrc)
    put("language", song.language)
    if song.bpm:
        put("bpm", str(song.bpm))
    if song.explicit is not None:
        put("explicit", "1" if song.explicit else "0")
    if number is not None:
        put("tracknumber", str(number))
    if total is not None:
        put("tracktotal", str(total))
    if disc is not None:
        put("discnumber", str(disc))
    if discs is not None:
        put("disctotal", str(discs))
    put("lyrics", song.lyrics)
    put("comment", song.page_url)
    put("description", song.page_url)
    put("nct_key", song.key)

    if hasattr(audio, "clear_pictures"):
        # Substitui capas pré-existentes (ex.: FLAC lossless do NCT já traz
        # uma) em vez de anexar uma segunda imagem.
        with suppress(Exception):
            audio.clear_pictures()  # type: ignore[attr-defined]
    if cover_bytes and hasattr(audio, "add_picture"):
        picture = Picture()
        picture.data, picture.mime = _cover_for_embed(cover_bytes)
        picture.type = 3
        picture.desc = "Cover"
        with suppress(Exception):
            audio.add_picture(picture)  # type: ignore[attr-defined]
    audio.save()
    return True


def _embed_mp4(
    path: Path,
    song: Song,
    cover_bytes: bytes | None,
    track_number: int | None,
    total_tracks: int | None,
    disc_number: int | None,
    total_discs: int | None,
) -> bool:
    from mutagen.mp4 import MP4, MP4Cover, MP4Tags

    audio = MP4(str(path))
    # Folha limpa: MP4Tags novo e vazio (atribuir um dict simples ao
    # audio.tags falha ao gravar — tem de ser MP4Tags).
    tags = MP4Tags()
    artists = _artists(song)
    album_artists = _album_artists(song)
    number, total = _effective_track(song, track_number)
    if track_number is not None and total_tracks is not None:
        total = total_tracks
    disc = disc_number if disc_number is not None else song.disc_number
    discs = total_discs if total_discs is not None else song.total_discs

    def put(key: str, *values: object) -> None:
        texts: list[str] = []
        for value in values:
            texts.extend(_texts(value))
        if texts:
            tags[key] = texts

    put("\xa9nam", song.title)
    put("\xa9ART", artists)
    put("aART", album_artists)
    put("\xa9alb", song.album)
    put("\xa9gen", song.genre)
    put("\xa9day", song.release_date)
    put("\xa9wrt", song.composer)
    put("©cmt", song.page_url)
    put("©lyr", song.lyrics)
    put("cprt", song.copyright)
    if number is not None:
        tags["trkn"] = [(int(number), int(total) if total else 0)]
    if disc is not None:
        tags["disk"] = [(int(disc), int(discs) if discs else 0)]
    if cover_bytes:
        cover_data, mime = _cover_for_embed(cover_bytes)
        fmt = MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG
        tags["covr"] = [MP4Cover(cover_data, imageformat=fmt)]
    audio.tags = tags
    audio.save()
    return True
