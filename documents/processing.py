"""
Text extraction and policy-aware chunking.

The policy booklet is a concatenation of ~26 independent policies, each opened by a
"Department Name: ... / Policy Number: ..." header with the policy title on the line
just above it. Chunking follows that structure (policy -> section -> chunk) instead of
fixed windows, so every chunk can be cited as "policy title, policy number, section,
pages". Documents without those headers fall back to heading/size-based chunking.

Pure functions only: no database or network access, so this is easy to unit test.
"""
from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from django.conf import settings

logger = logging.getLogger("suchitra")

SUPPORTED_TYPES = {"pdf", "docx", "txt", "md"}


class ExtractionError(Exception):
    """Raised with a message that is safe to show to an administrator."""


@dataclass
class Line:
    text: str
    page: int | None


@dataclass
class Section:
    heading: str
    lines: list[Line] = field(default_factory=list)
    status: str = "adopted"


@dataclass
class Policy:
    title: str
    number: str = ""
    department: str = ""
    sections: list[Section] = field(default_factory=list)


@dataclass
class ChunkData:
    text: str
    policy_title: str
    policy_number: str
    department: str
    section: str
    page_start: int | None
    page_end: int | None
    status: str


@dataclass
class ExtractionResult:
    pages: list[tuple[int | None, str]]  # (page number, raw text)
    used_ocr: bool = False

    @property
    def page_count(self) -> int:
        return len(self.pages)


# --- Extraction --------------------------------------------------------------

def extract(data: bytes, file_type: str) -> ExtractionResult:
    if file_type == "pdf":
        return _extract_pdf(data)
    if file_type == "docx":
        return _extract_docx(data)
    if file_type in {"txt", "md"}:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("latin-1")
        return ExtractionResult(pages=[(None, text)])
    raise ExtractionError(f"Unsupported file type: {file_type}")


def _extract_pdf(data: bytes) -> ExtractionResult:
    import pymupdf

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:  # noqa: BLE001 - corrupt files raise many different errors
        raise ExtractionError("The PDF could not be opened. It may be corrupt.") from exc
    with doc:
        if doc.needs_pass:
            raise ExtractionError("The PDF is password-protected.")
        if doc.page_count > settings.MAX_PDF_PAGES:
            raise ExtractionError(f"The PDF has {doc.page_count} pages; the limit is {settings.MAX_PDF_PAGES}.")
        pages, used_ocr = [], False
        for index, page in enumerate(doc):
            text = page.get_text()
            if len(text.strip()) < 20 and settings.OCR_ENABLED and page.get_images():
                try:
                    text = page.get_text(textpage=page.get_textpage_ocr(language=settings.OCR_LANGUAGE, full=True))
                    used_ocr = True
                except Exception:  # noqa: BLE001 - Tesseract missing or failed; keep what we have
                    logger.warning("OCR failed on page %s", index + 1, exc_info=True)
            pages.append((index + 1, text))
    return ExtractionResult(pages=pages, used_ocr=used_ocr)


def _extract_docx(data: bytes) -> ExtractionResult:
    import docx

    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError("The Word document could not be opened.") from exc
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    return ExtractionResult(pages=[(None, "\n".join(parts))])


# --- Cleaning ------------------------------------------------------------------

_INVISIBLE = re.compile(r"[​‌‍﻿­\x01-\x08\x0b\x0c\x0e-\x1f]")
# Some PDF fonts draw bullets with a glyph that extracts as NUL (\x00); treat it as a bullet.
# (PostgreSQL also refuses to store NUL in text, so it must never reach the database.)
_BULLET_ONLY = re.compile(r"^[●○■•▪◦\-–*\x00]$")
_BULLET_PREFIX = re.compile(r"^[●○■•▪◦]\s*")
_PAGE_NUMBER = re.compile(r"^\d{1,4}$")
_BOILERPLATE = re.compile(
    r"^(sign off by\s*:?|designation\s*:.*|signature\s*:.*|date\s*:\s*_+.*|_{5,})$", re.IGNORECASE
)


