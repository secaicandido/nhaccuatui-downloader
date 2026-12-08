"""Cliente HTTP do NhacCuaTui (páginas e streams).

Regras de segurança aplicadas aqui:
- páginas apenas de hosts do NhacCuaTui;
- cookie opcional vem do ambiente do próprio usuário e nunca é registrado em log;
- erros HTTP são traduzidos para exceções claras em português.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import urlsplit

import httpx

from .config import Settings
from .exceptions import (
    ContentNotFoundError,
    ContentUnavailableError,
    InvalidURLError,
    NhacCuaTuiError,
)
from .urls import is_allowed_media_url, is_allowed_page_host


class NctClient:
    """Cliente HTTP reutilizável. Use como context manager."""

    def __init__(
        self,
        settings: Settings | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.settings = settings or Settings.from_env()
        headers = {
            "User-Agent": self.settings.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
            "Accept-Language": "vi,en-US;q=0.9,en;q=0.8,pt-BR;q=0.7",
        }
        if self.settings.cookie:
            headers["Cookie"] = self.settings.cookie
        self._client = httpx.Client(
            headers=headers,
            timeout=self.settings.timeout,
            follow_redirects=True,
            transport=transport,
        )

    def __enter__(self) -> NctClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    # -- páginas (HTML) -------------------------------------------------
    def get_text(self, url: str) -> str:
        host = urlsplit(url).hostname
        if not is_allowed_page_host(host):
            raise InvalidURLError(f"Host de página não permitido: {host!r}")
        last_exc: Exception | None = None
        for attempt in range(self.settings.retries + 1):
            try:
                response = self._client.get(url)
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt < self.settings.retries:
                    self._sleep(attempt)
                    continue
                raise NhacCuaTuiError(f"Falha de rede ao acessar o NhacCuaTui: {exc}") from exc
            if response.status_code == 404:
                raise ContentNotFoundError(f"Conteúdo não encontrado (404): {url}")
            if response.status_code in {401, 403}:
                raise ContentUnavailableError(
                    "Conteúdo inacessível de forma anônima (401/403). "
                    "Ele pode exigir login/VIP da sua própria conta ou estar "
                    "indisponível na sua região."
                )
            if response.status_code == 429 or response.status_code >= 500:
                last_exc = NhacCuaTuiError(f"HTTP {response.status_code} em {url}")
                if attempt < self.settings.retries:
                    self._sleep(attempt)
                    continue
                raise NhacCuaTuiError(
                    f"O NhacCuaTui respondeu HTTP {response.status_code} após "
                    f"{self.settings.retries + 1} tentativas. Tente novamente mais tarde."
                ) from last_exc
            if response.status_code >= 400:
                raise ContentUnavailableError(
                    f"O NhacCuaTui respondeu HTTP {response.status_code} para {url}."
                )
            return response.text
        raise NhacCuaTuiError(f"Falha de rede ao acessar {url}: {last_exc}")  # pragma: no cover

    def get_bytes(self, url: str) -> bytes:
        """Baixa bytes pequenos (ex.: capa). Streams grandes usam :meth:`stream`."""
        if not is_allowed_media_url(url) and not is_allowed_page_host(urlsplit(url).hostname):
            raise InvalidURLError(f"URL de mídia não permitida: {urlsplit(url).hostname!r}")
        try:
            response = self._client.get(url)
            response.raise_for_status()
            return response.content
        except httpx.HTTPError as exc:
            raise NhacCuaTuiError(f"Falha ao baixar {urlsplit(url).hostname}: {exc}") from exc

    # -- streams (download grande, com progresso e Range) ---------------
    @contextmanager
    def stream(self, url: str, headers: dict[str, str] | None = None) -> Iterator[httpx.Response]:
        if not is_allowed_media_url(url):
            raise InvalidURLError(
                "URL de stream fora do CDN do NhacCuaTui recusada "
                f"({urlsplit(url).hostname!r}). Por segurança, apenas *.nct.vn/"
                "*.nhaccuatui.com via HTTPS são baixados."
            )
        with self._client.stream("GET", url, headers=headers or {}) as response:
            yield response

    def _sleep(self, attempt: int) -> None:
        delay = self.settings.retry_backoff * (2**attempt)
        if delay > 0:
            time.sleep(delay)


# Alias amigável para uso como biblioteca.
NhacCuaTuiClient = NctClient
