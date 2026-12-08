"""NhacCuaTui Downloader — CLI e biblioteca Python.

Uso como biblioteca::

    from nhaccuatui_downloader import NctClient, NctExtractor, Downloader, DownloadOptions
    from pathlib import Path

    with NctClient() as client:
        downloader = Downloader(
            NctExtractor(client), client,
            DownloadOptions(output_dir=Path("~/Music/NhacCuaTui").expanduser()),
        )
        result = downloader.download_url("https://www.nhaccuatui.com/song/...")
"""

from .client import NctClient, NhacCuaTuiClient
from .config import Settings
from .downloader import (
    ChartDownloadResult,
    Downloader,
    DownloadOptions,
    SongDownloadResult,
    download_url,
)
from .enrich import EnrichmentService
from .exceptions import (
    ContentNotFoundError,
    ContentUnavailableError,
    DownloadError,
    ExtractionError,
    HlsError,
    InvalidURLError,
    NhacCuaTuiError,
    UnsupportedURLError,
)
from .export import (
    Listing,
    ListingEntry,
    format_copy_text,
    format_idm_text,
    idm_filename,
    resolve_listing,
)
from .extractor import NctExtractor, select_stream
from .models import (
    ChartInfo,
    PlaylistInfo,
    SearchArtistResult,
    SearchCollectionResult,
    SearchOutcome,
    SearchResult,
    Song,
    SongRef,
    StreamOption,
)
from .urls import normalize_input

__version__ = "0.6.0"

__all__ = [
    "__version__",
    "NctClient",
    "NhacCuaTuiClient",
    "Settings",
    "NctExtractor",
    "Downloader",
    "DownloadOptions",
    "SongDownloadResult",
    "ChartDownloadResult",
    "download_url",
    "normalize_input",
    "select_stream",
    "EnrichmentService",
    "resolve_listing",
    "format_copy_text",
    "format_idm_text",
    "idm_filename",
    "Listing",
    "ListingEntry",
    "Song",
    "SongRef",
    "PlaylistInfo",
    "ChartInfo",
    "SearchCollectionResult",
    "SearchOutcome",
    "SearchArtistResult",
    "SearchResult",
    "StreamOption",
    "NhacCuaTuiError",
    "InvalidURLError",
    "UnsupportedURLError",
    "ContentNotFoundError",
    "ContentUnavailableError",
    "ExtractionError",
    "DownloadError",
    "HlsError",
]
