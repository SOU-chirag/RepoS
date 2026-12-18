"""ZIP upload: size/format validation and SAFE extraction.

An uploaded ZIP is untrusted input. This module treats it as plain data:

* it is only read with the `zipfile` module and written back as inert files - nothing inside is imported,
  compiled, installed or run (no subprocess, no exec, no `pip install`, no `npm install`);
* every entry name is checked (path traversal, absolute paths, drive letters, control characters);
* links/special files are skipped, encrypted entries are refused;
* size limits are enforced on the bytes ACTUALLY written, not on the sizes the archive claims, so a forged header or
  an overlapping-entries "zip bomb" still hits the limit;
* files are created with mode 0644 (never executable) and O_EXCL | O_NOFOLLOW.
"""
import os
import re
import stat
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import List, Optional, Tuple

from ..config import settings

ZIP_MAGIC = (b"PK\x03\x04", b"PK\x05\x06")           # normal ZIP / empty ZIP
CHUNK = 64 * 1024
_DRIVE = re.compile(r"^[A-Za-z]:")

# Folders/files that are never worth storing (dependencies, VCS data, caches, OS junk).
IGNORED_DIRS = {".git", "node_modules", "__pycache__", "__MACOSX", ".venv", "venv", ".tox", ".mypy_cache",
                ".pytest_cache", ".idea", ".gradle"}
IGNORED_FILES = {".DS_Store", "Thumbs.db"}


class UploadError(Exception):
    """A problem with the uploaded/downloaded archive. `status_code` is the HTTP status to answer with."""

    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class ExtractReport:
    files: List[Tuple[str, int]] = field(default_factory=list)       # (relative path, size)
    total_bytes: int = 0
    skipped: dict = field(default_factory=dict)                       # reason -> count
    stripped_root: Optional[str] = None

    def skip(self, reason: str) -> None:
        self.skipped[reason] = self.skipped.get(reason, 0) + 1

    @property
    def file_count(self) -> int:
        return len(self.files)


# ---------------------------------------------------------------- receiving the file
def save_upload(upload, destination: Path, max_bytes: Optional[int] = None) -> int:
    """Copy the uploaded file to `destination` in chunks, stopping as soon as it is too big. Returns the size."""
    max_bytes = settings.MAX_UPLOAD_BYTES if max_bytes is None else max_bytes
    size = 0
    with open(destination, "wb") as out:
        while True:
            chunk = upload.read(CHUNK)
            if not chunk:
                break
            size += len(chunk)
            if size > max_bytes:
                raise UploadError(f"The file is too large. The limit is {max_bytes // (1024 * 1024)} MB.", 413)
            out.write(chunk)
    return size


def check_filename(filename: str) -> None:
    if not filename or not filename.lower().endswith(".zip"):
        raise UploadError("Please choose a .zip file.")


# ---------------------------------------------------------------- name handling
def normalize_member_name(raw: str) -> List[str]:
    """Turn a ZIP entry name into safe path parts, or raise UploadError if it is a traversal attempt."""
    if "\x00" in raw or any(ord(c) < 32 for c in raw):
        raise UploadError("The ZIP contains a file name with control characters, so it was rejected.")
    name = raw.replace("\\", "/")                          # some Windows tools write backslashes
    if name.startswith("/") or _DRIVE.match(name):
        raise UploadError("The ZIP contains absolute file paths, so it was rejected.")
    parts = [p for p in PurePosixPath(name).parts if p not in ("", ".")]
    if ".." in parts:
        raise UploadError("The ZIP contains paths that climb out of the folder (\"..\"), so it was rejected.")
    # Reject Windows alternate streams, device names and ambiguous trailing characters on every OS.
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    if any(any(c in p for c in ':<>"|?*') or p.endswith((".", " ")) or p.split(".")[0].upper() in reserved for p in parts):
        raise UploadError("The ZIP contains a non-portable or unsafe file name.")
    if any(len(p) > 255 for p in parts) or len(name) > 1024:
        raise UploadError("The ZIP contains a file name that is too long.")
    return parts


def _is_ignored(parts: List[str]) -> bool:
    return any(p in IGNORED_DIRS for p in parts[:-1]) or parts[-1] in IGNORED_FILES or parts[-1] in IGNORED_DIRS


def _special_type(info: zipfile.ZipInfo) -> Optional[str]:
    """'symlink' / 'special' for entries created on Unix as links, devices, pipes; None for normal files."""
    mode = info.external_attr >> 16
    if mode == 0:
        return None
    kind = stat.S_IFMT(mode)
    if kind == stat.S_IFLNK:
        return "symlink"
    if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
        return "special"
    return None


