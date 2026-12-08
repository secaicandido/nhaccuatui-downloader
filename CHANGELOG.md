# Changelog

Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/).

## [0.1.0] - 2026-12-08

### Adicionado

- CLI (`download`, `playlist`, `info`, `search`) com Typer/Rich em português.
- Extrator do payload Nuxt (`__NUXT_DATA__`) selecionando a música **pela chave**,
  com fallbacks JSON-LD, `og:audio`, tags de mídia e regex.
- Suporte a URLs antigas (`/bai-hat/`, `/video/`), novas (`/song/`) e chave solta.
- Playlists/álbuns com subpasta, numeração, deduplicação e paralelismo opcional.
- Qualidades 128/320/lossless com regra `best` apenas não-VIP.
- Download com retomada (`.part` + `Range`), promoção atômica, retries com backoff.
- HLS (.m3u8) via ffmpeg com erro acionável quando ausente.
- Metadados ID3 opcionais (capa incluída) e salvamento de letra (`.lyrics.txt`).
- Configuração por `NCT_*` (`.env.example`), Docker, CI (3.10–3.13) e docs de
  arquitetura/segurança.
- Suíte offline com fixtures sintéticas do formato Nuxt/playlist/JSON-LD.
