"""Cliente HTTP do NhacCuaTui (páginas e streams).

Regras de segurança aplicadas aqui:
- páginas apenas de hosts do NhacCuaTui;
- cookie opcional vem do ambiente do próprio usuário e nunca é registrado em log;
- erros HTTP são traduzidos para exceções claras em português.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx

from .config import Settings
from .exceptions import (
    ContentNotFoundError,
    ContentUnavailableError,
    InvalidURLError,
    NhacCuaTuiError,
)
from .urls import is_allowed_media_url, is_allowed_page_host

# Fontes públicas de enriquecimento de metadados (sem chave de API).
_EXTERNAL_JSON_HOSTS = {
    "api.deezer.com",
    "itunes.apple.com",
    "lrclib.net",
    "musicbrainz.org",
}
# CDNs de capas das fontes acima + CDN do NCT.
_COVER_HOST_SUFFIXES = (".dzcdn.net", ".mzstatic.com", ".scdn.co")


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
        self._transport = transport
        self._graph_device_id = str(uuid.uuid4())
        self._client = httpx.Client(
            headers=headers,
            timeout=self.settings.timeout,
            follow_redirects=True,
            transport=transport,
        )
        self._external_client: httpx.Client | None = None

    def __enter__(self) -> NctClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()
        if self._external_client is not None:
            self._external_client.close()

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

    def get_graph_json(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        """GET na Graph API do NCT (ver _graph_request)."""
        return self._graph_request("GET", path, params)

    def post_graph_json(
        self,
        path: str,
        params: Mapping[str, Any] | None = None,
        body: Mapping[str, Any] | None = None,
    ) -> Any:
        """POST na Graph API do NCT (ex.: /api/v3/search/all)."""
        return self._graph_request("POST", path, params, body)

    def _graph_request(
        self,
        method: str,
        path: str,
        params: Mapping[str, Any] | None = None,
        body: Mapping[str, Any] | None = None,
    ) -> Any:
        """Pedido à Graph API (mesma base que o site usa no browser).

        Os cabeçalhos espelham o interceptor web do NCT (device-id, tempo,
        idioma, os=web) e é adicionado ``timestamp`` aos parâmetros. Não é
        enviada assinatura X-sign: estes endpoints respondem aos headers
        acima. Devolve o campo ``data`` do envelope ``{code, data}``.
        """
        if not path.startswith("/api/") or "://" in path:
            raise InvalidURLError(f"Caminho Graph inválido: {path!r}")
        timestamp = int(time.time() * 1000)
        merged = {**(params or {}), "timestamp": timestamp}
        url = f"https://graph.nhaccuatui.com{path}?{urlencode(merged)}"
        headers = {
            "Accept": "application/json",
            "x-nct-deviceid": self._graph_device_id,
            "x-nct-time": str(timestamp),
            "x-nct-language": "vi",
            "X-nct-uuid": self._graph_device_id,
            "X-nct-userid": "0",
            "X-nct-os": "web",
            "X-nct-version": "1",
        }
        try:
            if method == "POST":
                response = self._client.post(url, json=dict(body or {}), headers=headers)
            else:
                response = self._client.get(url, headers=headers)
            response.raise_for_status()
            payload = response.json()
        except httpx.HTTPError as exc:
            raise NhacCuaTuiError(f"Falha ao consultar a Graph API ({path}): {exc}") from exc
        except ValueError as exc:
            raise NhacCuaTuiError(f"Resposta inválida da Graph API ({path}).") from exc
        if not isinstance(payload, dict) or payload.get("code") != 0:
            code = payload.get("code") if isinstance(payload, dict) else None
            message = payload.get("msg") if isinstance(payload, dict) else None
            raise NhacCuaTuiError(
                f"A Graph API respondeu código {code} ({path}): {message or 'erro desconhecido'}"
            )
        return payload.get("data")

    def get_json_external(self, url: str, headers: dict[str, str] | None = None):
        """GET JSON em fontes de metadados, com cliente **sem cookie do NCT**.

        Allowlist estrita: api.deezer.com, itunes.apple.com, lrclib.net e
        musicbrainz.org (HTTPS). A sessão do usuário nunca vaza para elas.
        """
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.hostname not in _EXTERNAL_JSON_HOSTS:
            raise InvalidURLError(
                f"Host externo não permitido para JSON: {parts.hostname!r}. "
                f"Permitidos: {sorted(_EXTERNAL_JSON_HOSTS)}."
            )
        try:
            response = self._get_external_client().get(url, headers=headers or {})
            response.raise_for_status()
            return response.json()
        except httpx.HTTPError as exc:
            raise NhacCuaTuiError(f"Falha ao consultar {parts.hostname}: {exc}") from exc
        except ValueError as exc:
            raise NhacCuaTuiError(f"Resposta JSON inválida de {parts.hostname}.") from exc

    def get_bytes(self, url: str) -> bytes:
        """Baixa bytes pequenos (ex.: capa). Streams grandes usam :meth:`stream`."""
        host = (urlsplit(url).hostname or "").lower()
        is_cover_host = any(host.endswith(suffix) for suffix in _COVER_HOST_SUFFIXES)
        if not is_allowed_media_url(url) and not is_allowed_page_host(host) and not is_cover_host:
            raise InvalidURLError(f"URL de mídia não permitida: {host!r}")
        http_client = (
            self._get_external_client()
            if is_cover_host and not (is_allowed_media_url(url) or is_allowed_page_host(host))
            else self._client
        )
        try:
            response = http_client.get(url)
            response.raise_for_status()
            return response.content
        except httpx.HTTPError as exc:
            raise NhacCuaTuiError(f"Falha ao baixar {host}: {exc}") from exc

    def _get_external_client(self) -> httpx.Client:
        """Cliente sem cookie do NCT (fontes externas e capas de terceiros)."""
        if self._external_client is None:
            self._external_client = httpx.Client(
                headers={"User-Agent": self.settings.user_agent},
                timeout=self.settings.timeout,
                follow_redirects=True,
                transport=self._transport,
            )
        return self._external_client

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
