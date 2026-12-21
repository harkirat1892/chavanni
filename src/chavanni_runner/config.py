"""Configuration for the official first-party runner marketplace."""

from __future__ import annotations

import os
from pathlib import Path

OFFICIAL_MARKETPLACE_NAME = "chavanni-extensions"
OFFICIAL_CACHE_NAME = "official-chavanni-extensions"
DEFAULT_OFFICIAL_MARKETPLACE_URL = "https://github.com/shantanugoel/chavanni-extensions.git"
ENV_OFFICIAL_MARKETPLACE_URL = "CHAVANNI_RUNNER_OFFICIAL_MARKETPLACE_URL"
ENV_TRUST_OFFICIAL_MARKETPLACE = "CHAVANNI_RUNNER_TRUST_OFFICIAL_MARKETPLACE"


def official_marketplace_config() -> tuple[str, bool]:
    """Return (source, trusted) for the official marketplace.

    The baked default URL is first-party trusted. A test/self-hosted override is only trusted
    when explicitly marked trusted, so overriding the URL cannot silently elevate a market.
    """
    override = os.environ.get(ENV_OFFICIAL_MARKETPLACE_URL, "").strip()
    if not override:
        return DEFAULT_OFFICIAL_MARKETPLACE_URL, True
    trusted = os.environ.get(ENV_TRUST_OFFICIAL_MARKETPLACE, "").strip().lower() in (
        "1",
        "true",
        "yes",
    )
    path = Path(override).expanduser()
    if path.is_absolute() or path.exists() or override.startswith("."):
        return str(path.resolve()), trusted
    return override, trusted
