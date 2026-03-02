"""Studio Tài Liệu — chapter-based novel editing with overlapping context.

Handles:
- File upload (txt/docx) → auto-parse chapters via regex
- In-memory session management
- Overlapping context extraction (2-3 trailing sentences from previous chapter)
- Dynamic glossary accumulation across chapters
- Export completed chapters as a single .docx file
"""

from __future__ import annotations

import io
import logging
import re
import uuid
from dataclasses import dataclass, field
from typing import Literal

from docx import Document as DocxDocument

logger = logging.getLogger(__name__)

# ── Chapter parsing regex ─────────────────────────────────────────────
# Matches patterns like: Chương 1, CHƯƠNG 10, Hồi 1, Chapter 1, Phần 1, ...
_CHAPTER_PATTERN = re.compile(
    r"^(?:Chương|CHƯƠNG|Hồi|HỒI|Chapter|CHAPTER|Phần|PHẦN)\s+\d+",
    re.MULTILINE,
)

ChapterStatus = Literal["pending", "processing", "done"]


@dataclass
class Chapter:
    index: int
    title: str  # e.g. "Chương 1: Khởi đầu"
    content: str  # raw original content
    refined: str = ""  # polished content after AI refinement
    status: ChapterStatus = "pending"


@dataclass
class StudioSession:
    session_id: str
    filename: str
    genre: str = "Tiên hiệp"
    chapters: list[Chapter] = field(default_factory=list)
    glossary: list[str] = field(default_factory=list)  # accumulated glossary


# ── In-memory session store ───────────────────────────────────────────
_sessions: dict[str, StudioSession] = {}


def _extract_text_from_file(filename: str, content: bytes) -> str:
    """Extract plain text from uploaded txt or docx file."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

    if ext == "txt":
        # Try UTF-8 first, fallback to latin-1
        for enc in ("utf-8", "utf-8-sig", "latin-1"):
            try:
                return content.decode(enc)
            except UnicodeDecodeError:
                continue
        return content.decode("utf-8", errors="replace")

    if ext == "docx":
        doc = DocxDocument(io.BytesIO(content))
        paragraphs = [p.text for p in doc.paragraphs]
        return "\n".join(paragraphs)

    raise ValueError(f"Unsupported file type: .{ext}. Only .txt and .docx are supported.")


def _parse_chapters(text: str) -> list[Chapter]:
    """Split text into chapters using regex chapter markers.

    If no chapter markers are found, the entire text becomes a single chapter.
    """
    matches = list(_CHAPTER_PATTERN.finditer(text))

    if not matches:
        # No chapter markers found — treat entire text as one chapter
        return [Chapter(index=0, title="Toàn bộ văn bản", content=text.strip())]

    chapters: list[Chapter] = []

    for i, match in enumerate(matches):
        start = match.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)

        chunk = text[start:end].strip()
        # Extract title from the first line
        first_line_end = chunk.find("\n")
        if first_line_end == -1:
            title = chunk
            body = ""
        else:
            title = chunk[:first_line_end].strip()
            body = chunk[first_line_end:].strip()

        chapters.append(Chapter(index=i, title=title, content=body))

    return chapters


def _get_trailing_context(text: str, num_sentences: int = 3) -> str:
    """Extract the last *num_sentences* sentences from text for overlapping context."""
    if not text:
        return ""

    # Split by sentence-ending punctuation (Vietnamese and English)
    sentences = re.split(r"(?<=[.!?。！？])\s+", text.strip())
    selected = sentences[-num_sentences:] if len(sentences) > num_sentences else sentences
    return " ".join(selected)


# ── Public API ────────────────────────────────────────────────────────


def upload_and_parse(filename: str, content: bytes, genre: str = "Tiên hiệp") -> StudioSession:
    """Upload a file, parse chapters, and create a new session."""
    text = _extract_text_from_file(filename, content)
    chapters = _parse_chapters(text)

    session_id = uuid.uuid4().hex[:12]
    session = StudioSession(
        session_id=session_id,
        filename=filename,
        genre=genre,
        chapters=chapters,
    )
    _sessions[session_id] = session
    logger.info(
        "Studio session created: id=%s, file=%s, chapters=%d",
        session_id, filename, len(chapters),
    )
    return session


def get_session(session_id: str) -> StudioSession | None:
    return _sessions.get(session_id)


def get_chapter(session_id: str, chapter_index: int) -> Chapter | None:
    session = _sessions.get(session_id)
    if session is None:
        return None
    if 0 <= chapter_index < len(session.chapters):
        return session.chapters[chapter_index]
    return None


def get_overlapping_context(session_id: str, chapter_index: int) -> str:
    """Get trailing sentences from the previous chapter's refined content.

    Used to maintain narrative continuity when refining chapter N by
    providing the AI with the ending of chapter N-1.
    """
    session = _sessions.get(session_id)
    if session is None or chapter_index <= 0:
        return ""

    prev_idx = chapter_index - 1
    if prev_idx >= len(session.chapters):
        return ""

    prev_chapter = session.chapters[prev_idx]
    # Use refined text if available, otherwise original content
    source = prev_chapter.refined or prev_chapter.content
    return _get_trailing_context(source, num_sentences=3)


def save_chapter(
    session_id: str,
    chapter_index: int,
    refined_text: str,
    glossary_additions: list[str] | None = None,
) -> Chapter | None:
    """Save refined text for a chapter and update glossary."""
    session = _sessions.get(session_id)
    if session is None:
        return None
    if chapter_index < 0 or chapter_index >= len(session.chapters):
        return None

    chapter = session.chapters[chapter_index]
    chapter.refined = refined_text
    chapter.status = "done"

    # Accumulate glossary
    if glossary_additions:
        for term in glossary_additions:
            if term and term not in session.glossary:
                session.glossary.append(term)

    return chapter


def update_chapter_status(
    session_id: str, chapter_index: int, status: ChapterStatus,
) -> bool:
    session = _sessions.get(session_id)
    if session is None:
        return False
    if chapter_index < 0 or chapter_index >= len(session.chapters):
        return False
    session.chapters[chapter_index].status = status
    return True


def export_docx(session_id: str) -> bytes | None:
    """Export all completed chapters as a single .docx file."""
    session = _sessions.get(session_id)
    if session is None:
        return None

    doc = DocxDocument()
    doc.add_heading(session.filename.rsplit(".", 1)[0], level=0)

    for chapter in session.chapters:
        # Use refined text if available, fall back to original
        text = chapter.refined or chapter.content
        if not text:
            continue

        doc.add_heading(chapter.title, level=1)

        for paragraph in text.split("\n"):
            paragraph = paragraph.strip()
            if paragraph:
                doc.add_paragraph(paragraph)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
