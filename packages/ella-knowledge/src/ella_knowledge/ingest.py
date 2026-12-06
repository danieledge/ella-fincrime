"""Reading what the firm uploads, without running any of it.

Everything arrives as bytes and stays in memory. Nothing is extracted to disk, so there is no
path to escape from; a member name is still checked, because it becomes a citation and a
display string later. Archives are read member by member with a cap on the real number of bytes
produced, not on the size the archive claims. Links, devices, encrypted members and anything
outside the allowed kinds are skipped and listed, so the coverage report can say what was not
read.

Nothing here imports, executes, renders or evaluates content. A `.sql` file is text, a dbt
manifest is JSON, a Word file is a zip of XML read with the standard library parser after a check
for entity declarations, and a PDF is read by pypdf, which does not run PDF scripts.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import re
import tarfile
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET

TEXT_KINDS = ("sql", "markdown", "text", "dbt_manifest", "yaml")
_EXCLUDED_DIRS = frozenset(
    {"node_modules", "vendor", "target", "bin", "dist", "__pycache__", ".git", ".venv", "venv"}
)
_EXT_KIND = {
    ".sql": "sql", ".md": "markdown", ".markdown": "markdown", ".txt": "text", ".rst": "text",
    ".json": "json", ".yml": "yaml", ".yaml": "yaml", ".docx": "docx", ".pdf": "pdf",
}  # fmt: skip
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_DRIVE = re.compile(r"^[A-Za-z]:")


class IngestError(ValueError):
    """The upload as a whole is refused (too many files, too large, not an archive)."""


@dataclass(frozen=True)
class Limits:
    max_files: int = 400
    max_file_bytes: int = 2_000_000  # per source file, as in docs/knowledge-bootstrap.md 4.5
    max_total_bytes: int = 40_000_000  # bytes actually read, after decompression
    max_archive_bytes: int = 25_000_000
    max_members: int = 5_000  # entries seen, including skipped ones
    max_path_chars: int = 240
    max_path_depth: int = 12
    max_pdf_pages: int = 200


@dataclass(frozen=True)
class Skip:
    path: str
    reason: str


@dataclass
class Artefact:
    path: str
    kind: str  # sql markdown text dbt_manifest yaml docx pdf
    raw: bytes
    sha256: str
    text: str = ""  # decoded text; for docx and pdf, the text rendered as light Markdown
    page_starts: list[int] = field(default_factory=list)  # pdf: 1-based line where each page starts
    size: int = 0

    def drop_original(self) -> None:
        """After the secret scan nothing reads the original bytes again."""
        self.size = len(self.raw)
        self.raw = b""

    def page_of(self, line: int) -> int | None:
        if not self.page_starts:
            return None
        page = 1
        for i, s in enumerate(self.page_starts, start=1):
            if line >= s:
                page = i
        return page


@dataclass
class Inventory:
    artefacts: list[Artefact] = field(default_factory=list)
    skipped: list[Skip] = field(default_factory=list)
    upload_sha256: str = ""
    bytes_read: int = 0


def safe_path(raw: str, limits: Limits) -> str | None:
    """A relative, normalised path with forward slashes, or None if it is not acceptable."""
    p = raw.replace("\\", "/")
    if not p or _CONTROL.search(p) or p.startswith("/") or _DRIVE.match(p):
        return None
    parts = [s for s in p.split("/") if s not in ("", ".")]
    if not parts or any(s == ".." for s in parts):
        return None
    if len(parts) > limits.max_path_depth or len("/".join(parts)) > limits.max_path_chars:
        return None
    return "/".join(parts)


def _kind_of(path: str) -> str | None:
    dot = path.rfind(".")
    return _EXT_KIND.get(path[dot:].lower()) if dot > path.rfind("/") else None


class _Capped(io.RawIOBase):
    """A read cap on a decompressing stream, so a bomb stops at the limit, not at the end."""

    def __init__(self, inner: io.BufferedIOBase | gzip.GzipFile, cap: int) -> None:
        self._inner, self._cap, self._n = inner, cap, 0

    def readable(self) -> bool:
        return True

    def readinto(self, b: bytearray | memoryview) -> int:  # type: ignore[override]
        data = self._inner.read(len(b))
        self._n += len(data)
        if self._n > self._cap:
            raise IngestError("the archive expands past the size limit")
        b[: len(data)] = data
        return len(data)


def _members_zip(data: bytes, limits: Limits) -> Iterable[tuple[str, bytes | str]]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise IngestError("not a readable zip archive") from e
    infos = zf.infolist()
    if len(infos) > limits.max_members:
        raise IngestError("the archive has too many entries")
    declared = sum(i.file_size for i in infos)
    if declared > limits.max_total_bytes * 4:  # an obvious bomb; real sizes are still capped below
        raise IngestError("the archive declares an unreasonable uncompressed size")
    for info in infos:
        if info.is_dir():
            continue
        mode = (info.external_attr >> 16) & 0o170000
        if mode not in (0, 0o100000):  # symlink, device, fifo, socket
            yield info.filename, "special file"
            continue
        if info.flag_bits & 0x1:
            yield info.filename, "encrypted"
            continue
        if info.file_size > limits.max_file_bytes:
            yield info.filename, "over the per-file size limit"
            continue
        with zf.open(info) as fh:
            body = fh.read(limits.max_file_bytes + 1)
        if len(body) > limits.max_file_bytes:
            yield info.filename, "over the per-file size limit"
            continue
        yield info.filename, body


def _members_tar(data: bytes, limits: Limits) -> Iterable[tuple[str, bytes | str]]:
    raw: io.BufferedIOBase | gzip.GzipFile = io.BytesIO(data)
    if data[:2] == b"\x1f\x8b":
        raw = gzip.GzipFile(fileobj=raw)
    capped = io.BufferedReader(_Capped(raw, limits.max_total_bytes * 4))
    try:
        tf = tarfile.open(fileobj=capped, mode="r|")  # noqa: SIM115  (stream mode, closed below)
    except tarfile.TarError as e:
        raise IngestError("not a readable tar archive") from e
    seen = 0
    try:
        for m in tf:
            seen += 1
            if seen > limits.max_members:
                raise IngestError("the archive has too many entries")
            if m.isdir():
                continue
            if not m.isreg():
                yield m.name, "special file"
                continue
            if m.size > limits.max_file_bytes:
                yield m.name, "over the per-file size limit"
                continue
            fh = tf.extractfile(m)
            yield m.name, (fh.read(limits.max_file_bytes + 1) if fh else b"")
    except tarfile.TarError as e:
        raise IngestError("the tar archive is damaged") from e
    finally:
        tf.close()


def _is_zip(data: bytes) -> bool:
    return data[:4] in (b"PK\x03\x04", b"PK\x05\x06")


def _is_tar(data: bytes) -> bool:
    return data[:2] == b"\x1f\x8b" or data[257:262] == b"ustar" or data[:3] == b"BZh"


def ingest(
    files: Iterable[tuple[str, bytes]] = (),
    archive: bytes | None = None,
    limits: Limits | None = None,
) -> Inventory:
    """Build the inventory from loose files, an archive, or both. Raises `IngestError` when the
    upload as a whole breaks a limit; individual files that cannot be used are skipped."""
    lim = limits or Limits()
    inv = Inventory()
    h = hashlib.sha256()
    members: list[tuple[str, bytes | str]] = []
    for name, body in files:
        members.append((name, body))
    if archive is not None:
        if len(archive) > lim.max_archive_bytes:
            raise IngestError("the archive is over the size limit")
        if _is_zip(archive):
            members.extend(_members_zip(archive, lim))
        elif _is_tar(archive):
            members.extend(_members_tar(archive, lim))
        else:
            raise IngestError("the archive is neither zip nor tar")
    seen: set[str] = set()
    for name, member in members:
        path = safe_path(name, lim)
        if path is None:
            inv.skipped.append(Skip(_shown(name), "unsafe or unusable path"))
            continue
        if isinstance(member, str):
            inv.skipped.append(Skip(path, member))
            continue
        body = member
        if path in seen:
            inv.skipped.append(Skip(path, "duplicate path"))
            continue
        if path.rsplit("/", 1)[-1] != "manifest.json" and any(
            seg in _EXCLUDED_DIRS for seg in path.split("/")[:-1]
        ):  # dbt writes its manifest under target/
            inv.skipped.append(Skip(path, "vendored or generated directory"))
            continue
        if len(body) > lim.max_file_bytes:
            inv.skipped.append(Skip(path, "over the per-file size limit"))
            continue
        kind = _kind_of(path)
        if kind is None:
            inv.skipped.append(Skip(path, "file type not in scope for this slice"))
            continue
        if len(inv.artefacts) >= lim.max_files:
            raise IngestError(f"more than {lim.max_files} usable files")
        inv.bytes_read += len(body)
        if inv.bytes_read > lim.max_total_bytes:
            raise IngestError("the upload is over the total size limit")
        seen.add(path)
        art = Artefact(path, kind, body, hashlib.sha256(body).hexdigest(), size=len(body))
        if not _fill_text(art, lim, inv):
            continue
        h.update(path.encode() + b"\0" + art.sha256.encode())
        inv.artefacts.append(art)
    inv.upload_sha256 = h.hexdigest()
    return inv


def _shown(name: str) -> str:
    return _CONTROL.sub("?", name)[:120]


def _fill_text(art: Artefact, lim: Limits, inv: Inventory) -> bool:
    try:
        if art.kind in ("sql", "markdown", "text", "json", "yaml"):
            if b"\x00" in art.raw[:4096]:
                inv.skipped.append(Skip(art.path, "binary content"))
                return False
            art.text = art.raw.decode("utf-8", errors="replace").replace("\r\n", "\n")
            if art.kind == "json":
                if not _looks_like_manifest(art.text):
                    inv.skipped.append(Skip(art.path, "JSON that is not a dbt manifest"))
                    return False
                art.kind = "dbt_manifest"
        elif art.kind == "docx":
            art.text = docx_to_text(art.raw)
            art.kind = "markdown"
        elif art.kind == "pdf":
            art.text, art.page_starts = pdf_to_text(art.raw, lim.max_pdf_pages)
            art.kind = "markdown"
    except _Unreadable as e:
        inv.skipped.append(Skip(art.path, str(e)))
        return False
    return True


def _looks_like_manifest(text: str) -> bool:
    return '"dbt_schema_version"' in text[:4000] and '"nodes"' in text


class _Unreadable(Exception):
    pass


# ---- Word -----------------------------------------------------------------------------------

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _xml(data: bytes) -> ET.Element:
    head = data[:2000].lower()
    if b"<!doctype" in head or b"<!entity" in data.lower():
        raise _Unreadable("XML with a document type declaration is refused")
    try:
        return ET.fromstring(data)  # noqa: S314  (declarations refused above)
    except ET.ParseError as e:
        raise _Unreadable("damaged XML in a Word file") from e


def _para_text(p: ET.Element) -> str:
    out: list[str] = []
    for node in p.iter():
        if node.tag == f"{_W}t" and node.text:
            out.append(node.text)
        elif node.tag in (f"{_W}tab", f"{_W}br"):
            out.append(" ")
    return "".join(out).strip()


def docx_to_text(data: bytes) -> str:
    """Headings, paragraphs and tables of a .docx as light Markdown. Styles are read by name
    only; nothing in the file is executed, and no external reference is followed."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        info = zf.getinfo("word/document.xml")
    except (zipfile.BadZipFile, KeyError) as e:
        raise _Unreadable("not a readable Word file") from e
    if info.file_size > 20_000_000:
        raise _Unreadable("Word body too large")
    with zf.open(info) as fh:
        root = _xml(fh.read(20_000_001))
    body = root.find(f"{_W}body")
    if body is None:
        raise _Unreadable("Word file has no body")
    lines: list[str] = []
    for child in body:
        if child.tag == f"{_W}p":
            style = child.find(f"{_W}pPr/{_W}pStyle")
            val = style.get(f"{_W}val", "") if style is not None else ""
            text = _para_text(child)
            if not text:
                lines.append("")
                continue
            m = re.match(r"(?i)heading\s*(\d)", val)
            if m:
                lines.append("#" * min(6, int(m.group(1))) + " " + text)
            elif val.lower().startswith("listparagraph"):
                lines.append("- " + text)
            else:
                lines.append(text)
            lines.append("")
        elif child.tag == f"{_W}tbl":
            rows = []
            for tr in child.iter(f"{_W}tr"):
                cells = [
                    " ".join(_para_text(p) for p in tc.iter(f"{_W}p")).strip()
                    for tc in tr.findall(f"{_W}tc")
                ]
                rows.append("| " + " | ".join(c.replace("|", "/") for c in cells) + " |")
            if rows:
                ncol = rows[0].count("|") - 1
                lines.append(rows[0])
                lines.append("|" + "---|" * max(1, ncol))
                lines.extend(rows[1:])
                lines.append("")
    return "\n".join(lines)


# ---- PDF ------------------------------------------------------------------------------------


def pdf_to_text(data: bytes, max_pages: int) -> tuple[str, list[int]]:
    """Text of each page, one blank line between paragraphs. Needs pypdf; without it the file is
    skipped and listed, not guessed at."""
    try:
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError
    except ImportError as e:  # pragma: no cover - pypdf is a declared dependency
        raise _Unreadable("PDF reader (pypdf) is not installed") from e
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise _Unreadable("encrypted PDF")
        n = len(reader.pages)
        if n > max_pages:
            raise _Unreadable(f"PDF has more than {max_pages} pages")
        lines: list[str] = []
        starts: list[int] = []
        for page in reader.pages:
            starts.append(len(lines) + 1)
            lines.extend((page.extract_text() or "").replace("\r", "").split("\n"))
            lines.append("")
    except (PyPdfError, ValueError, KeyError, OSError, RecursionError) as e:
        raise _Unreadable("damaged or unreadable PDF") from e
    return "\n".join(lines), starts
