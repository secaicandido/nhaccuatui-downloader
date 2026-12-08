# Arquitetura

## Visão geral

```
usuário ──▶ cli.py (Typer/Rich)
                │
                ├─▶ config.Settings (NCT_*)
                ├─▶ client.NctClient ──────────▶ www.nhaccuatui.com (páginas)
                │        └─ stream()/get_bytes() ▶ *.nct.vn (CDN de mídia)
                ├─▶ extractor.NctExtractor
                │      └─ nuxt.parse_nuxt_data() (devalue __NUXT_DATA__)
                └─▶ downloader.Downloader
                       ├─ download direto (.part + Range + os.replace)
                       ├─ HLS via ffmpeg (subprocesso, lista de args)
                       └─ metadata.embed_metadata() (mutagen, opcional)
```

## Camadas e responsabilidades

| Módulo | Responsabilidade | Não faz |
|---|---|---|
| `urls.py` | Validar host do NCT, classificar `/song/ /bai-hat/ /video/ /playlist/ /album/`, extrair chave | Acessar rede |
| `nuxt.py` | Descompactar `__NUXT_DATA__` (array plano devalue → árvore), iterar nós tolerando ciclos | Interpretar música |
| `extractor.py` | Escolher o objeto da música **pela chave**, montar `Song.streams`, playlists, busca; fallbacks HTML | Baixar arquivos |
| `client.py` | HTTP com timeout/retry, tradução de status para exceções, cookie opcional do usuário | Decidir qualidade |
| `downloader.py` | Orquestrar extração → seleção → destino seguro → transferência → pós-processamento | Parsear HTML |
| `metadata.py` | Embed completo: ID3v2.3 (MP3), Vorbis (FLAC/Ogg), tags MP4 (M4A) — best-effort | Buscar metadados |
| `enrich.py` | Fill-only-missing via Deezer/iTunes/MusicBrainz/LRCLIB (match conservador + cache) | Sobrescrever dados do NCT |
| `export.py` | Resolver lista (música/playlist/chart) → links por qualidade com fallback; formatar copiar/TXT-IDM/JSON | Baixar arquivos ou usar backend de terceiros |
| `web/app.py` | Rotas FastAPI (`/api/search`, `/api/preview`, `/api/export`, `/api/jobs`, SSE, `/api/files`) e serving do frontend | Lógica de download (delega ao Downloader) |
| `web/jobs.py` | Jobs em threads com snapshot de progresso thread-safe + cancelamento | Parse HTTP (usa extractor/client existentes) |
| `web/static/` | Frontend vanilla (sem build): preview, opções, progresso SSE, histórico | — |
| `cli.py` | UX: comandos, tabelas, progresso, JSON, códigos de saída | Regra de negócio |
| `utils.py` | Sanitização de nomes, templates de saída, extensão, durações | Rede/IO |

## Decisões importantes

### 1. Seleção por chave (não "primeira URL da página")
Páginas de música do NCT embutem a fila/relacionadas: há **vários** MP3s no
payload. O objeto principal é identificado por `key == chave_extraida_da_URL`
e os streams vêm de `streamURL[]` (`download` preferido a `stream`), com
tamanhos de `qualityDownload[]`. Verificado ao vivo contra
`www.nhaccuatui.com/song/<chave>`.

### 2. Qualidade `best` nunca entrega VIP silenciosamente
`select_stream(..., "best")` escolhe o maior bitrate **não-VIP**. Se a
preferência explícita for uma qualidade VIP, a requisição é feita com a
sessão do próprio usuário (se configurada) e o servidor decide (401/403 →
erro claro). Nenhum bypass de paywall é implementado.

### 3. Retomada e atomicidade
Download escreve em `<destino>.mp3.part`; retomada usa `Range` quando o
`.part` existe e o servidor responde `206` (se responder `200`, recomeça).
Ao concluir com o tamanho esperado, `os.replace()` promove atomicamente.
Falha no meio preserva o `.part` para a próxima execução.

### 4. HLS
`.m3u8` exige `ffmpeg` no PATH; a conversão usa `ffmpeg -y -i <url> -c copy`
em arquivo temporário promovido só em caso de sucesso. Sem ffmpeg, erro
acionável em português (nada de `.ts` solto disfarçado de MP3).

### 5. Erros como valores em lote, exceções no núcleo
`Downloader.download_song` retorna `SongDownloadResult(status="failed", error=...)`
para falhas esperadas, permitindo que playlists continuem. URLs inválidas e
templates perigosos falham antes de qualquer rede.

## Fluxo de uma playlist

`get_playlist`/`get_chart` (mesmo `_get_collection`): payload Nuxt → dicts com `listSong/listSongs/songs/tracks`
(ordem preservada, deduplicado por chave) → fallback: todos os song-dicts →
fallback: hrefs `/song/` e `/bai-hat/` da página. Cada item vira
`download_song(index=i, parent_dir=<pasta/Nome da Playlist>)`.

## Fluxo "listar e exportar" (estilo nct.phanmem.me)

`export.resolve_listing` reutiliza `get_song` por faixa: pede a qualidade
escolhida e, se ela não existir/VIP, cai para a melhor não-VIP **daquela
faixa** (falhas viram entradas com `error`, sem interromper a lista).
`format_copy_text`/`format_idm_text` apenas formatam o `Listing` já
resolvido — nenhum backend de terceiros é consultado. URLs assinadas são
de curta duração: exporte e use logo (o download direto também renova o
link uma vez em caso de 403).
