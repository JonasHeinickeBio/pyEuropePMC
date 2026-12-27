"""Shared User-Agent helper.

Kept dependency-free (imported by both the low-level ``core`` client and the
``features`` HTTP clients) so it can never introduce an import cycle.
"""

from __future__ import annotations

import re

__all__ = ["get_user_agent", "mask_contact_address", "package_version"]

_PROJECT_URL = "https://github.com/JonasHeinickeBio/pyEuropePMC"
# ``email=x`` and ``mailto:x`` in URLs and headers, ``'email': 'x'`` in a params dict.
_CONTACT_ADDRESS = re.compile(
    r"""((?:email|mailto)(?:=|:|%3D|['"]:\s*['"]))[^&\s'",;)}]+""", re.IGNORECASE
)


def mask_contact_address(text: str) -> str:
    """Replace the value of every ``email`` or ``mailto`` field in ``text`` with ``***``."""
    return _CONTACT_ADDRESS.sub(r"\1***", text)


def package_version() -> str:
    """Return the current pyeuropepmc version, falling back gracefully."""
    try:
        from pyeuropepmc import __version__

        return str(__version__)
    except Exception:  # nosec B110 - pragma: no cover - defensive against build-time cycles
        pass
    try:
        from importlib.metadata import PackageNotFoundError, version

        try:
            return version("pyeuropepmc")
        except PackageNotFoundError:
            return "0.0.0"
    except Exception:  # pragma: no cover
        return "0.0.0"


def get_user_agent(email: str | None = None) -> str:
    """Build a polite User-Agent string with the current package version.

    Parameters
    ----------
    email : str, optional
        Contact address appended as ``mailto:`` for API "polite pools"
        (CrossRef, OpenAlex, DataCite, ROR, Unpaywall).
    """
    ua = f"pyeuropepmc/{package_version()} ({_PROJECT_URL}"
    if email:
        ua += f"; mailto:{email}"
    return ua + ")"
