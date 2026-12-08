#!/usr/bin/env bash
# Arranque em 1 comando: cria a venv se necessário, instala o projeto
# e executa o nhaccuatui-downloader com os argumentos recebidos.
#
# Exemplos:
#   ./run.sh --help
#   ./run.sh download "https://www.nhaccuatui.com/song/kw18GUIa7Mxb"
#   ./run.sh info <URL>
#   ./run.sh search "để dành cho em"
set -euo pipefail

cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
    echo "✗ python3 não encontrado. Instale o Python 3.10+ primeiro." >&2
    exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
    echo "▸ Criando ambiente virtual em .venv/ ..."
    python3 -m venv .venv
fi

if [ ! -x ".venv/bin/nhaccuatui-downloader" ] || ! .venv/bin/python -c "import fastapi, PIL" 2>/dev/null; then
    echo "▸ Instalando nhaccuatui-downloader e dependências ..."
    .venv/bin/python -m pip install --quiet --upgrade pip
    .venv/bin/python -m pip install -e .
fi

exec .venv/bin/nhaccuatui-downloader "$@"
