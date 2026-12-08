# Changelog

Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/).

## [Unreleased]

### Adicionado

- Organização do repositório: templates de issue/PR, Dependabot,
  `.editorconfig`/`.gitattributes`, `CODE_OF_CONDUCT.md`, workflow de
  release por tag `v*` (artefactos no GitHub, sem PyPI) e tags/releases
  retroactivas `v0.1.0`–`v0.7.0`.

### Corrigido

- Versão com fonte única (`pyproject.toml`, lida via `importlib.metadata`) —
  removidos os hardcodes em `__init__.py`/`enrich.py`; badge de CI e URLs
  públicas do README/`pyproject.toml` corrigidos.

## [0.8.0] - 2026-12-08

### Adicionado/Corrigido (metadados pedidos pelo utilizador)

- **Artista do álbum**: gravado a partir do álbum declarado (dict do álbum/
  coleção) ou de álbum confirmado nas fontes; em downloads por álbum, o
  contexto da coleção (artista declarado) preenche TPE2/albumartist — nunca
  derivado dos artistas participantes da faixa.
- **Nº do disco**: TPOS/discnumber/disctotal das fontes (match estrito) e
  1/1 por contexto ao baixar álbuns.
- **Copyright/Publisher**: TCOP a partir do copyright do álbum no iTunes
  (pesquisa entity=album, padrão do companion), com síntese `℗ ano label`
  só em álbum confirmado; TPUB = label editorial ou editora NCT.
- Matching de títulos ignora qualificadores entre parênteses e “feat.”;
  MusicBrainz com espaçamento de 1.1s entre pedidos.

## [0.7.1] - 2026-12-08

### Corrigido (auditoria de metadados contra o padrão do companion)

- Álbum, posição no álbum/disco, artista-do-álbum, label e capa externos só
  entram quando o álbum da fonte confere fortemente com o álbum conhecido
  do NCT — sem álbum conhecido, esses campos ficam ausentes em vez de
  importados de uma compilação/lançamento errado (ex.: “Most Wanted, Vol. 2”
  em vez da banda sonora certa). Campos da faixa (compositor, ISRC, BPM,
  explicit, letra, data oficial) mantêm o match estrito título/artista/duração.
- MusicBrainz com retry (3 tentativas) em 503 transitórios.

## [0.7.0] - 2026-12-08

### Corrigido (metadados, padrão companion do spotify-downloader)

- **Artista-do-álbum**: já não é derivado do primeiro artista participante —
  só é gravado quando o álbum o declara ou quando o álbum da fonte confere
  fortemente; desconhecido fica ausente em vez de errado.
- **Capa**: as capas do NCT são WebP com extensão `.jpg` (invisíveis em
  muitos players) — agora são convertidas para JPEG ao embutir (Pillow),
  com fallback _1000 → _300 no download da capa.
- **Data de lançamento**: a data oficial (iTunes/Deezer, match estrito) vai
  para TDRC e a data do NCT fica em TDOR quando difere.
- **Copyright e label separados**: TCOP vem do `collectionCopyright` do
  iTunes (lookup); TPUB usa o label editorial (Deezer) antes da
  distribuidora/editora do NCT.
- **Letra**: endpoint Graph `/song/lyric/detail?songKey=` como fonte NCT e
  LRCLIB resiliente por etapa (um 404 no `/get` já não mata o `/search`);
  idioma real da fonte (ex.: `pt`→`por`) em vez de `vie` fixo.
- **Compositor**: MusicBrainz aceita também relações diretas no recording e
  rejeita durações incompatíveis; Deezer/iTunes com matching estrito.

## [0.6.1] - 2026-12-08

### Corrigido (padrão de metadados do companion do spotify-downloader)

- **Embed com folha limpa**: MP3/FLAC/M4A são carimbados com tags novas —
  as pré-existentes no ficheiro do NCT (TALB “NhacCuaTui.com”, TENC,
  copyright/encodedby, comentários Vorbis) já não sobrevivem nem se misturam
  com os nossos valores.
- **Enriquecimento estrito**: Deezer/iTunes só aceitam candidatos com
  título ≥0.85, artista ≥0.75 e duração compatível (≤8s); MusicBrainz e
  LRCLIB rejeitam durações incompatíveis. Posição no álbum/disco só é
  preenchida quando o álbum da fonte confere com o álbum conhecido
  (similaridade ≥0.8) — nunca mais álbum/faixa de um lançamento errado.
- **Idioma da letra real**: o idioma vem da fonte da letra (LRCLIB, ex.:
  `pt` → `por`) e, sem fonte, fica `und` em vez de “vie” fixo.
- Artista-do-álbum gravado como lista (uma fonte “A, B” vira dois valores).

## [0.6.0] - 2026-12-08

### Adicionado

- **Capas nos resultados da UI**: thumbnails (_300) de faixas, álbuns e
  playlists na pesquisa agrupada e na lista de preview (API passa a incluir
  `image_url` nas faixas e nas entradas de preview; downloads continuam a
  usar a capa _1000 embutida nos metadados).