# ---------------------------------------------------------------- validation (cheap, nothing is written)
def validate_zip(path: Path) -> None:
    """Reject anything that is clearly not a usable repository archive. Raises UploadError."""
    path = Path(path)
    size = path.stat().st_size
    if size == 0:
        raise UploadError("The file is empty.")
    with open(path, "rb") as fh:
        if fh.read(4) not in ZIP_MAGIC:
            raise UploadError("This does not look like a ZIP file (wrong file signature).")
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise UploadError("The ZIP file is damaged or incomplete.")
    except (OSError, NotImplementedError):
        raise UploadError("The ZIP file could not be read.")
    with archive:
        infos = archive.infolist()
        if len(infos) > settings.MAX_ARCHIVE_FILES:
            raise UploadError(f"The ZIP has too many entries (limit {settings.MAX_ARCHIVE_FILES}).")
        declared = 0
        usable = 0
        for info in infos:
            parts = normalize_member_name(info.orig_filename)           # raises on traversal / absolute paths
            if info.flag_bits & 0x1:
                raise UploadError("The ZIP is password-protected. Upload an unencrypted ZIP.")
            if info.is_dir() or not parts:
                continue
            declared += info.file_size
            if not _is_ignored(parts) and _special_type(info) is None and info.file_size <= settings.MAX_FILE_BYTES:
                usable += 1
        if declared > settings.MAX_EXTRACTED_BYTES:
            raise UploadError(f"The ZIP is too large once unpacked (limit {settings.MAX_EXTRACTED_BYTES // (1024 * 1024)} MB).", 413)
        if declared > 20 * 1024 * 1024 and declared / max(size, 1) > settings.MAX_COMPRESSION_RATIO:
            raise UploadError("The ZIP is compressed suspiciously well (possible zip bomb), so it was rejected.")
        if usable == 0:
            raise UploadError("The ZIP does not contain any usable files.")


# ---------------------------------------------------------------- extraction
def _common_root(entries: List[List[str]]) -> Optional[str]:
    """If every file sits inside one single top-level folder (GitHub ZIPs and most hand-made ZIPs do), return its name."""
    if not entries or any(len(parts) < 2 for parts in entries):
        return None
    first = entries[0][0]
    return first if all(parts[0] == first for parts in entries) else None


def safe_extract(zip_path: Path, dest: Path, strip_root: bool = True) -> ExtractReport:
    """Unpack the ZIP into the (empty) folder `dest`. Raises UploadError; the caller deletes `dest` on failure."""
    validate_zip(zip_path)
    dest = Path(dest)
    dest_resolved = dest.resolve()
    report = ExtractReport()
    try:
        archive = zipfile.ZipFile(zip_path)
    except (zipfile.BadZipFile, OSError):
        raise UploadError("The ZIP file is damaged or incomplete.")

    with archive:
        # pass 1: decide what we keep
        plan: List[Tuple[zipfile.ZipInfo, List[str]]] = []
        for info in archive.infolist():
            parts = normalize_member_name(info.orig_filename)
            if info.flag_bits & 0x1:
                raise UploadError("The ZIP is password-protected. Upload an unencrypted ZIP.")
            if info.is_dir() or not parts:
                continue
            if _is_ignored(parts):
                report.skip("ignored (dependencies, .git, caches)")
                continue
            kind = _special_type(info)
            if kind:
                report.skip("links and special files")
                continue
            if info.file_size > settings.MAX_FILE_BYTES:
                report.skip(f"larger than {settings.MAX_FILE_BYTES // (1024 * 1024)} MB")
                continue
            plan.append((info, parts))

        root = _common_root([p for _, p in plan]) if strip_root else None
        if root:
            report.stripped_root = root
            plan = [(i, p[1:]) for i, p in plan]

        # pass 2: write
        seen = set()
        for info, parts in plan:
            rel = "/".join(parts)
            if rel.casefold() in seen:
                raise UploadError("The ZIP contains the same file path twice, so it was rejected.")
            seen.add(rel.casefold())
            target = dest.joinpath(*parts)
            if dest_resolved not in target.resolve().parents:       # belt and braces after normalize_member_name
                raise UploadError("The ZIP contains an unsafe path, so it was rejected.")
            try:
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
            except (FileExistsError, NotADirectoryError):
                raise UploadError("The ZIP has a file and a folder with the same name, so it was rejected.")
            written = _write_member(archive, info, target)
            report.total_bytes += written
            if report.total_bytes > settings.MAX_EXTRACTED_BYTES:
                raise UploadError(f"The ZIP is too large once unpacked (limit {settings.MAX_EXTRACTED_BYTES // (1024 * 1024)} MB).", 413)
            report.files.append((rel, written))

    if not report.files:
        raise UploadError("The ZIP does not contain any usable files.")
    return report


def _write_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo, target: Path) -> int:
    """Stream one entry to disk, counting the real bytes. Mode 0644: files can never be executed directly."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(target, flags, 0o644)
    except FileExistsError:
        raise UploadError("The ZIP contains the same file path twice, so it was rejected.")
    except (IsADirectoryError, NotADirectoryError):
        raise UploadError("The ZIP has a file and a folder with the same name, so it was rejected.")
    written = 0
    try:
        with os.fdopen(fd, "wb") as out, archive.open(info) as src:
            while True:
                chunk = src.read(CHUNK)
                if not chunk:
                    break
                written += len(chunk)
                if written > settings.MAX_FILE_BYTES or written > info.file_size + 1024:
                    raise UploadError("A file in the ZIP is larger than the ZIP says it is, so it was rejected.")
                out.write(chunk)
    except (zipfile.BadZipFile, RuntimeError, EOFError, zlib.error):
        raise UploadError("The ZIP is damaged (a file could not be unpacked).")
    os.chmod(target, 0o644)
    return written
