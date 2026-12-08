#!/usr/bin/env python3
"""Ponto de entrada simples do NhacCuaTui Downloader.

Uso (a partir desta pasta):

    python main.py --help
    ./run.sh download "https://www.nhaccuatui.com/song/..."   (recomendado)

Se o Python usado não tiver as dependências, este script se reexecuta com
o Python da .venv/ ao lado (criada pelo run.sh) — assim
``python3 main.py ...`` também funciona sem ativar nada.
"""

import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
_SRC = _ROOT / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))


def _venv_python() -> Path | None:
    for candidate in (
        _ROOT / ".venv" / "bin" / "python",
        _ROOT / ".venv" / "Scripts" / "python.exe",
    ):
        if candidate.is_file():
            return candidate
    return None


try:
    from nhaccuatui_downloader.cli import main
except ImportError:
    venv_python = _venv_python()
    # Sem resolve(): .venv/bin/python é symlink para o Python base, e
    # comparar os alvos resolvidos dizia sempre "já é a venv".
    already_venv = (
        venv_python is not None and Path(sys.executable).absolute() == venv_python.absolute()
    )
    if venv_python is not None and not already_venv and os.environ.get("_NCT_BOOTSTRAPPED") != "1":
        os.environ["_NCT_BOOTSTRAPPED"] = "1"
        os.execv(str(venv_python), [str(venv_python), str(Path(__file__).resolve()), *sys.argv[1:]])
    if _venv_python() is None:
        raise SystemExit(
            "Dependências não instaladas para este Python.\n"
            "Rode ./run.sh <comando> a partir desta pasta (ele cria a .venv e instala tudo)."
        ) from None
    raise

if __name__ == "__main__":
    main()