def clean_lines(pages: list[tuple[int | None, str]]) -> list[Line]:
    """Normalise whitespace, drop page numbers and sign-off boilerplate, merge orphan bullets."""
    lines: list[Line] = []
    pending_bullet = False
    for page, raw in pages:
        for raw_line in raw.splitlines():
            text = re.sub(r"\s+", " ", _INVISIBLE.sub("", raw_line)).strip()
            if not text or _PAGE_NUMBER.match(text) or _BOILERPLATE.match(text):
                continue
            if _BULLET_ONLY.match(text):
                pending_bullet = True  # PDF put the bullet glyph on its own line
                continue
            if _BULLET_PREFIX.match(text):
                text = _BULLET_PREFIX.sub("", text)
                pending_bullet = True
            text = text.replace("\x00", "")  # any NUL not on its own line
            if not text:
                continue
            if pending_bullet:
                text = f"- {text}"
                pending_bullet = False
            lines.append(Line(text=text, page=page))
    return lines


# --- Structure detection ------------------------------------------------------

_DEPARTMENT = re.compile(r"^department name\s*:\s*(.*)$", re.IGNORECASE)
_POLICY_NUMBER = re.compile(r"^policy number\s*:\s*(.*)$", re.IGNORECASE)
_SUGGESTED = re.compile(r"suggested (section|additions?)|benefits of these additions", re.IGNORECASE)
_DOC_DETAILS = re.compile(r"^document details\s*:?$", re.IGNORECASE)
_NOT_APPROVED = re.compile(r"approver\s*:.*\b(yet to approve|not yet approved|pending approval)\b", re.IGNORECASE)


def _tidy_title(text: str) -> str:
    text = text.strip(" -:")
    return text.title() if text.isupper() else text


def _tidy_number(text: str) -> str:
    return re.sub(r"\s*/\s*", "/", text).strip()


def is_heading(line: str, previous: str | None) -> bool:
    """Heuristic section-heading test, tuned on the policy booklet's layout."""
    text = line[2:] if line.startswith("- ") else line
    text = re.sub(r"^(\d{1,2}|[IVX]{1,4})\.\s*", "", text)  # "1. Heading:" / "IV. Heading:"
    words = text.split()
    if not words or len(text) > 90:
        return False
    if text.endswith(":") and len(words) <= 12 and text[0].isupper():
        return True
    # Colon-less headings ("Leave Duration", "Paternity Leave"): short, capitalised,
    # no sentence punctuation, and not the tail of a wrapped sentence.
    previous_closed = previous is None or previous.rstrip().endswith((".", ":", "?", "!")) or len(previous) < 40
    return (
        len(words) <= 6
        and text[0].isupper()
        and ":" not in text  # "Documented by: HR" is a field, not a heading
        and not text.endswith((".", ",", ";"))
        and previous_closed
        and not line.startswith("- ")
    )


def split_policies(lines: list[Line], fallback_title: str) -> list[Policy]:
    """Split the line stream into policies using the Department/Policy Number headers."""
    header_rows = [i for i, line in enumerate(lines) if _DEPARTMENT.match(line.text)]
    if not header_rows:
        return [_build_policy(fallback_title, "", "", lines)]

    policies: list[Policy] = []
    starts = []
    for row in header_rows:
        # The title is the line just above the header (it may sit at the end of the previous page).
        title_row = row - 1 if row > 0 and not _POLICY_NUMBER.match(lines[row - 1].text) else row
        starts.append((title_row, row))

    intro_end = starts[0][0]
    if intro_end > 0:
        policies.append(_build_policy("Foreword and Introduction", "", "", lines[:intro_end]))

    for n, (title_row, header_row) in enumerate(starts):
        end = starts[n + 1][0] if n + 1 < len(starts) else len(lines)
        title = _tidy_title(lines[title_row].text) if title_row < header_row else fallback_title
        department = _DEPARTMENT.match(lines[header_row].text).group(1).strip()
        body_start = header_row + 1
        number = ""
        if body_start < end and (match := _POLICY_NUMBER.match(lines[body_start].text)):
            number = _tidy_number(match.group(1))
            body_start += 1
        policies.append(_build_policy(title, number, department, lines[body_start:end]))
    return policies


