"""List a package archive and every archive inside it, without unpacking to disk.

Usage: from pkg_archive import members, read_file
The type comes from the suffix and the first bytes, which must agree. A nested entry is listed as
"outer!/inner"; one that cannot be opened within the bounds is refused.
"""

import bz2
import gzip
import io
import lzma
import tarfile
import zipfile
import zlib
from pathlib import Path
from typing import IO

MAX_MEMBERS = 100_000  # entries, nested ones included
MAX_TOTAL = 1024 * 1024 * 1024  # declared bytes of all entries
MAX_NESTED = 32 * 1024 * 1024  # one nested archive held in memory
MAX_DEPTH = 3
HEAD = 265  # the tar magic ends at byte 262

SUFFIXES = {".tar.gz": "gz", ".tgz": "gz", ".tar.bz2": "bz2", ".tar.xz": "xz", ".tar": "tar"}
SUFFIXES |= {".whl": "zip", ".zip": "zip"}
NESTED = {**SUFFIXES, ".gz": "gz", ".bz2": "bz2", ".xz": "xz", ".jar": "zip", ".egg": "zip"}
NESTED |= {".nupkg": "zip", ".apk": "zip", ".7z": "7z", ".rar": "rar", ".zst": "zst"}
MAGIC = (
    ("zip", b"PK\x03\x04"),
    ("zip", b"PK\x05\x06"),
    ("gz", b"\x1f\x8b"),
    ("bz2", b"BZh"),
    ("xz", b"\xfd7zXZ\x00"),
    ("7z", b"7z\xbc\xaf\x27\x1c"),
    ("rar", b"Rar!"),
    ("zst", b"\x28\xb5\x2f\xfd"),
)
PACKERS = {"gz": gzip.open, "bz2": bz2.open, "xz": lzma.open}
DAMAGE = (tarfile.TarError, zipfile.BadZipFile, EOFError, OSError, zlib.error, lzma.LZMAError)
DAMAGE += (RuntimeError, NotImplementedError)


class Listing:
    """Entries found so far and the shared bounds."""

    def __init__(self) -> None:
        self.files: list[tuple[str, int]] = []
        self.refused: list[tuple[str, str]] = []
        self.total = 0

    def add(self, name: str, size: int) -> None:
        self.total += size
        if len(self.files) >= MAX_MEMBERS or self.total > MAX_TOTAL:
            raise ValueError(f"over {MAX_MEMBERS} entries or {MAX_TOTAL} bytes; not checked")
        self.files.append((name, size))

    def refuse(self, name: str, why: str) -> None:
        self.refused.append((name, why))


def sniff(head: bytes) -> str | None:
    """The format the first bytes announce; tar first, since a tar may begin with anything."""
    if head[257:262] == b"ustar":
        return "tar"
    return next((kind for kind, magic in MAGIC if head.startswith(magic)), None)


def suffix_of(name: str, table: dict[str, str]) -> str:
    lowered = name.casefold()
    return max((s for s in table if lowered.endswith(s)), key=len, default="")


def walk_zip(stream: IO[bytes] | Path, prefix: str, depth: int, listing: Listing) -> None:
    with zipfile.ZipFile(stream) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            name = prefix + info.filename
            listing.add(name, info.file_size)
            plain = info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
            if not plain or info.flag_bits & 1:
                listing.refuse(name, "encrypted or not stored or deflated")
                continue
            try:
                with archive.open(info) as member:
                    inspect(member, name, depth, listing)
            except DAMAGE as error:
                listing.refuse(name, str(error)[:80])


def walk_tar(archive: tarfile.TarFile, prefix: str, depth: int, listing: Listing) -> None:
    for info in archive:
        if info.isdir():
            continue
        name = prefix + info.name.removeprefix("./")
        listing.add(name, info.size)
        if info.isreg():
            with archive.extractfile(info) as member:
                inspect(member, name, depth, listing)


def inspect(member: IO[bytes], name: str, depth: int, listing: Listing) -> None:
    """Open the member when its name or first bytes say it is an archive."""
    head = member.read(HEAD)
    suffix = suffix_of(name, NESTED)
    kind = sniff(head)
    if not kind and not suffix:
        return
    if suffix and kind != NESTED[suffix]:
        listing.refuse(name, "content does not match the suffix")
        return
    if kind not in ("zip", "tar", *PACKERS):
        listing.refuse(name, f"{kind} is not supported")
        return
    data = head + member.read(max(MAX_NESTED + 1 - len(head), 0))
    if len(data) > MAX_NESTED or depth >= MAX_DEPTH:
        listing.refuse(name, f"over {MAX_NESTED} bytes or {MAX_DEPTH} levels deep")
        return
    try:
        descend(data, kind, name, depth + 1, listing)
    except DAMAGE as error:
        listing.refuse(name, str(error)[:80])


def descend(data: bytes, kind: str, name: str, depth: int, listing: Listing) -> None:
    if kind == "zip":
        walk_zip(io.BytesIO(data), f"{name}!/", depth, listing)
    elif kind == "tar":
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
            walk_tar(archive, f"{name}!/", depth, listing)
    else:  # one compressed stream: a tarball, or a single file
        with PACKERS[kind](io.BytesIO(data)) as unpacked:
            plain = unpacked.read(MAX_NESTED + 1)
        if len(plain) > MAX_NESTED:
            listing.refuse(name, f"over {MAX_NESTED} bytes inflated")
        elif sniff(plain[:HEAD]) == "tar":
            with tarfile.open(fileobj=io.BytesIO(plain), mode="r:") as archive:
                walk_tar(archive, f"{name}!/", depth, listing)
        else:
            base = name.rsplit("/", 1)[-1]
            inner = f"{name}!/{base[: len(base) - len(suffix_of(base, NESTED))]}"
            listing.add(inner, len(plain))
            inspect(io.BytesIO(plain), inner, depth, listing)


def members(path: Path) -> tuple[list[tuple[str, int]], list[tuple[str, str]]]:
    """Name and size of every file and link, and (name, why) for entries not opened.

    Only the top folder the format defines is cut: "package/" (.tgz), "name-version/" (.tar.gz).
    """
    suffix = suffix_of(path.name, SUFFIXES)
    with path.open("rb") as stream:
        kind = sniff(stream.read(HEAD))
    if not suffix or kind != SUFFIXES[suffix]:
        raise ValueError(f"{path.name}: suffix and content do not name one archive type")
    listing = Listing()
    try:
        if kind == "zip":
            walk_zip(path, "", 0, listing)
        else:
            with tarfile.open(path, f"r:{'' if kind == 'tar' else kind}") as archive:
                walk_tar(archive, "", 0, listing)
    except DAMAGE as error:
        raise ValueError(f"{path.name} is not a readable archive: {error}") from error
    tops = {".tgz": "package/", ".tar.gz": f"{path.name[: -len(suffix)]}/"}
    top = tops.get(suffix, "")
    files = [(name.removeprefix(top), size) for name, size in listing.files]
    return files, [(name.removeprefix(top), why) for name, why in listing.refused]


def read_file(path: Path, name: str, limit: int = 1024 * 1024) -> bytes | None:
    """One small regular file of a tarball, or None."""
    with tarfile.open(path, "r:gz") as archive:
        for info in archive:
            if info.name.removeprefix("./") == name and info.isreg() and info.size <= limit:
                with archive.extractfile(info) as member:
                    return member.read(limit)
    return None
