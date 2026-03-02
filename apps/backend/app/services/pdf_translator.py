"""In-place PDF translator using PyMuPDF – v8.

Major improvements over v7:
  1. **Column-aware layout detection**: Each page is analysed to detect
     single- vs two-column layouts using line x-extent clustering.
  2. **Block splitting**: Blocks that span both columns (common in LaTeX
     PDFs where PyMuPDF merges them) are split into separate left / right
     column blocks before translation.
  3. **Column-constrained writing**: Each block carries its own
     ``col_right_edge`` so text never overflows into the adjacent column.

Retained from v7:
  - Whitespace-span fix, block classification (FORMULA / TABLE / WATERMARK),
    math placeholders, gap detection, height expansion.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import fitz  # PyMuPDF

from app.services.translation_provider import TranslationProvider

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Vietnamese-capable font discovery
# ---------------------------------------------------------------------------

def _find_vietnamese_font() -> str | None:
    candidates = [
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/times.ttf",
        "C:/Windows/Fonts/calibri.ttf",
        "C:/Windows/Fonts/tahoma.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/Library/Fonts/Arial.ttf",
    ]
    for p in candidates:
        if Path(p).exists():
            return p
    return None


_VI_FONT_PATH = _find_vietnamese_font()
_VI_FONT_NAME = "vi-font"

# ---------------------------------------------------------------------------
# Detection helpers
# ---------------------------------------------------------------------------

_MATH_FONT_RE = re.compile(
    r"(?i)(cmmi|cmsy|cmex|cmbsy|msam|msbm|symbol(?!a)|mathematic"
    r"|cambria\s*math|stix.*math|latinmodern.*math|mt\s*extra|euclid)",
)

_MATH_CHARS = set("∑∫∂∞√≤≥±∓∇∆∏∐⊂⊃⊆⊇∈∉∅∀∃∧∨¬⊥⊤⟨⟩⟪⟫←→↔⇐⇒⇔≡≈≠≜≝∝∼≅⊕⊗⊖")

_WATERMARK_TEXT_RE = re.compile(
    r"(?i)(accepted\s*manuscript|article\s*in\s*press)",
)


def _is_math_font(font_name: str) -> bool:
    return bool(_MATH_FONT_RE.search(font_name))


def _has_math_chars(text: str) -> bool:
    return any(ch in _MATH_CHARS for ch in text)


def _is_watermark_block(block: dict, page_rect: fitz.Rect) -> bool:
    """Classify an entire block as watermark."""
    lines = block.get("lines", [])
    if not lines:
        return False

    # Collect all text and metadata
    all_text = ""
    all_verdana = True
    max_size = 0.0
    total_area = 0.0
    for line in lines:
        for s in line.get("spans", []):
            t = s.get("text", "")
            all_text += t
            font = s.get("font", "")
            if "verdana" not in font.lower():
                all_verdana = False
            sz = s.get("size", 0)
            if sz > max_size:
                max_size = sz
            bb = fitz.Rect(s.get("bbox", (0, 0, 0, 0)))
            total_area += abs(bb.width * bb.height)

    page_area = abs(page_rect.width * page_rect.height)
    block_bbox = fitz.Rect(block["bbox"])
    block_area = abs(block_bbox.width * block_bbox.height)
    block_ratio = block_area / page_area if page_area > 0 else 0

    # Large overlay watermark (font>28 and significant area)
    if max_size > 28 and block_ratio > 0.02:
        return True
    # Verdana font with watermark text pattern
    if all_verdana and _WATERMARK_TEXT_RE.search(all_text):
        return True
    # Small bottom/top watermark: Verdana + near page edges
    if all_verdana and (block_bbox.y0 < 30 or block_bbox.y1 > page_rect.height - 30):
        return True

    return False


def _is_formula_block(block: dict) -> bool:
    """True if block is a standalone formula (>25% math-font chars)."""
    total_chars = 0
    math_chars = 0
    for line in block.get("lines", []):
        for s in line.get("spans", []):
            t = s.get("text", "").strip()
            if not t:
                continue
            n = len(t)
            total_chars += n
            if _is_math_font(s.get("font", "")) or _has_math_chars(t):
                math_chars += n
    if total_chars == 0:
        return False
    return (math_chars / total_chars) > 0.25


def _is_table_block(block: dict) -> bool:
    """True if block has table structure (multiple lines at same Y).

    In a table, each "line" from PyMuPDF is a cell; cells in the same
    row share the same Y.  Normal paragraphs have one line per Y.
    """
    lines = block.get("lines", [])
    if len(lines) < 2:
        return False

    y_values: list[float] = []
    for line in lines:
        spans = line.get("spans", [])
        if spans:
            y_values.append(round(spans[0]["bbox"][1], 1))

    if not y_values:
        return False

    y_counts = Counter(y_values)
    # Count lines that share a Y with at least one other line
    shared_lines = sum(c for c in y_counts.values() if c > 1)
    # If >50% of lines are in shared-Y groups → table
    return shared_lines > len(y_values) * 0.5


# ---------------------------------------------------------------------------
# Data containers
# ---------------------------------------------------------------------------

@dataclass
class _BlockInfo:
    """One translatable text block (paragraph or table)."""
    rect: fitz.Rect
    text: str                     # joined paragraph text (or line text)
    font_size: float
    color: tuple[float, float, float]
    span_rects: list[fitz.Rect] = field(default_factory=list)
    placeholders: dict[str, str] = field(default_factory=dict)
    kind: str = "paragraph"       # "paragraph" or "table_line"
    line_y: float = 0.0          # original Y for table lines
    col_right_edge: float = 0.0  # right edge for column-aware writing


@dataclass
class _ColumnLayout:
    """Detected column layout for a page."""
    is_two_column: bool = False
    left_x0: float = 0.0
    left_x1: float = 0.0
    right_x0: float = 0.0
    right_x1: float = 0.0
    gap_center: float = 0.0


# ---------------------------------------------------------------------------
# Main service
# ---------------------------------------------------------------------------

class PdfTranslatorService:
    """Translates a PDF in-place, keeping all non-text elements intact."""

    BLOCKS_PER_GROUP = 5

    def __init__(self) -> None:
        self._provider = TranslationProvider()

    def translate_pdf(
        self, pdf_bytes: bytes, source_language: str, target_language: str,
    ) -> bytes:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        for page_num in range(len(doc)):
            page: fitz.Page = doc[page_num]
            logger.info("Translating page %d / %d", page_num + 1, len(doc))
            self._translate_page(page, source_language, target_language)
        out = doc.tobytes(deflate=True)
        doc.close()
        return out

    # ------------------------------------------------------------------
    # Per-page pipeline
    # ------------------------------------------------------------------

    def _translate_page(self, page: fitz.Page, src: str, tgt: str) -> None:
        raw = page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE)
        cols = self._detect_columns(raw, page.rect)
        blocks = self._extract_blocks(page, raw, cols)
        if not blocks:
            return

        # Phase 1: Translate (batched)
        translations = self._batch_translate(blocks, src, tgt)

        # Phase 1b: Restore math placeholders
        for i, blk in enumerate(blocks):
            for tag, original in blk.placeholders.items():
                translations[i] = translations[i].replace(tag, original)

        # Phase 2: Redact original span rects
        for blk in blocks:
            for sr in blk.span_rects:
                page.add_redact_annot(sr, text="", fill=(1, 1, 1))
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE)

        # Phase 3: Write translated text
        font_name = _VI_FONT_NAME if _VI_FONT_PATH else "helv"
        for blk, txt in zip(blocks, translations):
            txt = txt.strip()
            if not txt:
                continue
            if blk.kind == "table_line":
                self._write_table_line(page, blk, txt, font_name)
            else:
                self._write_paragraph(page, blk, txt, font_name)

    # ------------------------------------------------------------------
    # Block extraction with classification
    # ------------------------------------------------------------------

    def _extract_blocks(
        self, page: fitz.Page, raw: dict, cols: _ColumnLayout,
    ) -> list[_BlockInfo]:
        result: list[_BlockInfo] = []
        page_rect = page.rect
        ph_counter = 0

        for block in raw.get("blocks", []):
            if block.get("type") != 0:
                continue

            # --- Classification: skip watermarks and formulas ---
            if _is_watermark_block(block, page_rect):
                logger.debug("Skipping watermark block")
                continue
            if _is_formula_block(block):
                logger.debug("Skipping formula block")
                continue

            # --- Table blocks: translate line-by-line ---
            if _is_table_block(block):
                table_items = self._extract_table_lines(
                    block, page_rect, ph_counter,
                )
                for item in table_items:
                    ph_counter += len(item.placeholders)
                    if cols.is_two_column:
                        mid_x = (item.rect.x0 + item.rect.x1) / 2
                        if mid_x < cols.gap_center:
                            item.col_right_edge = cols.gap_center - 3
                        else:
                            item.col_right_edge = cols.right_x1 + 3
                    else:
                        item.col_right_edge = page_rect.width - 36
                result.extend(table_items)
                continue

            # --- Normal paragraph block ---
            # Check if block spans both columns → split
            if cols.is_two_column:
                block_bbox = fitz.Rect(block["bbox"])
                if (block_bbox.x0 < cols.gap_center - 5
                        and block_bbox.x1 > cols.gap_center + 5):
                    split_blocks, ph_counter = self._split_block_by_columns(
                        block, cols, page_rect, ph_counter,
                    )
                    result.extend(split_blocks)
                    continue

            blk_info, ph_counter = self._extract_paragraph(
                block, page_rect, ph_counter,
            )
            if blk_info:
                if cols.is_two_column:
                    mid_x = (blk_info.rect.x0 + blk_info.rect.x1) / 2
                    if mid_x < cols.gap_center:
                        blk_info.col_right_edge = cols.gap_center - 3
                    else:
                        blk_info.col_right_edge = cols.right_x1 + 3
                else:
                    blk_info.col_right_edge = page_rect.width - 36
                result.append(blk_info)

        return result

    # ------------------------------------------------------------------
    # Column layout detection
    # ------------------------------------------------------------------

    def _detect_columns(
        self, raw: dict, page_rect: fitz.Rect,
    ) -> _ColumnLayout:
        """Analyse page content to detect single vs two-column layout.

        Uses individual span extents and verifies the column gap is truly
        empty (no text) to avoid false positives on single-column pages
        where word-level spans naturally spread across both halves.
        """
        page_mid = page_rect.width / 2

        # Collect x-extent of each visible text span (word-level)
        span_extents: list[tuple[float, float]] = []
        for block in raw.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    if not span.get("text", "").strip():
                        continue
                    x0 = span["bbox"][0]
                    x1 = span["bbox"][2]
                    w = x1 - x0
                    # Skip very wide spans (merged across columns)
                    if w > page_rect.width * 0.40:
                        continue
                    if w > 3:
                        span_extents.append((x0, x1))

        if len(span_extents) < 10:
            return _ColumnLayout()

        # Spans ending before page_mid → left-column candidates
        # Spans starting after page_mid → right-column candidates
        left_spans = [(x0, x1) for x0, x1 in span_extents if x1 < page_mid + 15]
        right_spans = [(x0, x1) for x0, x1 in span_extents if x0 > page_mid - 15]

        min_required = max(5, int(len(span_extents) * 0.08))
        if len(left_spans) < min_required or len(right_spans) < min_required:
            return _ColumnLayout()

        # Use 75th percentile of left x1, 25th percentile of right x0
        # (more robust than median for detecting the actual column edge)
        sorted_left_x1 = sorted(x1 for _, x1 in left_spans)
        sorted_right_x0 = sorted(x0 for x0, _ in right_spans)
        left_x1_p75 = sorted_left_x1[int(len(sorted_left_x1) * 0.75)]
        right_x0_p25 = sorted_right_x0[int(len(sorted_right_x0) * 0.25)]

        gap = right_x0_p25 - left_x1_p75
        if gap < 15:
            return _ColumnLayout()

        # --- Gap emptiness verification ---
        # In a true two-column layout, the gap region has almost no text.
        # In single-column, spans are distributed continuously → many in "gap".
        gap_center_x = (left_x1_p75 + right_x0_p25) / 2
        half_check = max((right_x0_p25 - left_x1_p75) / 2 - 3, 8)
        spans_in_gap = sum(
            1 for x0, x1 in span_extents
            if gap_center_x - half_check < (x0 + x1) / 2 < gap_center_x + half_check
        )
        gap_ratio = spans_in_gap / len(span_extents) if span_extents else 1.0
        if gap_ratio > 0.03:
            logger.debug(
                "Column gap not empty (%.1f%% spans in gap) → single-column",
                gap_ratio * 100,
            )
            return _ColumnLayout()

        left_x0 = min(x0 for x0, _ in left_spans)
        right_x1 = max(x1 for _, x1 in right_spans)

        logger.debug(
            "Two-column detected: L[%.1f-%.1f] gap=%.1f R[%.1f-%.1f]",
            left_x0, left_x1_p75, gap, right_x0_p25, right_x1,
        )
        return _ColumnLayout(
            is_two_column=True,
            left_x0=left_x0,
            left_x1=left_x1_p75,
            right_x0=right_x0_p25,
            right_x1=right_x1,
            gap_center=(left_x1_p75 + right_x0_p25) / 2,
        )

    # ------------------------------------------------------------------
    # Split a multi-column block
    # ------------------------------------------------------------------

    def _split_block_by_columns(
        self,
        block: dict,
        cols: _ColumnLayout,
        page_rect: fitz.Rect,
        ph_counter: int,
    ) -> tuple[list[_BlockInfo], int]:
        """Split a block spanning both columns into separate column blocks.

        For lines that clearly belong to one column, assign them directly.
        For lines that span both columns (common in LaTeX PDFs where PyMuPDF
        merges spans from left and right columns into a single line), split
        at SPAN level using the gap centre.
        """
        left_lines: list[dict] = []
        right_lines: list[dict] = []
        full_lines: list[dict] = []
        page_content_width = cols.right_x1 - cols.left_x0

        for line in block.get("lines", []):
            all_spans = line.get("spans", [])
            text_spans = [s for s in all_spans if s.get("text", "").strip()]
            if not text_spans:
                continue
            lx0 = min(s["bbox"][0] for s in text_spans)
            lx1 = max(s["bbox"][2] for s in text_spans)
            line_width = lx1 - lx0

            if line_width <= page_content_width * 0.50:
                # Narrow line — assign to one column
                if lx0 < cols.gap_center:
                    left_lines.append(line)
                else:
                    right_lines.append(line)
            else:
                # Wide line — split its spans between columns
                left_spans: list[dict] = []
                right_spans: list[dict] = []
                for span in all_spans:
                    sx_center = (span["bbox"][0] + span["bbox"][2]) / 2
                    sw = span["bbox"][2] - span["bbox"][0]
                    # If a single span is very wide (> column width) it may
                    # itself straddle both columns; treat as full-width.
                    if sw > page_content_width * 0.50:
                        full_lines.append({"spans": [span]})
                    elif sx_center < cols.gap_center:
                        left_spans.append(span)
                    else:
                        right_spans.append(span)
                if left_spans:
                    left_lines.append({"spans": left_spans})
                if right_spans:
                    right_lines.append({"spans": right_spans})

        result: list[_BlockInfo] = []
        groups = [
            (left_lines, cols.gap_center - 3),
            (right_lines, cols.right_x1 + 3),
            (full_lines, page_rect.width - 36),
        ]
        for column_lines, right_edge in groups:
            if not column_lines:
                continue
            syn_bbox = self._lines_bbox(column_lines)
            if syn_bbox is None:
                continue
            syn_block = {"lines": column_lines, "bbox": syn_bbox}
            blk_info, ph_counter = self._extract_paragraph(
                syn_block, page_rect, ph_counter,
            )
            if blk_info:
                blk_info.col_right_edge = right_edge
                result.append(blk_info)

        return result, ph_counter

    @staticmethod
    def _lines_bbox(
        lines: list[dict],
    ) -> tuple[float, float, float, float] | None:
        """Compute bounding box encompassing all visible spans."""
        coords: list[tuple] = []
        for line in lines:
            for s in line.get("spans", []):
                if s.get("text", "").strip():
                    coords.append(s["bbox"])
        if not coords:
            return None
        return (
            min(c[0] for c in coords),
            min(c[1] for c in coords),
            max(c[2] for c in coords),
            max(c[3] for c in coords),
        )

    # ------------------------------------------------------------------
    # Extract one paragraph block
    # ------------------------------------------------------------------

    def _extract_paragraph(
        self,
        block: dict,
        page_rect: fitz.Rect,
        ph_counter: int,
    ) -> tuple[_BlockInfo | None, int]:
        line_texts: list[str] = []
        span_rects: list[fitz.Rect] = []
        placeholders: dict[str, str] = {}
        first_meta: dict | None = None

        for line in block.get("lines", []):
            lt, sr, ph, fm, ph_counter = self._extract_line_text(
                line, page_rect, ph_counter,
            )
            if lt:
                line_texts.append(lt)
            span_rects.extend(sr)
            placeholders.update(ph)
            if first_meta is None and fm is not None:
                first_meta = fm

        if not line_texts or first_meta is None:
            return None, ph_counter

        paragraph = self._join_lines(line_texts)
        if not paragraph.strip():
            return None, ph_counter

        return _BlockInfo(
            rect=fitz.Rect(block["bbox"]),
            text=paragraph,
            font_size=first_meta.get("size", 11),
            color=self._int_to_rgb(first_meta.get("color", 0)),
            span_rects=span_rects,
            placeholders=placeholders,
            kind="paragraph",
        ), ph_counter

    # ------------------------------------------------------------------
    # Extract table lines (each Y-group = one translation unit)
    # ------------------------------------------------------------------

    def _extract_table_lines(
        self,
        block: dict,
        page_rect: fitz.Rect,
        ph_counter: int,
    ) -> list[_BlockInfo]:
        """Group lines by Y position and create one _BlockInfo per row."""
        lines = block.get("lines", [])
        block_rect = fitz.Rect(block["bbox"])

        # Group lines by Y
        y_groups: dict[float, list] = {}
        for line in lines:
            spans = line.get("spans", [])
            if not spans:
                continue
            y_key = round(spans[0]["bbox"][1], 1)
            y_groups.setdefault(y_key, []).append(line)

        result: list[_BlockInfo] = []
        first_meta: dict | None = None

        for y_key in sorted(y_groups.keys()):
            group_lines = y_groups[y_key]
            row_text_parts: list[str] = []
            row_rects: list[fitz.Rect] = []
            placeholders: dict[str, str] = {}

            for line in group_lines:
                lt, sr, ph, fm, ph_counter = self._extract_line_text(
                    line, page_rect, ph_counter,
                )
                if lt:
                    row_text_parts.append(lt)
                row_rects.extend(sr)
                placeholders.update(ph)
                if first_meta is None and fm is not None:
                    first_meta = fm

            row_text = "  ".join(row_text_parts)  # tab-like separation
            if not row_text.strip():
                continue

            # Union rect for this row
            if row_rects:
                union = row_rects[0]
                for r in row_rects[1:]:
                    union |= r
            else:
                union = block_rect

            result.append(_BlockInfo(
                rect=fitz.Rect(
                    block_rect.x0, y_key,
                    block_rect.x1, y_key + (first_meta or {}).get("size", 9) * 1.3,
                ),
                text=row_text,
                font_size=(first_meta or {}).get("size", 9),
                color=self._int_to_rgb(
                    (first_meta or {}).get("color", 0),
                ),
                span_rects=row_rects,
                placeholders=placeholders,
                kind="table_line",
                line_y=y_key,
            ))

        return result

    # ------------------------------------------------------------------
    # Core: extract text from one line (shared by paragraph & table)
    # ------------------------------------------------------------------

    def _extract_line_text(
        self,
        line: dict,
        page_rect: fitz.Rect,
        ph_counter: int,
    ) -> tuple[str, list[fitz.Rect], dict[str, str], dict | None, int]:
        """Return (line_text, span_rects, placeholders, first_meta, ph_counter)."""
        spans = line.get("spans", [])
        if not spans:
            return "", [], {}, None, ph_counter

        line_text = ""
        span_rects: list[fitz.Rect] = []
        placeholders: dict[str, str] = {}
        first_meta: dict | None = None
        prev_x1: float | None = None

        for span in spans:
            text = span.get("text", "")

            # --- Whitespace spans: insert a space (THE CRITICAL FIX) ---
            if not text.strip():
                if text and line_text and not line_text.endswith(" "):
                    line_text += " "
                if text:
                    prev_x1 = span["bbox"][2]
                continue

            x0 = span["bbox"][0]
            x1 = span["bbox"][2]
            font_size = span.get("size", 11)
            font = span.get("font", "")

            # --- Gap/space detection ---
            if prev_x1 is not None and line_text:
                gap = x0 - prev_x1
                if gap > font_size * 0.10 and not line_text.endswith(" "):
                    line_text += " "

            # --- Math placeholder or regular text ---
            if _is_math_font(font) or _has_math_chars(text):
                tag = f"MXYZ{ph_counter}"
                ph_counter += 1
                placeholders[tag] = text.strip()
                line_text += tag
            else:
                line_text += text

            prev_x1 = x1
            span_rects.append(fitz.Rect(span["bbox"]))
            if first_meta is None:
                first_meta = span

        stripped = line_text.strip()
        return stripped, span_rects, placeholders, first_meta, ph_counter

    # ------------------------------------------------------------------
    # Translation (batched paragraphs)
    # ------------------------------------------------------------------

    def _batch_translate(
        self, blocks: list[_BlockInfo], src: str, tgt: str,
    ) -> list[str]:
        SEP = "\n@@PARA@@\n"
        results: list[str] = [""] * len(blocks)
        n = len(blocks)
        i = 0

        while i < n:
            batch = blocks[i : i + self.BLOCKS_PER_GROUP]

            if len(batch) == 1:
                t = self._provider.safe_translate(
                    batch[0].text, src, tgt, mode="pdf",
                )
                results[i] = t.strip()
                i += self.BLOCKS_PER_GROUP
                continue

            combined = SEP.join(b.text for b in batch)
            translated = self._provider.safe_translate(
                combined, src, tgt, mode="pdf",
            )
            parts = translated.split("@@PARA@@")

            if len(parts) == len(batch):
                for j, part in enumerate(parts):
                    results[i + j] = part.strip()
            else:
                logger.warning(
                    "Separator mangled (%d parts vs %d blocks), falling back",
                    len(parts), len(batch),
                )
                for j, b in enumerate(batch):
                    t = self._provider.safe_translate(
                        b.text, src, tgt, mode="pdf",
                    )
                    results[i + j] = t.strip()

            i += self.BLOCKS_PER_GROUP

        return results

    # ------------------------------------------------------------------
    # Write: paragraph with word wrapping
    # ------------------------------------------------------------------

    def _write_paragraph(
        self, page: fitz.Page, blk: _BlockInfo, text: str, font_name: str,
    ) -> None:
        rect = blk.rect
        fs = blk.font_size
        color = blk.color

        # Use column-aware right edge (set during extraction)
        if blk.col_right_edge > 0:
            right_edge = blk.col_right_edge
        else:
            # Fallback: simple heuristic
            page_mid = page.rect.width / 2
            if rect.x1 < page_mid + 20:
                right_edge = page_mid - 10
            elif rect.x0 > page_mid - 20:
                right_edge = page.rect.width - 36
            else:
                right_edge = page.rect.width - 36

        # Expanded rect: full column width, capped at page boundary
        max_y1 = min(
            rect.y0 + max(rect.height * 2.5, fs * 4),
            page.rect.height - 20,
        )
        write_rect = fitz.Rect(
            rect.x0,
            rect.y0,
            max(right_edge, rect.x1),
            max_y1,
        )

        # Start at 96% font size, shrink gently if needed
        base_size = fs * 0.96
        for attempt in range(30):
            size = base_size - attempt * 0.20
            if size < 5:
                size = 5
            rc = page.insert_textbox(
                write_rect, text,
                fontsize=size, fontname=font_name,
                fontfile=_VI_FONT_PATH, color=color,
                align=fitz.TEXT_ALIGN_LEFT,
            )
            if rc >= 0:
                return

        page.insert_textbox(
            write_rect, text,
            fontsize=5, fontname=font_name,
            fontfile=_VI_FONT_PATH, color=color,
            align=fitz.TEXT_ALIGN_LEFT,
        )

    # ------------------------------------------------------------------
    # Write: table line at original Y position
    # ------------------------------------------------------------------

    def _write_table_line(
        self, page: fitz.Page, blk: _BlockInfo, text: str, font_name: str,
    ) -> None:
        rect = blk.rect
        fs = blk.font_size
        color = blk.color

        write_rect = fitz.Rect(
            rect.x0, rect.y0,
            rect.x1, rect.y0 + fs * 1.4,
        )

        for attempt in range(8):
            size = fs * 0.90 - attempt * 0.3
            if size < 4:
                size = 4
            rc = page.insert_textbox(
                write_rect, text,
                fontsize=size, fontname=font_name,
                fontfile=_VI_FONT_PATH, color=color,
                align=fitz.TEXT_ALIGN_LEFT,
            )
            if rc >= 0:
                return

        page.insert_textbox(
            write_rect, text,
            fontsize=4, fontname=font_name,
            fontfile=_VI_FONT_PATH, color=color,
            align=fitz.TEXT_ALIGN_LEFT,
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _join_lines(lines: list[str]) -> str:
        """Join lines into paragraph, merging end-of-line hyphens."""
        if not lines:
            return ""
        result = lines[0]
        for line in lines[1:]:
            if result.endswith("-"):
                result = result[:-1] + line
            else:
                result += " " + line
        return result

    @staticmethod
    def _int_to_rgb(color_int: int) -> tuple[float, float, float]:
        r = ((color_int >> 16) & 0xFF) / 255.0
        g = ((color_int >> 8) & 0xFF) / 255.0
        b = (color_int & 0xFF) / 255.0
        return (r, g, b)
