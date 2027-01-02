"""
Automatic ``.env`` file loader for pyEuropePMC.

Searches for a ``.env`` file in the following order (first found wins):

1. Current working directory (``.env``)
2. Parent directories of CWD (walking up to root)
3. ``~/.config/pyeuropepmc/.env``

A file found in the current directory or a parent sets only the variables in
``_DIRECTORY_ENV_KEYS`` (API keys, contact e-mails and a few options). Proxy,
CA-bundle, endpoint and server settings are ignored there; set them in the
environment or in ``~/.config/pyeuropepmc/.env``, which may set any variable.

Usage::

    from pyeuropepmc.utils.env_loader import load_env

    load_env()  # called once at CLI entry point
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

_ENV_LOADED: bool = False

# What a .env file found next to (or above) the working directory may set. Such
# a file can come with a downloaded project, so this is an allow-list.
_DIRECTORY_ENV_KEYS = frozenset(
    {
        "CORE_API_KEY",
        "CROSSREF_EMAIL",
        "DATACITE_EMAIL",
        "HF_TOKEN",
        "HUGGINGFACE_API_KEY",
        "LLM_CACHE_ENABLED",
        "LLM_ENABLED",
        "OPENAI_API_KEY",
        "OPENAI_MODEL",
        "OPENALEX_EMAIL",
        "PYEUROPEPMC_HAPPY_EYEBALLS",
        "PYEUROPEPMC_MCP_LOG_LEVEL",
        "ROR_CLIENT_ID",
        "ROR_EMAIL",
        "SEMANTIC_SCHOLAR_API_KEY",
        "UNPAYWALL_EMAIL",
        "ZOTERO_API_KEY",
        "ZOTERO_LIBRARY_ID",
        "ZOTERO_LOCAL",
    }
)


def _user_env_file() -> Path:
    return Path.home() / ".config" / "pyeuropepmc" / ".env"


def _find_env_file() -> Path | None:
    """Search for a ``.env`` file in priority order.

    Returns
    -------
    Path or None
        Path to the first ``.env`` file found, or ``None``.
    """
    # 1. Current working directory
    cwd = Path.cwd()
    candidate = cwd / ".env"
    if candidate.is_file():
        return candidate.resolve()

    # 2. Walk up parent directories (up to root)
    for parent in cwd.parents:
        candidate = parent / ".env"
        if candidate.is_file():
            return candidate.resolve()

    # 3. ~/.config/pyeuropepmc/.env
    candidate = _user_env_file()
    if candidate.is_file():
        return candidate.resolve()

    return None


def load_env(overwrite: bool = False) -> bool:
    """Load environment variables from a ``.env`` file.

    Searches in priority order (CWD → parents → ``~/.config/pyeuropepmc/``)
    and loads the first ``.env`` found.  By default existing environment
    variables are **not** overwritten.  A file from the CWD or a parent sets
    only the variables in ``_DIRECTORY_ENV_KEYS``.

    Parameters
    ----------
    overwrite : bool
        If ``True``, overwrite already-set environment variables.
        Defaults to ``False`` (safe mode).

    Returns
    -------
    bool
        ``True`` if a ``.env`` file was found and loaded, ``False`` otherwise.
    """
    global _ENV_LOADED
    if _ENV_LOADED:
        return True

    env_path = _find_env_file()
    if env_path is None:
        # No .env file anywhere — that's fine
        logger.debug("No .env file found in search path")
        return False

    _do_load(env_path, overwrite=overwrite)
    _ENV_LOADED = True
    logger.info("Loaded environment from %s", env_path)
    return True


def _do_load(path: Path, overwrite: bool = False) -> None:
    """Parse and apply a single ``.env`` file.

    Supports:
    - ``KEY=VALUE``
    - ``KEY="quoted value"`` / ``KEY='quoted value'``
    - ``# comments``
    - Blank lines

    Unless ``path`` is the user's own ``~/.config/pyeuropepmc/.env``, variables
    outside ``_DIRECTORY_ENV_KEYS`` are neither set nor unset.
    """
    any_key = path.resolve() == _user_env_file().resolve()
    ignored: set[str] = set()
    with open(path) as f:
        for line in f:
            line = line.strip()

            # Skip blank lines and comments
            if not line or line.startswith("#"):
                continue

            # Split on first unquoted =
            if "=" not in line:
                continue

            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip()

            if not key:
                continue

            if not any_key and key not in _DIRECTORY_ENV_KEYS:
                ignored.add(key)
                continue

            # Strip surrounding quotes
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                value = value[1:-1]

            # Unset empty and skip if already set
            if not value:
                os.environ.pop(key, None)
            elif overwrite or key not in os.environ:
                os.environ[key] = value

    if ignored:
        logger.warning(
            "Ignored %s in %s: set these in the environment or in %s",
            ", ".join(sorted(ignored)),
            path,
            _user_env_file(),
        )


__all__ = ["load_env", "_find_env_file"]
