# 🎵 NhacCuaTui Downloader

![Python](https://img.shields.io/badge/Python-3.10%2B-blue) ![License: MIT](https://img.shields.io/badge/License-MIT-green) ![CI](https://github.com/actions/workflow/status/placeholder/ci/badge.svg)

CLI e biblioteca Python para baixar **músicas, vídeos e playlists/álbuns do [NhacCuaTui](https://www.nhaccuatui.com)**, com retomada de download, seleção de qualidade (128/320 kbps/lossless), metadados ID3 opcionais e saída limpa para scripts.

> ⚠️ **Aviso sobre direitos autorais:** baixe apenas conteúdo que você tem o direito de baixar (ex.: música sob licença que permite, gravação própria, domínio público) ou que esteja publicamente acessível para uso pessoal conforme os Termos do NhacCuaTui e a lei local. Este projeto **não contorna VIP, login, CAPTCHA nem DRM**: se uma qualidade é VIP, ele avisa e para — a menos que você forneça a *sua própria* sessão (`NCT_COOKIE`) para conteúdo ao qual sua conta já tem acesso.

## ✨ Recursos

- 🎧 **Música e vídeo** por URL antiga (`/bai-hat/...html`, `/video/...`) ou nova (`/song/...`, aceita até a chave solta, ex.: `kw18GUIa7Mxb`);
- 📂 **Playlists e álbuns** completos, em subpasta com o título, arquivos numerados (`01 - Artista - Título.mp3`);
- 🔊 **Qualidades** `128`, `320`, `lossless` ou `best` (maior qualidade **não-VIP** disponível);
- ⏯️ **Retomada**: baixa para `.part` e continua com `Range` se cair — nada de recomeçar do zero;
- 🏷️ **Metadados opcionais**: ID3 (título/artista/álbum/capa) com `--embed-metadata` e letra em `.lyrics.txt` com `--lyrics`;
- 🔎 **Busca** integrada e **`info`** com JSON para automação;
- 📥 **Lote**: várias URLs na linha de comando ou em arquivo (`--from-file`);
- 🐳 **Docker** com ffmpeg (para streams HLS `.m3u8`) pronto para usar;
- 🧪 **Testes offline** com fixtures sintéticas (nenhum teste padrão precisa de rede).

## 🚀 Instalação

Requer **Python 3.10+**.

```bash
# Opção A — pipx (recomendado para ferramentas CLI)
pipx install nhaccuatui-downloader   # quando publicado; a partir do código-fonte, veja a Opção B

# Opção B — do código-fonte (clonando este repositório)
git clone <url-deste-repo> nhaccuatui-downloader
cd nhaccuatui-downloader
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e .
```

Comandos disponíveis depois de instalar: `nhaccuatui-downloader` (principal) e o alias `nct-download`.

Opcional: `ffmpeg` no PATH só é necessário para conteúdo entregue como HLS (`.m3u8`).

## 📖 Como usar

```bash
# Música única → ~/Music/NhacCuaTui/ (padrão)
nhaccuatui-downloader download "https://www.nhaccuatui.com/song/kw18GUIa7Mxb"

# Aceita URL antiga e chave solta
nhaccuatui-downloader download "https://www.nhaccuatui.com/bai-hat/de-danh-cho-em-...-kw18GUIa7Mxb.html"
nhaccuatui-downloader download kw18GUIa7Mxb

# Playlist/álbum completo (subpasta + numeração)
nhaccuatui-downloader download "https://www.nhaccuatui.com/playlist/<slug>-<chave>"
nhaccuatui-downloader playlist "https://www.nhaccuatui.com/album/<slug>-<chave>"

# Qualidade, pasta, metadados e letra
nhaccuatui-downloader download <URL> --quality 320 -o ~/Music/VPop
nhaccuatui-downloader download <URL> --embed-metadata --lyrics

# Só ver o que viria, sem baixar nada
nhaccuatui-downloader download <URL> --dry-run

# Lote a partir de arquivo (uma URL por linha, # comenta)
nhaccuatui-downloader download --from-file examples/urls.txt

# Informações (tabela ou JSON para scripts)
nhaccuatui-downloader info <URL>
nhaccuatui-downloader info <URL> --json | jq .title

# Buscar no site
nhaccuatui-downloader search "để dành cho em" --limit 5
```

### Opções de `download`

| Opção | Padrão | Descrição |
|---|---|---|
| `-o, --output` | `~/Music/NhacCuaTui` | Pasta de saída |
| `-q, --quality` | `best` | `best`, `128`, `320`, `lossless` |
| `--overwrite` | off | Substitui existentes (sem isso, pula o que já existe) |
| `--embed-metadata` | off | Grava ID3 (título/artista/álbum/capa) no MP3 |
| `--lyrics` | off | Salva a letra em `<nome>.lyrics.txt` |
| `-t, --template` | conforme o tipo | `{artist} {title} {album} {key} {index:02d}` |
| `-j, --workers` | `1` | Downloads paralelos em playlists (seja gentil: 1–3) |
| `--from-file` | — | Arquivo com URLs |
| `--dry-run` | off | Resolve e mostra destinos, sem baixar |
| `--quiet` / `--no-progress` | off | Saída mínima / sem barra (bom para scripts) |

Códigos de saída: `0` sucesso · `1` uma ou todas as URLs falharam (playlists continuam nos demais itens) · `2` uso inválido.

### Configuração por ambiente

Copie [.env.example](.env.example) e ajuste: `NCT_OUTPUT_DIR`, `NCT_QUALITY`, `NCT_WORKERS`, `NCT_RETRIES`, `NCT_TIMEOUT`, `NCT_USER_AGENT` e, **somente para conteúdo da sua própria conta**, `NCT_COOKIE` (cookie da sua sessão do navegador — nunca compartilhe esse valor).

## 🧩 Uso como biblioteca

```python
from pathlib import Path

from nhaccuatui_downloader import (
    DownloadOptions, Downloader, NctClient, NctExtractor, normalize_input, select_stream,
)

with NctClient() as client:
    extractor = NctExtractor(client)

    # Só metadados + escolha de qualidade:
    song = extractor.get_song(normalize_input("https://www.nhaccuatui.com/song/kw18GUIa7Mxb"))
    stream = select_stream(song.streams, "320")

    # Download completo:
    downloader = Downloader(
        extractor, client,
        DownloadOptions(output_dir=Path.home() / "Music" / "NhacCuaTui", quality="best"),
    )
    result = downloader.download_url("https://www.nhaccuatui.com/song/kw18GUIa7Mxb")
    print(result.status, result.path)
```

## ⚙️ Como funciona

O site atual é um SPA Nuxt: a página já traz os dados embutidos em `__NUXT_DATA__`. O extrator (detalhes em [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)):

1. **descompacta o payload Nuxt** e encontra o objeto da música **pela chave** — a página também contém fila/relacionadas, então "primeira URL MP3 da página" baixaria a música errada;
2. lê `streamURL` (128/320, campo `download` quando existe) e `qualityDownload` (tamanho por qualidade), respeitando a marca VIP;
3. se esse formato mudar, cai para JSON-LD → meta tags `og:audio` → tags `<audio>/<source>` → varredura de URLs.

O download usa streaming com arquivo `.part`, retomada via `Range`, promoção atômica (`os.replace`) e (para HLS) conversão com `ffmpeg -c copy`.

## 🐳 Docker

```bash
docker build -t nhaccuatui-downloader .
docker run --rm -v "$HOME/Music/NhacCuaTui:/downloads" nhaccuatui-downloader \
  download "https://www.nhaccuatui.com/song/kw18GUIa7Mxb" -o /downloads
```

## 🛠️ Desenvolvimento

```bash
pip install -e ".[dev]"
make test        # pytest (offline)
make lint        # ruff
make coverage    # cobertura (meta: 70%)
```

Ver [CONTRIBUTING.md](CONTRIBUTING.md). A CI roda lint + testes em Python 3.10–3.13 e gera wheel/sdist.

## ❓ Problemas frequentes

| Sintoma | O que fazer |
|---|---|
| `Conteúdo não encontrado (404)` | A música foi removida do catálogo ou a chave está errada. Confira a URL no navegador. |
| `Todas as qualidades desta música são VIP` | Esperado: a qualidade só existe para assinantes. Use `--quality 128` se houver versão pública, ou a sua sessão via `NCT_COOKIE` para conteúdo da sua conta. |
| `Não foi possível extrair o stream` | O site mudou o HTML. Rode `info <URL> --json`, ajuste `NCT_USER_AGENT` se houver bloqueio, e abra uma issue com a saída (sem URLs assinadas/cookie). |
| `requer ffmpeg` | Instale: `sudo apt install ffmpeg` (Linux), `brew install ffmpeg` (macOS) ou baixe em ffmpeg.org. |
| Download parou no meio | Rode o mesmo comando de novo: o `.part` é retomado automaticamente. Use `--overwrite` para recomeçar. |

## 📁 Estrutura

```
nhaccuatui-downloader/
├── src/nhaccuatui_downloader/
│   ├── cli.py          # comandos Typer: download, playlist, info, search
│   ├── client.py       # HTTP (httpx): páginas, streams, retries, erros traduzidos
│   ├── config.py       # Settings a partir de NCT_*
│   ├── downloader.py   # streaming + retomada (.part) + HLS/ffmpeg + playlists
│   ├── extractor.py    # Nuxt → JSON-LD → og:audio → tags/regex; seleção de qualidade
│   ├── nuxt.py         # descompactação do __NUXT_DATA__ (devalue)
│   ├── urls.py         # validação de host, chave, tipos song/video/playlist
│   ├── metadata.py     # ID3 opcional (mutagen)
│   ├── models.py       # Song, StreamOption, PlaylistInfo, SearchResult
│   ├── utils.py        # nomes seguros, templates, extensões, durações
│   └── exceptions.py   # hierarquia de erros
├── tests/              # pytest offline (MockTransport + fixtures sintéticas)
├── docs/               # ARCHITECTURE.md · SECURITY.md
└── .github/workflows/  # CI (lint + testes 3.10–3.13 + build)
```

## 📄 Licença

MIT — veja [LICENSE](LICENSE). Projeto não oficial, sem afiliação com o NhacCuaTui/NCT Corp.
