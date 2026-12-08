"""Configuração por variáveis de ambiente (prefixo ``NCT_``)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
_QUALITIES = {"best", "auto", "128", "320", "lossless"}


def _parse_int(source: Mapping[str, str], name: str, default: int) -> int:
    raw = source.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} deve ser um inteiro, recebido: {raw!r}") from exc


@dataclass(slots=True)
class Settings:
    output_dir: Path = Path.home() / "Music" / "NhacCuaTui"
    user_agent: str = DEFAULT_USER_AGENT
    cookie: str | None = None  # cookie da sessão do próprio usuário, se ele optar
    timeout: float = 30.0
    retries: int = 3
    retry_backoff: float = 0.5
    quality: str = "best"
    workers: int = 1

    def validate(self) -> Settings:
        if self.timeout <= 0:
            raise ValueError("NCT_TIMEOUT deve ser > 0.")
        if not 0 <= self.retries <= 10:
            raise ValueError("NCT_RETRIES deve estar entre 0 e 10.")
        if not 1 <= self.workers <= 16:
            raise ValueError("NCT_WORKERS deve estar entre 1 e 16.")
        if self.quality.lower() not in _QUALITIES:
            raise ValueError(
                f"NCT_QUALITY inválida: {self.quality!r} (use best, 128, 320 ou lossless)."
            )
        self.quality = self.quality.lower()
        return self

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        source: Mapping[str, str] = os.environ if env is None else env
        output = source.get("NCT_OUTPUT_DIR", "").strip()
        cookie = source.get("NCT_COOKIE", "").strip() or None
        timeout_raw = source.get("NCT_TIMEOUT", "").strip()
        try:
            timeout = float(timeout_raw) if timeout_raw else 30.0
        except ValueError as exc:
            raise ValueError(f"NCT_TIMEOUT deve ser um número, recebido: {timeout_raw!r}") from exc
        # Nota: cls.output_dir num dataclass com slots é um member_descriptor,
        # não o valor padrão — construir o Path diretamente.
        settings = cls(
            output_dir=(
                Path(output).expanduser() if output else Path.home() / "Music" / "NhacCuaTui"
            ),
            user_agent=source.get("NCT_USER_AGENT", "").strip() or DEFAULT_USER_AGENT,
            cookie=cookie,
            timeout=timeout,
            retries=_parse_int(source, "NCT_RETRIES", 3),
            quality=source.get("NCT_QUALITY", "").strip().lower() or "best",
            workers=_parse_int(source, "NCT_WORKERS", 1),
        )
        return settings.validate()
