# Changelog

Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/).

## [0.2.0] - 2026-12-08

### Adicionado (paridade com nct.phanmem.me v2.1, de forma nativa)

- **Charts**: URLs `/chart/<slug>` (ex.: `/chart/1-5-d352-2025`) em `download`, comando `chart`, `info` e `list`; playlists legadas `/me/create/<slug>` também são aceitas.
- **Comando `list`**: resolve música/playlist/chart em tabela com qualidade e tamanho por faixa, `--format copy` (links para colar no IDM), `--format txt` (arquivo `nct-<álbum>-<qualidade>-<timestamp>.txt` para IDM: Tasks → Import → From Text File) e `--format json`. Qualidade pedida tem fallback por faixa para a melhor não-VIP (como na referência), com contagem de itens sem link.
- **`--delay`**: pausa entre faixas em downloads sequenciais de coleção (chart usa 1s por padrão).
- **Refresh de link expirado**: ao receber 403 de um stream (URL assinada vencida), a página é resolvida de novo uma vez e o download é repetido com o link novo.

### Corrigido

- `info` com URL inválida agora imprime erro amigável (exit 1) em vez de traceback.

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
