"""Enriquecimento de metadados (espelho do companion do spotify-downloader).

O NCT é a fonte autoritativa (título, artistas, álbum, gênero, data, letra
e capa). Campos que ele não expõe — compositor, ISRC, BPM, explicit, posição
no álbum/disco — são preenchidos, **somente quando faltam**, a partir de
fontes públicas sem chave de API: Deezer, iTunes, MusicBrainz e LRCLIB.
Matches são conservadores (título + artista + duração) para nunca anexar
créditos da música errada. Toda falha de rede/fonte é silenciosa: o download
nunca quebra por causa do enriquecimento — desative com ``--no-enrich``.
"""

from __future__ import annotations

import re
import threading
import time
import unicodedata
from collections.abc import Callable
from dataclasses import replace
from difflib import SequenceMatcher
from typing import Any
from urllib.parse import urlencode

from . import __version__
from .models import Song

ENRICH_USER_AGENT = f"nhaccuatui-downloader/{__version__} (local CLI; python-httpx)"
FetchJson = Callable[..., Any]

_COMPOSER_ROLES = {"composer", "author", "writer", "lyricist"}
_LANG3 = {
    "vi": "vie",
    "pt": "por",
    "en": "eng",
    "es": "spa",
    "fr": "fra",
    "de": "deu",
    "it": "ita",
    "ko": "kor",
    "ja": "jpn",
    "zh": "zho",
    "ru": "rus",
    "ar": "ara",
}


def _lang3(value: Any) -> str | None:
    """Normaliza idioma (LRCLIB 'pt'/'pt-BR') para código ID3 de 3 letras."""
    text = str(value or "").strip().lower().replace("_", "-")
    if not text:
        return None
    primary = text.split("-", 1)[0]
    if len(primary) == 3:
        return primary
    return _LANG3.get(primary)