def _build_policy(title: str, number: str, department: str, lines: list[Line]) -> Policy:
    policy = Policy(title=title, number=number, department=department)
    not_approved = any(_NOT_APPROVED.search(line.text) for line in lines)
    current = Section(heading="Overview")
    status = "adopted"
    previous = None
    for line in lines:
        if is_heading(line.text, previous):
            heading = re.sub(r"^(\d{1,2}|[IVX]{1,4})\.\s*", "", line.text.removeprefix("- ")).rstrip(":").strip()
            if _SUGGESTED.search(heading):
                status = "suggested"
            elif _DOC_DETAILS.match(line.text):
                status = "adopted"
            if current.lines:
                policy.sections.append(current)
            current = Section(heading=heading, status=status)
            current.lines.append(line)  # keep the heading in the text for context
        else:
            current.lines.append(line)
        previous = line.text
    if current.lines:
        policy.sections.append(current)
    if not_approved:
        for section in policy.sections:
            if section.status == "adopted":
                section.status = "draft"
    return policy


# --- Chunking -------------------------------------------------------------------

def chunk_policies(policies: list[Policy], chunk_size: int, overlap: int) -> list[ChunkData]:
    """Pack consecutive small sections together; split oversized sections with overlap."""
    chunks: list[ChunkData] = []
    for policy in policies:
        buffer: list[Section] = []

        def flush() -> None:
            if buffer:
                chunks.append(_make_chunk(policy, buffer))
                buffer.clear()

        for section in policy.sections:
            size = sum(len(line.text) + 1 for line in section.lines)
            if size > chunk_size:
                flush()
                for piece in _split_section(section, chunk_size, overlap):
                    chunks.append(_make_chunk(policy, [piece]))
                continue
            buffered = sum(len(line.text) + 1 for s in buffer for line in s.lines)
            if buffer and (buffered + size > chunk_size or buffer[-1].status != section.status):
                flush()
            buffer.append(section)
        flush()
    return [chunk for chunk in chunks if len(chunk.text.strip()) >= 20]


def _split_section(section: Section, chunk_size: int, overlap: int) -> list[Section]:
    pieces, current, length = [], [], 0
    for line in section.lines:
        if current and length + len(line.text) > chunk_size:
            pieces.append(Section(heading=section.heading, lines=current, status=section.status))
            # Carry trailing lines forward as overlap so a sentence split across chunks survives.
            carried, carried_len = [], 0
            for previous in reversed(current):
                if carried_len + len(previous.text) > overlap:
                    break
                carried.insert(0, previous)
                carried_len += len(previous.text)
            current, length = carried, carried_len
        current.append(line)
        length += len(line.text) + 1
    if current:
        pieces.append(Section(heading=section.heading, lines=current, status=section.status))
    return pieces


def _make_chunk(policy: Policy, sections: list[Section]) -> ChunkData:
    lines = [line for section in sections for line in section.lines]
    pages = [line.page for line in lines if line.page is not None]
    headings = list(dict.fromkeys(s.heading for s in sections))
    section_label = "; ".join(headings[:3]) + ("; …" if len(headings) > 3 else "")
    return ChunkData(
        text="\n".join(line.text for line in lines),
        policy_title=policy.title[:255],
        policy_number=policy.number[:100],
        department=policy.department[:150],
        section=section_label[:255],
        page_start=min(pages) if pages else None,
        page_end=max(pages) if pages else None,
        status=sections[0].status,
    )


def build_chunks(data: bytes, file_type: str, title: str) -> tuple[ExtractionResult, list[ChunkData]]:
    """Full pipeline: bytes -> cleaned lines -> policies/sections -> chunks."""
    result = extract(data, file_type)
    lines = clean_lines(result.pages)
    if not lines:
        hint = " It looks scanned; enable OCR to read it." if file_type == "pdf" and not settings.OCR_ENABLED else ""
        raise ExtractionError("No text could be extracted from the document." + hint)
    policies = split_policies(lines, fallback_title=title)
    rag = settings.RAG
    chunks = chunk_policies(policies, rag["CHUNK_SIZE"], rag["CHUNK_OVERLAP"])
    if not chunks:
        raise ExtractionError("The document did not contain enough text to index.")
    return result, chunks


def file_type_for(name: str) -> str:
    return Path(name).suffix.lower().lstrip(".")
