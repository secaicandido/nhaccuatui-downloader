"""Exceções públicas do NhacCuaTui Downloader."""


class NhacCuaTuiError(Exception):
    """Base de todos os erros esperados da biblioteca e da CLI."""


class InvalidURLError(NhacCuaTuiError, ValueError):
    """URL fora do NhacCuaTui, malformada ou insegura para uso programático."""


class UnsupportedURLError(InvalidURLError):
    """URL válida do site, mas de um tipo não suportado (ex.: página de artista)."""


class ContentNotFoundError(NhacCuaTuiError):
    """A página existe no site, mas o conteúdo foi removido ou nunca existiu."""


class ContentUnavailableError(NhacCuaTuiError):
    """Conteúdo inacessível de forma anônima (login/VIP/geobloqueio) ou indisponível."""


class ExtractionError(NhacCuaTuiError):
    """Não foi possível extrair metadados/stream da página.

    Em geral significa que o site mudou o formato da página. Rode
    ``nhaccuatui-downloader info <URL> --json`` para diagnóstico.
    """


class DownloadError(NhacCuaTuiError):
    """Falha ao baixar o arquivo de áudio/vídeo."""


class HlsError(DownloadError):
    """Stream HLS (.m3u8) sem ffmpeg disponível ou falha no ffmpeg."""