- **Sugestões de pesquisa**: ao focar/escrever na caixa de pesquisa, a UI
  mostra termos em tendência (`/api/v3/search/top-key/list`) e artistas
  correspondentes com capa e nº de faixas (secção `artists` do search/all),
  via novo endpoint `GET /api/suggestions`.

## [0.5.0] - 2026-12-08

### Adicionado

- **Pesquisa tipada** (faixas, álbuns e playlists da plataforma) via Graph API
  (`POST /api/v3/search/all`, o mesmo endpoint da pesquisa do site):
  `extractor.search_all()` devolve `SearchOutcome` com secções separadas, com
  fallback para a pesquisa SSR de faixas se a Graph falhar.
- **UI web**: seletor de tipo na pesquisa (Tudo/Faixas/Álbuns/Playlists) e
  resultados agrupados; `GET /api/search?type=all|song|album|playlist`
  (mantendo `results` = faixas por compatibilidade).
- **CLI**: `search --type song|album|playlist|all` com tabelas agrupadas ou
  JSON por secção (o padrão continua a ser só faixas).

## [0.4.2] - 2026-12-08

### Corrigido

- **Álbuns/playlists/charts cujo SSR vem truncado** (ex.: álbum
  `7JTFGEzVIAVH` “Museu”, que só via o título): o extrator agora cai para a
  **Graph API do próprio NCT** (`/api/v1/playlist/detail/{key}`,
  `/api/v1/playlist/charts/{key}`, `/api/v1/song/detail/{key}` — os mesmos
  endpoints que o site usa no browser, com os headers do interceptor web;
  sem assinatura X-sign, que estes endpoints de leitura não exigem).
- O dict-meta da coleção (key == chave do álbum/chart) já não é contado como
  uma “música” da lista.
- Entradas de stream já não são filtradas pelo campo `status` (na Graph API,
  128/320 vêm com `status: 1` e funcionam; a disponibilidade é validada no
  download, com refresh de link em 403).
- `Settings.from_env()` sem `NCT_OUTPUT_DIR` devolvia um `member_descriptor`
  em vez do `Path` padrão (quebrava a web/CLI sem a variável definida).

## [0.4.1] - 2026-12-08

### Corrigido

- Comando `web`: o browser abre ~1s depois do arranque (servidor já a escutar),
  o terminal mostra que deve ficar aberto enquanto a UI é usada, e uma porta
  em uso termina com erro amigável em português (exit 1, sem traceback) em vez
  de `ERR_CONNECTION_REFUSED` silencioso no browser.

## [0.4.0] - 2026-12-08

### Adicionado

- **UI web** (`nhaccuatui-downloader web`, padrão `127.0.0.1:8000`): FastAPI +
  frontend estático sem build — pesquisar, preview da lista com qualidade/tamanho
  por faixa, criar jobs de download com progresso ao vivo (SSE), cancelar,
  histórico, download dos ficheiros resultantes, copiar links e TXT para IDM.
- API JSON: `/api/health`, `/api/search`, `/api/preview`, `/api/export`,
  `/api/jobs` (+ SSE em `/api/jobs/{id}/events`) e serving seguro de ficheiros
  apenas dentro da pasta de saída configurada.
- Jobs correm o mesmo `Downloader` da CLI em threads próprias (progresso,
  retomada, refresh de link, embed/enrich por padrão).

## [0.3.1] - 2026-12-08

### Adicionado

- `run.sh`: arranque em 1 comando — cria `.venv/` e instala o projeto sozinho na primeira vez (`./run.sh download <URL>`).
- `main.py` na raiz: `python main.py <comando>` a partir da pasta do projeto (com a venv ativada).
- README com seção "Rodar em 30 segundos" e troubleshooting para `comando não encontrado` / dependências do Python do sistema.

## [0.3.0] - 2026-12-08

### Adicionado (metadados completos, como no spotify-downloader)

- **Embed por padrão** (`--no-embed-metadata` desliga): MP3 recebe ID3v2.3 com
  título, artistas, artista do álbum, álbum, data, faixa/disco (posição na
  coleção ou no álbum), gênero, compositor, selo/editora, ISRC, BPM, idioma,
  letra (USLT), capa, URL-fonte (WOAS/COMM) e TXXX (NCT_KEY, ARTISTS, EXPLICIT).
  FLAC/Ogg recebem comentários Vorbis (+picture) e M4A/MP4, tags MP4 equivalentes.
- **Enriquecimento fill-only-missing** (`--no-enrich` desliga) via Deezer, iTunes,
  MusicBrainz (compositor) e LRCLIB (letra reserva), com match conservador por
  título/artista/duração e cache — espelhando o `enrich_metadata` do companion
  do spotify-downloader, sem sobrescrever dados do NCT. Chamadas externas usam
  cliente separado, **sem o cookie do NCT**.
- **Extração NCT mais rica**: lista de artistas (`artist[]`), artista do álbum,
  editora (`provider`), gênero, `dateRelease` normalizada (ms → YYYY-MM-DD) e
  capa em alta (`_300` → `_1000`; `bgImage` como reserva).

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