def normalize_text(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    # Qualificadores não distinguem a gravação: "(From Furious 7)",
    # "[Official Video]", "feat. X" — fora antes de comparar títulos.
    text = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", text)
    text = re.sub(r"\b(feat|featuring|ft)\b.*$", " ", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def similarity(target: Any, candidate: Any) -> float:
    left, right = normalize_text(target), normalize_text(candidate)
    if not left or not right:
        return 0.0
    return SequenceMatcher(None, left, right).ratio()


def primary_artist(song: Song) -> str:
    if song.artists:
        return song.artists[0]
    return song.artist.split(",")[0].strip()


def _duration_bonus(candidate_seconds: Any, song_seconds: int | None) -> float:
    if not candidate_seconds or not song_seconds:
        return 0.0
    diff = abs(float(candidate_seconds) - float(song_seconds))
    if diff <= 3:
        return 2.0
    if diff <= 8:
        return 1.0
    if diff > 30:
        return -3.0
    return 0.0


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


def _text(value: Any) -> str:
    return str(value).strip() if value is not None and str(value).strip() else ""


def _normalize_copyright(value: str) -> str:
    """Normaliza linhas ©/℗ (como no companion): prefixo com espaço e sem
    duplicar o mesmo texto com os dois símbolos."""
    normalized: list[str] = []
    seen_payloads: dict[str, int] = {}
    for raw_line in str(value or "").splitlines():
        text = raw_line.strip()
        if not text:
            continue
        match = re.match(r"^\(([CPcp])\)\s*", text)
        if match:
            symbol = "℗" if match.group(1).upper() == "P" else "©"
            text = f"{symbol} {text[match.end() :].lstrip()}"
        payload = text[1:].strip() if text[:1] in ("©", "℗") else text
        if payload in seen_payloads:
            idx = seen_payloads[payload]
            if text.startswith("℗") and normalized[idx].startswith("©"):
                normalized[idx] = text
            continue
        seen_payloads[payload] = len(normalized)
        normalized.append(text)
    return "\n".join(normalized)


def _strip_synced_lyrics(text: str) -> str:
    lines: list[str] = []
    for line in str(text or "").splitlines():
        stripped = line.strip()
        if re.match(r"^\[[a-zA-Z#]+:.*\]$", stripped):
            continue
        stripped = re.sub(r"\[\d{1,3}:\d{2}(?:[.:]\d{1,3})?\]", "", stripped).strip()
        if stripped:
            lines.append(stripped)
    return "\n".join(lines)


class EnrichmentService:
    """Preenche campos faltantes de um Song a partir de fontes públicas."""

    def __init__(self, fetch_json: FetchJson) -> None:
        self._fetch = fetch_json
        self._cache: dict[tuple[Any, ...], Any] = {}
        self._mb_lock = threading.Lock()
        self._mb_last_request = 0.0

    # -- entrada principal --------------------------------------------------
    def enrich(self, song: Song) -> Song:
        enriched = replace(song, artists=list(song.artists))
        if not enriched.artists and enriched.artist:
            enriched.artists = [p.strip() for p in enriched.artist.split(",") if p.strip()]
        # Sem album_artist declarado/confirmado, fica vazio: nunca derivar
        # do primeiro artista participante.

        deezer = self._safe(self._deezer, enriched)
        itunes: dict[str, Any] = {}
        if not (enriched.genre and enriched.cover_url and enriched.track_number):
            itunes = self._safe(self._itunes, enriched)

        self._fill_from(enriched, deezer, itunes)

        if not enriched.copyright:
            album_candidate = enriched.album or str(
                itunes.get("album") or deezer.get("album") or ""
            )
            if album_candidate:
                try:
                    album_copyright = self._itunes_album_copyright(
                        album_candidate,
                        enriched.album_artist or primary_artist(enriched),
                    )
                except Exception:
                    album_copyright = ""
                if album_copyright:
                    enriched.copyright = album_copyright
        if not enriched.copyright and enriched.label and enriched.release_date:
            # ℗ sintetizado só com label+ano confirmados (álbum confiante).
            enriched.copyright = f"℗ {enriched.release_date[:4]} {enriched.label}"
        if enriched.copyright:
            enriched.copyright = _normalize_copyright(enriched.copyright)

        if not enriched.composer:
            enriched.composer = self._safe(self._musicbrainz_composers, enriched) or ""
        if not enriched.lyrics:
            result = self._safe(self._lrclib_lyrics_and_language, enriched)
            if isinstance(result, tuple):
                lyrics_text, language = result
                enriched.lyrics = lyrics_text or None
                if language and not enriched.language:
                    enriched.language = language
        return enriched

    @staticmethod
    def _safe(func: Callable[[Song], Any], song: Song) -> Any:
        try:
            return func(song) or {}
        except Exception:
            return {}

    def _fill_from(self, song: Song, deezer: dict[str, Any], itunes: dict[str, Any]) -> None:
        def pick(*values: Any) -> Any:
            for value in values:
                if value not in (None, "", [], {}):
                    return value
            return None

        # A fonte primária (NCT) manda: o enriquecimento só preenche
        # lacunas. Posição no álbum/disco só é aceite quando o álbum da
        # fonte confere fortemente com o álbum conhecido (mesmo lançamento);
        # sem álbum conhecido, vale para singles (álbum == faixa).
        original_album = song.album or ""
        deezer_album = str(deezer.get("album") or "")
        itunes_album = str(itunes.get("album") or "")
        # Álbum da fonte só é “o mesmo lançamento” se conferir fortemente
        # com o álbum conhecido do NCT. Sem álbum conhecido, NÃO importamos
        # álbum/faixa/disco/label/capa de um lançamento à escolha da fonte
        # (era daí que vinham álbuns de compilação errados) — esses campos
        # ficam ausentes, a menos que venham do contexto (coleção).
        deezer_album_ok = (
            bool(deezer_album)
            and bool(original_album)
            and similarity(original_album, deezer_album) >= 0.8
        )
        itunes_album_ok = (
            bool(itunes_album)
            and bool(original_album)
            and similarity(original_album, itunes_album) >= 0.8
        )
        # Artista-do-álbum: primeiro do álbum confirmado; senão o artista
        # principal do lançamento identificado pelo match estrito da faixa
        # (iTunes artistName / Deezer em single) — nunca derivado dos
        # participantes da faixa no NCT.
        if not song.album_artist:
            if deezer_album_ok and deezer.get("album_artist"):
                song.album_artist = str(deezer["album_artist"])
            elif itunes_album_ok and itunes.get("album_artist") or itunes.get("album_artist"):
                song.album_artist = str(itunes["album_artist"])
            elif deezer.get("is_single") and deezer.get("primary_artist"):
                song.album_artist = str(deezer["primary_artist"])

        genre = pick(deezer.get("genre"), itunes.get("genre"))
        if not song.genre and genre:
            song.genre = ", ".join(genre) if isinstance(genre, list) else str(genre)
        if not song.publisher and deezer_album_ok:
            # Label de um álbum não confirmado não entra como publisher.
            song.publisher = str(deezer.get("label") or "")
        if not song.cover_url:
            cover = ""
            if deezer.get("cover_url") and deezer_album_ok:
                cover = str(deezer["cover_url"])
            elif itunes.get("cover_url") and itunes_album_ok:
                cover = str(itunes["cover_url"])
            if cover:
                song.cover_url = cover
        # Data de lançamento: a oficial (iTunes/Deezer, match estrito) manda
        # no TDRC; a data do NCT fica como TDOR (original) quando difere —
        # como no companion (TDRC=data oficial, TDOR=original_date).
        source_date = str(pick(itunes.get("date"), deezer.get("date")) or "") or None
        if source_date:
            if not song.release_date:
                song.release_date = source_date
            elif source_date != song.release_date and not song.original_date:
                song.original_date = song.release_date
                song.release_date = source_date
        if not song.label and deezer_album_ok:
            song.label = str(deezer.get("label") or "")
        if not song.copyright:
            song.copyright = str(itunes.get("copyright") or "")
        if song.track_number is None and deezer_album_ok and deezer.get("track_number") is not None:
            song.track_number = _as_int(deezer.get("track_number"))
        if song.total_tracks is None and deezer_album_ok and deezer.get("total_tracks") is not None:
            song.total_tracks = _as_int(deezer.get("total_tracks"))
        # Disco é dado da faixa no lançamento identificado (match estrito já
        # feito): entra mesmo sem álbum confirmado no NCT.
        if song.disc_number is None:
            song.disc_number = _as_int(pick(deezer.get("disc_number"), itunes.get("disc_number")))
        if song.total_discs is None:
            song.total_discs = _as_int(pick(deezer.get("total_discs"), itunes.get("total_discs")))
        if song.track_number is None and itunes_album_ok:
            song.track_number = _as_int(itunes.get("track_number"))
        if song.total_tracks is None and itunes_album_ok:
            song.total_tracks = _as_int(itunes.get("total_tracks"))
        if not song.isrc:
            song.isrc = _text(pick(deezer.get("isrc"), itunes.get("isrc"))) or None
        if song.bpm is None:
            song.bpm = _as_int(deezer.get("bpm"))
        if song.explicit is None:
            explicit = pick(deezer.get("explicit"), itunes.get("explicit"))
            song.explicit = bool(explicit) if explicit is not None else None
        if not song.composer:
            song.composer = str(pick(deezer.get("composer"), itunes.get("composer")) or "")

    # -- Deezer ---------------------------------------------------------------
    def _deezer(self, song: Song) -> dict[str, Any]:
        title, artist = song.title, primary_artist(song)
        if not title:
            return {}
        key = ("deezer", normalize_text(title), normalize_text(artist), song.duration_seconds)
        if key in self._cache:
            return dict(self._cache[key])
        result: dict[str, Any] = {}
        queries = [f"{artist} {title}".strip()]
        if song.album:
            queries.append(f"{artist} {title} {song.album}")
        best: dict[str, Any] | None = None
        best_score = 0.0
        seen: set[Any] = set()
        for query in queries:
            data = self._fetch(
                "https://api.deezer.com/search?" + urlencode({"q": query, "limit": 10})
            )
            for item in (data or {}).get("data", []) if isinstance(data, dict) else []:
                if not isinstance(item, dict) or item.get("id") in seen:
                    continue
                seen.add(item.get("id"))
                score = self._score_track(
                    song,
                    item.get("title"),
                    (item.get("artist") or {}).get("name"),
                    (item.get("album") or {}).get("title"),
                    item.get("duration"),
                )
                if score > best_score:
                    best_score, best = score, item
            if best_score >= 9.0:
                break
        if best is None or best_score < 7.5:
            self._cache[key] = {}
            return {}
        details = self._fetch(f"https://api.deezer.com/track/{best['id']}") or best
        if not isinstance(details, dict):
            details = best
        album_block = details.get("album") or {}
        album_data: dict[str, Any] = {}
        if album_block.get("id"):
            album_data = self._fetch(f"https://api.deezer.com/album/{album_block['id']}") or {}
            if not isinstance(album_data, dict):
                album_data = {}
        composers = [
            c.get("name")
            for c in (details.get("contributors") or [])
            if isinstance(c, dict)
            and str(c.get("role") or "").strip().lower() in _COMPOSER_ROLES
            and c.get("name")
        ]
        genres = [
            g.get("name")
            for g in ((album_data.get("genres") or {}).get("data") or [])
            if isinstance(g, dict) and g.get("name")
        ]
        album_title = album_block.get("title") or ""
        album_tracks = (album_data.get("tracks") or {}).get("data") or []
        disc_numbers = [
            int(t["disk_number"])
            for t in album_tracks
            if isinstance(t, dict) and str(t.get("disk_number") or "").isdigit()
        ]
        total_discs = album_data.get("nb_discs") or (max(disc_numbers) if disc_numbers else None)
        if total_discs is None and details.get("disk_number"):
            total_discs = 1
        bpm = _as_int(details.get("bpm"))
        result = {
            "album": album_title,
            "album_match": (not song.album) or similarity(song.album, album_title) >= 0.5,
            "album_artist": self._join_names(
                album_data.get("contributors"), {"", "main", "artist"}
            ),
            "genre": genres,
            "label": album_data.get("label") or "",
            "cover_url": album_data.get("cover_xl") or album_data.get("cover_big") or "",
            "isrc": details.get("isrc") or "",
            "track_number": details.get("track_position"),
            "total_tracks": album_data.get("nb_tracks"),
            "disc_number": details.get("disk_number"),
            "total_discs": total_discs,
            "date": str(details.get("release_date") or album_data.get("release_date") or "")[:10],
            "bpm": bpm if bpm and bpm > 0 else None,
            "explicit": details.get("explicit_lyrics"),
            "composer": ", ".join(dict.fromkeys(str(c) for c in composers if c)),
            "primary_artist": (details.get("artist") or {}).get("name") or "",
            "is_single": bool(album_data) and _as_int(album_data.get("nb_tracks")) == 1,
        }
        self._cache[key] = result
        return dict(result)

    # -- iTunes ---------------------------------------------------------------
    def _itunes(self, song: Song) -> dict[str, Any]:
        title, artist = song.title, primary_artist(song)
        if not title:
            return {}
        term = " ".join(p for p in (artist, title, song.album or "") if p).strip()
        url = "https://itunes.apple.com/search?" + urlencode(
            {"term": term, "entity": "song", "limit": 10, "country": "US"}
        )
        data = self._fetch(url)
        best: dict[str, Any] | None = None
        best_score = 0.0
        for item in (data or {}).get("results") or [] if isinstance(data, dict) else []:
            if not isinstance(item, dict):
                continue
            duration_ms = item.get("trackTimeMillis")
            duration_s = float(duration_ms) / 1000.0 if duration_ms else None
            score = self._score_track(
                song,
                item.get("trackName"),
                item.get("artistName"),
                item.get("collectionName"),
                duration_s,
            )
            if score > best_score:
                best_score, best = score, item
        if best is None or best_score < 7.5:
            return {}
        # Copyright (℗...) vem do item de coleção no lookup, como no companion.
        copyright_text = str(best.get("collectionCopyright") or "")
        if not copyright_text and best.get("collectionId"):
            try:
                lookup = self._fetch(
                    "https://itunes.apple.com/lookup?"
                    + urlencode({"id": best["collectionId"], "entity": "song"})
                )
                for item in (lookup or {}).get("results") or [] if isinstance(lookup, dict) else []:
                    if isinstance(item, dict) and item.get("wrapperType") == "collection":
                        copyright_text = str(item.get("collectionCopyright") or "")
                        break
            except Exception:
                copyright_text = ""
        art_url = str(best.get("artworkUrl100") or "")
        if art_url:
            art_url = re.sub(r"/\d+x\d+bb\.(jpg|png)$", r"/1000x1000bb.\1", art_url)
            if "/1000x1000bb." not in art_url:
                art_url = art_url.replace("/100x100bb.", "/1000x1000bb.")
        album_title = str(best.get("collectionName") or "")
        return {
            "album": album_title,
            "album_match": (not song.album) or similarity(song.album, album_title) >= 0.5,
            "album_artist": best.get("artistName") or "",
            "genre": [best["primaryGenreName"]] if best.get("primaryGenreName") else [],
            "label": "",
            "cover_url": art_url,
            "track_number": best.get("trackNumber"),
            "total_tracks": best.get("trackCount"),
            "disc_number": best.get("discNumber"),
            "total_discs": best.get("discCount"),
            "date": str(best.get("releaseDate") or "")[:10],
            "explicit": best.get("trackExplicitness") == "explicit"
            or best.get("collectionExplicitness") == "explicit",
            "composer": best.get("composerName") or "",
            "copyright": copyright_text,
            "is_single": best.get("trackCount") == 1
            or "single" in str(best.get("collectionName") or "").lower(),
        }

    def _itunes_album_copyright(self, album: str, artist: str) -> str:
        """Linha ℗/© do álbum via pesquisa iTunes entity=album (como no companion)."""
        album = str(album or "").strip()
        if not album:
            return ""
        key = ("copyright", normalize_text(album), normalize_text(artist))
        if key in self._cache:
            return str(self._cache[key])
        term = " ".join(p for p in (str(artist or "").strip(), album) if p).strip()
        data = self._fetch(
            "https://itunes.apple.com/search?"
            + urlencode({"term": term, "entity": "album", "limit": 10, "country": "US"})
        )
        best: dict[str, Any] | None = None
        best_score = 0.0
        for item in (data or {}).get("results") or [] if isinstance(data, dict) else []:
            if not isinstance(item, dict):
                continue
            name_score = similarity(album, item.get("collectionName"))
            if name_score < 0.6:
                continue
            score = 3.0 * name_score
            if artist:
                score += 1.5 * similarity(artist, item.get("artistName"))
            if score > best_score:
                best_score, best = score, item
        copyright_text = _normalize_copyright(str(best.get("copyright") or "")) if best else ""
        self._cache[key] = copyright_text
        return copyright_text

    def _score_track(
        self, song: Song, title: Any, artist: Any, album: Any, duration_s: Any
    ) -> float:
        title_sim = similarity(song.title, title)
        artist_sim = similarity(primary_artist(song), artist)
        # Match estrito (como no companion, onde o Spotify ancora a
        # correspondência): sem título+artista+duração compatíveis, a fonte
        # externa não preenche nada — mais vale campo vazio que errado.
        if title_sim < 0.85 or artist_sim < 0.75:
            return 0.0
        if (
            duration_s
            and song.duration_seconds
            and abs(float(duration_s) - float(song.duration_seconds)) > 8
        ):
            return 0.0
        score = 5.0 * title_sim + 4.0 * artist_sim
        if song.album and album:
            score += 2.0 * similarity(song.album, album)
        score += _duration_bonus(duration_s, song.duration_seconds)
        return score

    @staticmethod
    def _join_names(contributors: Any, roles: set[str]) -> str:
        names: list[str] = []
        for contributor in contributors or []:
            if not isinstance(contributor, dict):
                continue
            if str(contributor.get("role") or "").strip().lower() in roles and contributor.get(
                "name"
            ):
                names.append(str(contributor["name"]))
        return ", ".join(dict.fromkeys(names))

    # -- MusicBrainz (compositor) ----------------------------------------------
    def _musicbrainz_composers(self, song: Song) -> str:
        title, artist = song.title, primary_artist(song)
        if not title or not artist:
            return ""
        key = (
            "mb-composers",
            normalize_text(title),
            normalize_text(artist),
            normalize_text(song.album),
        )
        if key in self._cache:
            return str(self._cache[key])
        headers = {"User-Agent": ENRICH_USER_AGENT}

        def mb_fetch(url: str) -> Any:
            # Rate-limit 1 req/s do MusicBrainz (como o companion) + retry
            # só em 503/429 transitórios, com pausa crescente.
            last_exc: Exception | None = None
            for attempt in range(3):
                with self._mb_lock:
                    wait = 1.1 - (time.time() - self._mb_last_request)
                    if wait > 0:
                        time.sleep(wait)
                    self._mb_last_request = time.time()
                    try:
                        return self._fetch(url, headers=headers)
                    except Exception as exc:
                        last_exc = exc
                if attempt == 2 or not any(code in str(last_exc) for code in ("503", "429")):
                    raise last_exc  # type: ignore[misc]
                time.sleep(1.2 * (attempt + 1))
            raise last_exc  # type: ignore[misc]  # pragma: no cover

        clean = lambda value: str(value).replace('"', " ")  # noqa: E731
        query = f'artist:"{clean(artist)}" AND recording:"{clean(title)}"'
        data = mb_fetch(
            "https://musicbrainz.org/ws/2/recording/?"
            + urlencode({"query": query, "fmt": "json", "limit": 5})
        )
        ranked: list[tuple[float, float, dict[str, Any]]] = []
        for candidate in (data or {}).get("recordings") or [] if isinstance(data, dict) else []:
            if not isinstance(candidate, dict):
                continue
            sim = similarity(title, candidate.get("title"))
            if sim < 0.8:
                continue
            length_s = (candidate.get("length") or 0) / 1000.0
            delta = (
                abs(length_s - song.duration_seconds)
                if length_s and song.duration_seconds
                else 999.0
            )
            if length_s and song.duration_seconds and delta > 15:
                continue  # duração incompatível: não buscar créditos da faixa errada
            ranked.append((sim, -delta, candidate))
        ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
        composers = ""
        for _, _, recording in ranked[:3]:
            if not recording.get("id"):
                continue
            detail = mb_fetch(
                f"https://musicbrainz.org/ws/2/recording/{recording['id']}?"
                + urlencode({"inc": "work-rels", "fmt": "json"})
            )
            for relation in (detail or {}).get("relations") or []:
                # Relações diretas de compositor no recording (quando existem).
                if (
                    isinstance(relation, dict)
                    and str(relation.get("type") or "").lower() in _COMPOSER_ROLES
                ):
                    direct_name = (relation.get("artist") or {}).get("name")
                    if direct_name:
                        composers = str(direct_name)
                        break
                work = relation.get("work") if isinstance(relation, dict) else None
                if not work or not work.get("id"):
                    continue
                work_data = mb_fetch(
                    f"https://musicbrainz.org/ws/2/work/{work['id']}?"
                    + urlencode({"inc": "artist-rels", "fmt": "json"})
                )
                names = [
                    (r.get("artist") or {}).get("name")
                    for r in (work_data or {}).get("relations") or []
                    if isinstance(r, dict) and str(r.get("type") or "").lower() in _COMPOSER_ROLES
                ]
                names = [n for n in names if n]
                if names:
                    composers = ", ".join(dict.fromkeys(str(n) for n in names))
                    break
            if composers:
                break
        self._cache[key] = composers
        return composers

    # -- LRCLIB (letra reserva) --------------------------------------------------
    def _lrclib_lyrics_and_language(self, song: Song) -> tuple[str, str | None]:
        title, artist = song.title, primary_artist(song)
        if not title:
            return "", None
        key = ("lrclib", normalize_text(title), normalize_text(artist), normalize_text(song.album))
        if key in self._cache:
            cached = self._cache[key]
            return cached if isinstance(cached, tuple) else (str(cached), None)
        headers = {"User-Agent": ENRICH_USER_AGENT}
        params: dict[str, Any] = {"track_name": title, "artist_name": artist}
        if song.album:
            params["album_name"] = song.album
        if song.duration_seconds:
            params["duration"] = song.duration_seconds
        lyrics = ""
        language: str | None = None
        try:
            data = self._fetch("https://lrclib.net/api/get?" + urlencode(params), headers=headers)
        except Exception:
            data = None  # 404 do /get não pode matar a etapa de /search abaixo
        if isinstance(data, dict) and not data.get("instrumental"):
            lyrics = _text(data.get("plainLyrics")) or (
                _strip_synced_lyrics(str(data.get("syncedLyrics") or ""))
            )
            language = _lang3(data.get("language"))
        if not lyrics:
            try:
                results = self._fetch(
                    "https://lrclib.net/api/search?"
                    + urlencode({"track_name": title, "artist_name": artist}),
                    headers=headers,
                )
            except Exception:
                results = None
            best: dict[str, Any] | None = None
            best_score = 0.0
            for item in results or [] if isinstance(results, list) else []:
                if not isinstance(item, dict) or item.get("instrumental"):
                    continue
                if (
                    song.duration_seconds
                    and item.get("duration")
                    and abs(float(item["duration"]) - song.duration_seconds) > 10
                ):
                    continue  # duração incompatível: letra de outra faixa, não
                score = similarity(title, item.get("trackName")) + similarity(
                    artist, item.get("artistName")
                )
                if song.album:
                    score += 0.5 * similarity(song.album, item.get("albumName"))
                if song.duration_seconds and item.get("duration"):
                    diff = abs(float(item["duration"]) - song.duration_seconds)
                    if diff <= 3:
                        score += 0.5
                    elif diff > 15:
                        score -= 0.5
                if score > best_score:
                    best_score, best = score, item
            if best is not None and best_score >= 1.2:
                lyrics = _text(best.get("plainLyrics")) or (
                    _strip_synced_lyrics(str(best.get("syncedLyrics") or ""))
                )
                language = _lang3(best.get("language"))
        self._cache[key] = (lyrics, language)
        return lyrics, language
