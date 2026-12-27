"""Unpacking of the supplementary-file ZIP that Europe PMC serves for an article.

The archive comes from a remote service, so member paths are reduced to a base name,
links are refused and the unpacked size is capped.
"""

from __future__ import annotations

from dataclasses import dataclass
import mimetypes
from pathlib import Path, PurePosixPath
import re
import stat
import zipfile

from pyeuropepmc.utils.helpers import DownloadTooLarge, write_validated

#: Default largest supplementary archive, and largest total of the files unpacked from it.
MAX_SUPPLEMENTARY_BYTES = 500 * 1024 * 1024

# Control characters, and the characters Windows does not allow in a file name
_UNSAFE_CHARACTERS = re.compile(r'[\x00-\x1f\x7f<>:"|?*]')


@dataclass(frozen=True)
class SupplementaryFile:
    """A supplementary file saved to disk.

    Attributes
    ----------
    path : Path
        The saved file.
    filename : str
        Its name: the base name of the archive member.
    content_type : str
        MIME type guessed from the file name, since the archive records none;
        ``application/octet-stream`` when the name does not tell.
    """

    path: Path
    filename: str
    content_type: str


def _safe_name(member_name: str) -> str:
    """The base name of an archive member, without leading dots or unsafe characters."""
    base = PurePosixPath(member_name.replace("\\", "/")).name
    return _UNSAFE_CHARACTERS.sub("_", base).lstrip(".")


def list_members(archive: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    """Map the file name to save each member under to the member.

    Members whose base names collide get ``_2``, ``_3``, ... before the suffix.

    Raises
    ------
    ValueError
        If the archive holds a symbolic link.
    """
    members: dict[str, zipfile.ZipInfo] = {}
    for info in archive.infolist():
        if info.is_dir():
            continue
        if stat.S_ISLNK(info.external_attr >> 16):
            raise ValueError(f"the archive contains a symbolic link: {info.filename!r}")
        name = _safe_name(info.filename)
        if not name:
            continue
        stem, suffix = PurePosixPath(name).stem, PurePosixPath(name).suffix
        number = 2
        while name in members:
            name = f"{stem}_{number}{suffix}"
            number += 1
        members[name] = info
    return members


def extract_members(
    archive: zipfile.ZipFile,
    members: dict[str, zipfile.ZipInfo],
    output_dir: Path,
    max_bytes: int,
) -> list[SupplementaryFile]:
    """Write ``members`` (as returned by :func:`list_members`) into ``output_dir``.

    Raises
    ------
    DownloadTooLarge
        If the unpacked files would exceed ``max_bytes`` in total. Checked against the
        sizes the archive declares before anything is written.
    """
    remaining = max_bytes
    if sum(info.file_size for info in members.values()) > remaining:
        raise DownloadTooLarge(max_bytes)

    saved = []
    for name, info in members.items():
        path = output_dir / name
        with archive.open(info) as source:
            if not write_validated(iter(lambda: source.read(65536), b""), path, remaining):
                raise DownloadTooLarge(max_bytes)
        remaining -= path.stat().st_size
        content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
        saved.append(SupplementaryFile(path, name, content_type))
    return saved
