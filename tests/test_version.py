"""A versão tem fonte única (pyproject.toml) e propaga-se sem hardcodes."""

import re

from nhaccuatui_downloader import __version__
from nhaccuatui_downloader.enrich import ENRICH_USER_AGENT


def test_version_is_semver_like():
    assert re.fullmatch(r"\d+\.\d+\.\d+(?:\+[0-9A-Za-z.-]+)?", __version__)


def test_enrich_user_agent_uses_package_version():
    assert __version__ in ENRICH_USER_AGENT
