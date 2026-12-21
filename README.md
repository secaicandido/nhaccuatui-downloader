# 🎵 NhacCuaTui Downloader

![CI](https://github.com/secaicandido/nhaccuatui-downloader/actions/workflows/ci.yml/badge.svg)
[![Version](https://img.shields.io/github/v/tag/secaicandido/nhaccuatui-downloader?label=version)](https://github.com/secaicandido/nhaccuatui-downloader/releases)
![Python](https://img.shields.io/badge/Python-3.10%2B-blue)
![License: MIT](https://img.shields.io/badge/License-MIT-green)

CLI, biblioteca Python e UI web local para baixar **músicas, vídeos,
álbuns, playlists e charts do [NhacCuaTui](https://www.nhaccuatui.com)** —
com retomada de download, escolha de qualidade (128/320 kbps/lossless),
metadados completos embutidos, enriquecimento automático e saída limpa
para scripts (tabela, JSON, copiar links, TXT para IDM).

> **Uso responsável:** baixa apenas conteúdo que tens o direito de baixar
> (licença compatível, gravação própria, domínio público) ou que esteja
> publicamente acessível para uso pessoal, conforme os termos do
> NhacCuaTui e a lei local. O projeto **não contorna VIP, login, CAPTCHA
> nem DRM**. Detalhes de segurança: [docs/SECURITY.md](https://github.com/secaicandido/nhaccuatui-downloader/blob/main/docs/SECURITY.md).

## ▶️ Quickstart (30 segundos)

```bash
git clone https://github.com/secaicandido/nhaccuatui-downloader.git
cd nhaccuatui-downloader
./run.sh --help
./run.sh download "https://www.nhaccuatui.com/song/kw18GUIa7Mxb" --quality 320
./run.sh info <URL>
./run.sh search "nome da música"
./run.sh web                      # UI local em http://127.0.0.1:8000
```

O `./run.sh` cria a `.venv/` e instala tudo na primeira vez — não é
preciso activar nada à mão. Alternativas: `source .venv/bin/activate`
e usar `nhaccuatui-downloader …`, ou `python main.py …` com a venv activa.
Problemas? Veja [docs/TROUBLESHOOTING.md](https://github.com/secaicandido/nhaccuatui-downloader/blob/main/docs/TROUBLESHOOTING.md).

## ✨ Funcionalidades

- 🎧 **Música e vídeo** por URL antiga (`/bai-hat/…`, `/video/…`) ou nova
  (`/song/…`, incluindo a chave solta) — e **playlists, álbuns e charts**
  completos, em subpasta com título e ficheiros numerados.
- 🔊 **Qualidades** `128`, `320`, `lossless` ou `best` (maior qualidade
  **não-VIP** disponível; VIP só com a tua própria sessão `NCT_COOKIE`).
- ⏯️ **Retomada**: escrita em `.part` com `Range` e promoção atómica;
  link expirado (403) é renovado automaticamente uma vez.
- 🏷️ **Metadados embutidos por padrão** (MP3 ID3v2.3, FLAC/Ogg Vorbis,
  M4A/MP4): título, artistas, álbum, data oficial, género, compositor,
  ISRC, BPM, letra, capa convertida para JPEG, etc. Desliga com
  `--no-embed-metadata`.
- 🔎 **Enriquecimento automático** (`--no-enrich` desliga): preenche só o
  que falta (compositor, ISRC, BPM, letra reserva…) via Deezer/iTunes/
  MusicBrainz/LRCLIB com match conservador — sem enviar o teu cookie NCT.
- 📋 **Listar/exportar sem baixar**: `list` em tabela, JSON, texto para
  copiar ou **TXT para o IDM**; busca por tipo (faixas/álbuns/playlists).
- 🌐 **UI web local** (`./run.sh web`): pesquisar com capas, preview da
  lista, downloads com progresso ao vivo (SSE), cancelar, histórico e
  download dos ficheiros resultantes. API JSON em `/api/*`.
- 📥 **Lote**: várias URLs ou ficheiro (`--from-file`); paralelo com `-j`.
- 🐳 **Docker** com ffmpeg incluído (para streams HLS `.m3u8`).

## 🚀 Instalação

Requer **Python 3.10+** (`ffmpeg` no PATH só para conteúdo HLS).

```bash
pipx install nhaccuatui-downloader        # quando publicado no PyPI
# — ou, a partir do código-fonte:
git clone https://github.com/secaicandido/nhaccuatui-downloader.git
cd nhaccuatui-downloader
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e .
```

Comandos depois de instalar: `nhaccuatui-downloader` e o alias `nct-download`.

## 📖 Uso essencial

```bash
nhaccuatui-downloader download "https://www.nhaccuatui.com/song/kw18GUIa7Mxb" --quality 320
nhaccuatui-downloader download kw18GUIa7Mxb                      # chave solta também serve
nhaccuatui-downloader playlist "https://www.nhaccuatui.com/playlist/<slug>-<chave>" -o ~/Music/VPop
nhaccuatui-downloader chart    "https://www.nhaccuatui.com/chart/1-5-d352-2025"
nhaccuatui-downloader list     "https://www.nhaccuatui.com/album/<slug>-<chave>" --format txt   # TXT p/ IDM
nhaccuatui-downloader info     <URL> --json | jq .title
nhaccuatui-downloader search   "Museu" --type all       # faixas (padrão), album, playlist
nhaccuatui-downloader download --from-file examples/urls.txt --dry-run
nhaccuatui-downloader web --port 9000 --no-open
```

Opções de `download` (as restantes seguem o mesmo padrão; ver `--help`):

| Opção | Padrão | Descrição |
|---|---|---|
| `-o, --output` | `~/Music/NhacCuaTui` | Pasta de saída |
| `-q, --quality` | `best` | `best`, `128`, `320`, `lossless` |
| `--overwrite` | off | Substitui existentes (sem isto, salta os já existentes) |
| `--embed-metadata` / `--no-…` | on | Metadados embutidos no ficheiro |
| `--enrich` / `--no-enrich` | on | Completar metadados via fontes públicas |
| `--lyrics` | off | Letra também em `<nome>.lyrics.txt` |
| `-t, --template` | conforme o tipo | `{artist} {title} {album} {key} {index:02d}` |
| `-j, --workers` | `1` | Downloads paralelos (sê gentil: 1–3) |
| `--from-file` | — | Ficheiro com URLs (uma por linha, `#` comenta) |
| `--delay` | `0` (`chart`: `1`) | Pausa entre faixas sequenciais |
| `--dry-run` | off | Mostra destinos sem baixar |
| `--quiet` / `--no-progress` | off | Saída mínima, boa para scripts |

Códigos de saída: `0` sucesso · `1` uma ou todas as URLs falharam · `2` uso inválido.

**Configuração:** copie [.env.example](https://github.com/secaicandido/nhaccuatui-downloader/blob/main/.env.example) e ajuste `NCT_*`
(`NCT_OUTPUT_DIR`, `NCT_QUALITY`, `NCT_WORKERS`, `NCT_RETRIES`,
`NCT_TIMEOUT`, `NCT_USER_AGENT` e, só para a tua própria conta, `NCT_COOKIE`).

## 🧩 Uso como biblioteca

```python
from pathlib import Path

from nhaccuatui_downloader import (
    DownloadOptions, Downloader, NctClient, NctExtractor, normalize_input, select_stream,
)

with NctClient() as client:
    extractor = NctExtractor(client)
    song = extractor.get_song(normalize_input("https://www.nhaccuatui.com/song/kw18GUIa7Mxb"))
    stream = select_stream(song.streams, "320")

    downloader = Downloader(extractor, client,
        DownloadOptions(output_dir=Path.home() / "Music" / "NhacCuaTui", quality="best"))
    result = downloader.download_url("https://www.nhaccuatui.com/song/kw18GUIa7Mxb")
    print(result.status, result.path)
```

## ⚙️ Como funciona (resumo)

O site é um SPA Nuxt com os dados em `__NUXT_DATA__`. O extractor
descompacta o payload e encontra a música **pela chave** (a página contém
também fila/relacionadas), lê `streamURL`/`qualityDownload` respeitando a
marca VIP e, se o formato mudar, cai para JSON-LD → `og:audio` → tags de
media → varredura. O download usa `.part` + `Range` + `os.replace()`.
Detalhes e decisões: [docs/ARCHITECTURE.md](https://github.com/secaicandido/nhaccuatui-downloader/blob/main/docs/ARCHITECTURE.md).

## 🐳 Docker

```bash
docker build -t nhaccuatui-downloader .
docker run --rm -v "$HOME/Music/NhacCuaTui:/downloads" nhaccuatui-downloader \
  download "https://www.nhaccuatui.com/song/kw18GUIa7Mxb" -o /downloads
```

## 🛠️ Desenvolvimento

```bash
pip install -e ".[dev]"
make check        # lint + testes com cobertura (meta: 70%) — a porta do CI
```

Branches curtas a partir de `main`, Conventional Commits, SemVer com
fonte única em `pyproject.toml` e release por tag `v*`: ver
[CONTRIBUTING.md](CONTRIBUTING.md). A CI corre lint, testes em
Python 3.10–3.13 e build de wheel/sdist. Mudanças por versão:
[CHANGELOG.md](CHANGELOG.md).

## 📁 Estrutura

```
nhaccuatui-downloader/
├── src/nhaccuatui_downloader/
│   ├── cli.py          # comandos Typer: download, playlist, chart, list, info, search, web
│   ├── client.py       # HTTP (httpx): páginas, streams, retries
│   ├── config.py       # Settings a partir de NCT_*
│   ├── downloader.py   # streaming + retomada (.part) + HLS/ffmpeg
│   ├── extractor.py    # Nuxt → JSON-LD → og:audio → regex; qualidade
│   ├── enrich.py       # metadados externos fill-only-missing + cache
│   ├── export.py       # list/export: copiar, TXT p/ IDM, JSON
│   ├── metadata.py     # embed ID3/Vorbis/MP4 (mutagen)
│   ├── nuxt.py         # descompactação do __NUXT_DATA__ (devalue)
│   ├── urls.py         # validação de host e classificação de URLs
│   ├── models.py       # Song, StreamOption, PlaylistInfo, SearchResult…
│   ├── utils.py        # nomes seguros, templates, durações
│   ├── exceptions.py   # hierarquia de erros
│   └── web/            # FastAPI + jobs SSE + frontend estático sem build
├── tests/              # pytest offline (MockTransport + fixtures sintéticas)
├── docs/               # ARCHITECTURE · SECURITY · TROUBLESHOOTING
├── examples/           # urls.txt de exemplo
└── .github/workflows/  # CI (lint + testes + build) e Release por tag v*
```

## 📄 Licença

MIT — veja [LICENSE](LICENSE) (© 2026 secaicandido). Projeto não oficial,
sem afiliação com o NhacCuaTui/NCT Corp.
