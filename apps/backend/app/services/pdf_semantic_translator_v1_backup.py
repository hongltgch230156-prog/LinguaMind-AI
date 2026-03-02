"""Semantic PDF Translator — v1.0

Strategy:
  1. **Extract** semantic structure from the source PDF
     (title, headings, paragraphs, tables, images, formulas).
  2. **Translate** text elements via Gemini AI in efficient batches.
  3. **Render** a brand-new clean PDF with consistent single-column
     typography — deliberately discarding the original layout.

This approach avoids the formatting artefacts of in-place translation
and produces a professional, easy-to-read translated document.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from enum import Enum
from io import BytesIO
from pathlib import Path

import fitz  # PyMuPDF
from reportlab.lib.colors import HexColor, white
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm, mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Image as RLImage,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.services.translation_provider import TranslationProvider

logger = logging.getLogger(__name__)

# ═══════════════════════════════════════════════════════════════════════
# CONSTANTS & HELPERS
# ═══════════════════════════════════════════════════════════════════════

_MATH_FONT_RE = re.compile(
    r"(?i)(cmmi|cmsy|cmex|cmbsy|msam|msbm|symbol(?!a)|mathematic"
    r"|cambria\s*math|stix.*math|latinmodern.*math|mt\s*extra|euclid)",
)
_MATH_CHARS = set(
    "∑∫∂∞√≤≥±∓∇∆∏∐⊂⊃⊆⊇∈∉∅∀∃∧∨¬⊥⊤⟨⟩⟪⟫←→↔⇐⇒⇔≡≈≠≜≝∝∼≅⊕⊗⊖"
)
_LIGATURES = {"ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff", "ﬃ": "ffi", "ﬄ": "ffl"}

_ABSTRACT_LABELS: dict[str, str] = {
    "vi": "Tóm tắt",
    "en": "Abstract",
    "ja": "要約",
    "ko": "초록",
    "zh": "摘要",
    "fr": "Résumé",
    "de": "Zusammenfassung",
    "es": "Resumen",
}


def _is_math_font(name: str) -> bool:
    return bool(_MATH_FONT_RE.search(name))


def _has_math(text: str) -> bool:
    return any(ch in _MATH_CHARS for ch in text)


def _clean(text: str) -> str:
    for old, new in _LIGATURES.items():
        text = text.replace(old, new)
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def _xml_esc(text: str) -> str:
    """Escape text for reportlab's XML-based Paragraph."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _similarity(a: str, b: str) -> float:
    """Quick word-overlap Jaccard similarity."""
    wa = set(a.split())
    wb = set(b.split())
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / len(wa | wb)


# ═══════════════════════════════════════════════════════════════════════
# DATA TYPES
# ═══════════════════════════════════════════════════════════════════════


class ElemType(str, Enum):
    TITLE = "title"
    HEADING = "heading"
    SUBHEADING = "subheading"
    PARAGRAPH = "paragraph"
    ABSTRACT = "abstract"
    FIGURE = "figure"
    FORMULA = "formula"
    TABLE = "table"
    CAPTION = "caption"
    REFERENCE = "reference"
    LIST_ITEM = "list_item"


@dataclass
class SemElement:
    kind: ElemType
    text: str = ""
    translated: str = ""
    level: int = 1
    image_bytes: bytes | None = None
    image_width: float = 0
    image_height: float = 0
    table_data: list[list[str]] | None = None
    translated_table: list[list[str]] | None = None
    font_size: float = 0
    is_bold: bool = False
    page_num: int = 0
    y_pos: float = 0


# ═══════════════════════════════════════════════════════════════════════
# FONT REGISTRATION (singleton)
# ═══════════════════════════════════════════════════════════════════════

_FONT_NAME: str | None = None


def _register_fonts() -> str:
    """Register Vietnamese-capable font family. Returns family name."""
    global _FONT_NAME
    if _FONT_NAME is not None:
        return _FONT_NAME

    families = [
        {
            "name": "LMFont",
            "normal": "C:/Windows/Fonts/arial.ttf",
            "bold": "C:/Windows/Fonts/arialbd.ttf",
            "italic": "C:/Windows/Fonts/ariali.ttf",
            "bi": "C:/Windows/Fonts/arialbi.ttf",
        },
        {
            "name": "LMFont",
            "normal": "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "bold": "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "italic": "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf",
            "bi": "/usr/share/fonts/truetype/dejavu/DejaVuSans-BoldOblique.ttf",
        },
    ]

    for fs in families:
        paths = [fs["normal"], fs["bold"], fs["italic"], fs["bi"]]
        if all(Path(p).exists() for p in paths):
            pdfmetrics.registerFont(TTFont(fs["name"], fs["normal"]))
            pdfmetrics.registerFont(TTFont(f'{fs["name"]}-Bold', fs["bold"]))
            pdfmetrics.registerFont(TTFont(f'{fs["name"]}-Italic', fs["italic"]))
            pdfmetrics.registerFont(TTFont(f'{fs["name"]}-BI', fs["bi"]))
            pdfmetrics.registerFontFamily(
                fs["name"],
                normal=fs["name"],
                bold=f'{fs["name"]}-Bold',
                italic=f'{fs["name"]}-Italic',
                boldItalic=f'{fs["name"]}-BI',
            )
            _FONT_NAME = fs["name"]
            logger.info("Registered font family: %s", fs["name"])
            return fs["name"]

    _FONT_NAME = "Helvetica"
    return "Helvetica"


# ═══════════════════════════════════════════════════════════════════════
# PARAGRAPH STYLES
# ═══════════════════════════════════════════════════════════════════════

_STYLES_CACHE: dict[str, ParagraphStyle] | None = None


def _build_styles(font: str) -> dict[str, ParagraphStyle]:
    global _STYLES_CACHE
    if _STYLES_CACHE is not None:
        return _STYLES_CACHE

    navy = HexColor("#1a365d")
    dark = HexColor("#1e293b")
    gray = HexColor("#64748b")
    accent = HexColor("#2563eb")

    s: dict[str, ParagraphStyle] = {
        "title": ParagraphStyle(
            "LM_Title",
            fontName=f"{font}-Bold",
            fontSize=20,
            leading=26,
            textColor=navy,
            alignment=TA_CENTER,
            spaceAfter=6 * mm,
        ),
        "authors": ParagraphStyle(
            "LM_Authors",
            fontName=font,
            fontSize=10,
            leading=14,
            textColor=gray,
            alignment=TA_CENTER,
            spaceAfter=8 * mm,
        ),
        "heading": ParagraphStyle(
            "LM_Heading",
            fontName=f"{font}-Bold",
            fontSize=14,
            leading=18,
            textColor=navy,
            spaceBefore=10 * mm,
            spaceAfter=3 * mm,
        ),
        "subheading": ParagraphStyle(
            "LM_Sub",
            fontName=f"{font}-Bold",
            fontSize=12,
            leading=15,
            textColor=dark,
            spaceBefore=6 * mm,
            spaceAfter=2 * mm,
        ),
        "body": ParagraphStyle(
            "LM_Body",
            fontName=font,
            fontSize=11,
            leading=16,
            textColor=dark,
            alignment=TA_JUSTIFY,
            spaceAfter=3 * mm,
        ),
        "abstract_head": ParagraphStyle(
            "LM_AbsH",
            fontName=f"{font}-Bold",
            fontSize=11,
            leading=14,
            textColor=navy,
            alignment=TA_CENTER,
            spaceAfter=2 * mm,
        ),
        "abstract": ParagraphStyle(
            "LM_Abs",
            fontName=f"{font}-Italic",
            fontSize=10,
            leading=14,
            textColor=dark,
            alignment=TA_JUSTIFY,
            leftIndent=1.5 * cm,
            rightIndent=1.5 * cm,
            spaceAfter=3 * mm,
        ),
        "caption": ParagraphStyle(
            "LM_Caption",
            fontName=f"{font}-Italic",
            fontSize=9,
            leading=12,
            textColor=gray,
            alignment=TA_CENTER,
            spaceBefore=2 * mm,
            spaceAfter=5 * mm,
        ),
        "reference": ParagraphStyle(
            "LM_Ref",
            fontName=font,
            fontSize=9,
            leading=12,
            textColor=dark,
            spaceAfter=1 * mm,
            leftIndent=8 * mm,
            firstLineIndent=-8 * mm,
        ),
        "list_item": ParagraphStyle(
            "LM_List",
            fontName=font,
            fontSize=11,
            leading=16,
            textColor=dark,
            leftIndent=8 * mm,
            firstLineIndent=-4 * mm,
            spaceAfter=1.5 * mm,
        ),
        "footer": ParagraphStyle(
            "LM_Footer",
            fontName=font,
            fontSize=8,
            textColor=gray,
            alignment=TA_CENTER,
        ),
    }
    _STYLES_CACHE = s
    return s


# ═══════════════════════════════════════════════════════════════════════
# EXTRACTION
# ═══════════════════════════════════════════════════════════════════════


class PdfSemanticExtractor:
    """Extracts semantic structure from a PDF document."""

    def extract(self, pdf_bytes: bytes) -> list[SemElement]:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")

        # Detect the dominant (body) font size
        body_size = self._detect_body_size(doc)
        logger.info("Body font size detected: %.1f pt", body_size)

        elements: list[SemElement] = []
        for page_num in range(len(doc)):
            page = doc[page_num]
            page_elems = self._extract_page(doc, page, page_num, body_size)
            elements.extend(page_elems)

        doc.close()
        return self._post_process(elements)

    # ── body size detection ───────────────────────────────────────────

    def _detect_body_size(self, doc: fitz.Document) -> float:
        counter: Counter[float] = Counter()
        for pn in range(min(len(doc), 6)):
            page = doc[pn]
            raw = page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE)
            for blk in raw.get("blocks", []):
                if blk.get("type") != 0:
                    continue
                for ln in blk.get("lines", []):
                    for sp in ln.get("spans", []):
                        t = sp.get("text", "").strip()
                        if len(t) > 3:
                            counter[round(sp.get("size", 0), 1)] += len(t)
        return counter.most_common(1)[0][0] if counter else 10.0

    # ── per-page extraction ───────────────────────────────────────────

    def _extract_page(
        self,
        doc: fitz.Document,
        page: fitz.Page,
        page_num: int,
        body_size: float,
    ) -> list[SemElement]:
        raw = page.get_text(
            "dict",
            flags=fitz.TEXT_PRESERVE_WHITESPACE | fitz.TEXT_PRESERVE_IMAGES,
        )
        page_rect = page.rect
        elements: list[SemElement] = []

        # ── 1. Detect tables → rasterise as screenshots from source ─
        table_rects: list[fitz.Rect] = []
        try:
            tables = page.find_tables()
            for table in tables:
                trect = fitz.Rect(table.bbox)
                table_rects.append(trect)
                # Screenshot the table region from the source PDF
                tbl_img = self._rasterise(page, trect, page_num, ElemType.TABLE)
                if tbl_img:
                    tbl_img.y_pos = trect.y0
                    elements.append(tbl_img)
        except Exception as exc:
            logger.debug("find_tables() failed: %s", exc)

        # ── 2. Column detection for reading-order normalisation ───────
        is_two_col, gap_center = self._detect_columns(raw, page_rect)

        blocks = raw.get("blocks", [])
        if is_two_col:
            blocks = self._reorder_blocks(blocks, gap_center, page_rect)
            # Split text blocks that span both columns
            split: list[dict] = []
            for b in blocks:
                if b.get("type", 0) != 0:
                    split.append(b)
                    continue
                bb = fitz.Rect(b["bbox"])
                if bb.x0 < gap_center - 20 and bb.x1 > gap_center + 20:
                    lb, rb = self._split_block_at(b, gap_center)
                    if lb:
                        split.append(lb)
                    if rb:
                        split.append(rb)
                else:
                    split.append(b)
            blocks = split

        # Track image bboxes captured from type-1 blocks (avoid dups)
        captured_img_rects: list[fitz.Rect] = []

        for block in blocks:
            btype = block.get("type", 0)
            block_bbox = fitz.Rect(block["bbox"])

            # ── Image block ───────────────────────────────────────────
            if btype == 1:
                img_bytes = block.get("image")
                w = block.get("width", 0)
                h = block.get("height", 0)
                if img_bytes and w >= 40 and h >= 40:
                    # Skip huge background images (>70 % of page area)
                    blk_area = block_bbox.get_area()
                    if blk_area < page_rect.get_area() * 0.70:
                        captured_img_rects.append(block_bbox)
                        elements.append(
                            SemElement(
                                kind=ElemType.FIGURE,
                                image_bytes=img_bytes,
                                image_width=w,
                                image_height=h,
                                page_num=page_num,
                                y_pos=block_bbox.y0,
                            )
                        )
                continue

            # ── Text block ────────────────────────────────────────────
            if btype != 0:
                continue

            bbox = fitz.Rect(block["bbox"])

            # Skip blocks that overlap a detected table region
            if table_rects and self._overlaps_any(bbox, table_rects):
                continue

            # Skip page headers / footers (short text at page edges)
            if bbox.y0 < 40 or bbox.y1 > page_rect.height - 30:
                text = self._block_text(block)
                if len(text) < 80:
                    continue

            # Skip watermarks
            if self._is_watermark(block, page_rect):
                continue

            # Formula → rasterise as image (keep original)
            if self._is_formula(block):
                img_el = self._rasterise(page, bbox, page_num, ElemType.FORMULA)
                if img_el:
                    img_el.y_pos = bbox.y0
                    elements.append(img_el)
                continue

            # Table heuristic fallback (block not caught by find_tables)
            if self._is_table(block):
                tbl_el = self._rasterise(page, bbox, page_num, ElemType.TABLE)
                if tbl_el:
                    tbl_el.y_pos = bbox.y0
                    elements.append(tbl_el)
                continue

            # Classify text block
            el = self._classify(block, body_size, page_rect, page_num)
            if el:
                el.y_pos = bbox.y0
                elements.append(el)

        # ── 3. Backup image extraction via page.get_images() ──────────
        try:
            for img_info in page.get_images(full=True):
                xref = img_info[0]
                try:
                    img_rects = page.get_image_rects(xref)
                    for rect in img_rects:
                        if rect.is_empty or rect.is_infinite:
                            continue
                        if rect.width < 40 or rect.height < 40:
                            continue
                        if rect.get_area() > page_rect.get_area() * 0.70:
                            continue
                        # Skip if already captured by type-1 block
                        if self._overlaps_any(rect, captured_img_rects, 0.5):
                            continue
                        # Skip if inside a table region
                        if table_rects and self._overlaps_any(
                            rect, table_rects, 0.5
                        ):
                            continue
                        img_data = doc.extract_image(xref)
                        if img_data and img_data.get("image"):
                            captured_img_rects.append(rect)
                            elements.append(
                                SemElement(
                                    kind=ElemType.FIGURE,
                                    image_bytes=img_data["image"],
                                    image_width=img_data.get(
                                        "width", rect.width
                                    ),
                                    image_height=img_data.get(
                                        "height", rect.height
                                    ),
                                    page_num=page_num,
                                    y_pos=rect.y0,
                                )
                            )
                except Exception:
                    continue
        except Exception as exc:
            logger.debug("Backup image extraction failed: %s", exc)

        # Sort by vertical position for correct reading order
        elements.sort(key=lambda e: e.y_pos)

        return elements

    # ── text helpers ──────────────────────────────────────────────────

    @staticmethod
    def _block_text(block: dict) -> str:
        lines: list[str] = []
        for ln in block.get("lines", []):
            line_t = ""
            prev_x1: float | None = None
            for sp in ln.get("spans", []):
                txt = sp.get("text", "")
                if not txt.strip():
                    if txt and line_t and not line_t.endswith(" "):
                        line_t += " "
                    continue
                x0 = sp["bbox"][0]
                fsz = sp.get("size", 10)
                if prev_x1 is not None and line_t:
                    gap = x0 - prev_x1
                    if gap > fsz * 0.12 and not line_t.endswith(" "):
                        line_t += " "
                line_t += txt
                prev_x1 = sp["bbox"][2]
            stripped = line_t.strip()
            if stripped:
                lines.append(stripped)
        # Join lines merging end-of-line hyphens
        if not lines:
            return ""
        result = lines[0]
        for ln in lines[1:]:
            if result.endswith("-"):
                result = result[:-1] + ln
            else:
                result += " " + ln
        return _clean(result)

    @staticmethod
    def _block_font(block: dict) -> tuple[float, bool]:
        """Return (dominant_size, is_bold)."""
        sizes: Counter[float] = Counter()
        bold_n = total_n = 0
        for ln in block.get("lines", []):
            for sp in ln.get("spans", []):
                t = sp.get("text", "").strip()
                if not t:
                    continue
                n = len(t)
                sizes[round(sp.get("size", 0), 1)] += n
                total_n += n
                font_lower = sp.get("font", "").lower()
                if (
                    "bold" in font_lower
                    or "heavy" in font_lower
                    or "black" in font_lower
                    or "cmbx" in font_lower      # Computer Modern Bold Extended
                    or "cmssbx" in font_lower     # CM Sans Bold Extended
                    or font_lower.endswith("-b")
                ):
                    bold_n += n
        if not sizes:
            return 0.0, False
        return sizes.most_common(1)[0][0], bold_n > total_n * 0.5

    # ── classification ────────────────────────────────────────────────

    def _classify(
        self,
        block: dict,
        body_size: float,
        page_rect: fitz.Rect,
        page_num: int,
    ) -> SemElement | None:
        text = self._block_text(block)
        if not text:
            return None

        fs, bold = self._block_font(block)
        bbox = fitz.Rect(block["bbox"])

        # -- Title (page 0 only, much larger, roughly centred) --
        if page_num == 0 and fs > body_size * 1.4:
            cx = (bbox.x0 + bbox.x1) / 2
            if abs(cx - page_rect.width / 2) < page_rect.width * 0.2:
                return SemElement(
                    kind=ElemType.TITLE,
                    text=text,
                    font_size=fs,
                    is_bold=bold,
                    page_num=page_num,
                )

        # -- Abstract (starts with "abstract") --
        if text.strip().lower().startswith("abstract"):
            return SemElement(
                kind=ElemType.ABSTRACT,
                text=text,
                font_size=fs,
                page_num=page_num,
            )

        # -- Section heading: bold + larger --
        heading_pat = re.match(
            r"^(?:\d+\.?\s|[IVX]+\.?\s|[A-Z]\.?\s)", text.strip()
        )
        if fs > body_size * 1.15 and bold:
            return SemElement(
                kind=ElemType.HEADING,
                level=1,
                text=text,
                font_size=fs,
                is_bold=True,
                page_num=page_num,
            )
        if bold and heading_pat and len(text) < 200:
            return SemElement(
                kind=ElemType.HEADING,
                level=1,
                text=text,
                font_size=fs,
                is_bold=True,
                page_num=page_num,
            )

        # -- Subheading: smaller bold --
        if fs > body_size * 1.05 and bold:
            return SemElement(
                kind=ElemType.SUBHEADING,
                level=2,
                text=text,
                font_size=fs,
                is_bold=True,
                page_num=page_num,
            )
        if bold and len(text) < 150:
            sub_pat = re.match(r"^(?:\d+\.\d+\.?\s|[A-Z]\.\d+\.?\s)", text.strip())
            if sub_pat:
                return SemElement(
                    kind=ElemType.SUBHEADING,
                    level=2,
                    text=text,
                    font_size=fs,
                    is_bold=True,
                    page_num=page_num,
                )

        # -- Caption (smaller + starts with Fig/Table pattern) --
        if fs < body_size * 0.95:
            if re.match(
                r"(?i)^(fig\.?|figure|table|bảng|hình)\s", text.strip()
            ):
                return SemElement(
                    kind=ElemType.CAPTION,
                    text=text,
                    font_size=fs,
                    page_num=page_num,
                )

        # -- Reference entry: starts with [number] --
        if re.match(r"^\[\d+\]", text.strip()):
            return SemElement(
                kind=ElemType.REFERENCE,
                text=text,
                font_size=fs,
                page_num=page_num,
            )

        # -- List item: starts with bullet / dash --
        if re.match(r"^[•·\-–—]\s", text.strip()):
            return SemElement(
                kind=ElemType.LIST_ITEM,
                text=text,
                font_size=fs,
                page_num=page_num,
            )

        # -- Default: paragraph --
        return SemElement(
            kind=ElemType.PARAGRAPH,
            text=text,
            font_size=fs,
            is_bold=bold,
            page_num=page_num,
        )

    # ── column detection & reorder ────────────────────────────────────

    def _detect_columns(
        self, raw: dict, page_rect: fitz.Rect
    ) -> tuple[bool, float]:
        """Return (is_two_column, gap_center_x)."""
        centres: list[float] = []
        for blk in raw.get("blocks", []):
            if blk.get("type") != 0:
                continue
            for ln in blk.get("lines", []):
                for sp in ln.get("spans", []):
                    t = sp.get("text", "").strip()
                    if not t:
                        continue
                    b = sp["bbox"]
                    cx = (b[0] + b[2]) / 2
                    w = b[2] - b[0]
                    if 50 < cx < page_rect.width - 50 and w < page_rect.width * 0.4:
                        centres.append(cx)

        if len(centres) < 20:
            return False, 0.0

        mid = page_rect.width / 2
        left = sum(1 for x in centres if x < mid - 20)
        right = sum(1 for x in centres if x > mid + 20)
        gap = sum(1 for x in centres if mid - 20 <= x <= mid + 20)
        total = left + right + gap
        if total == 0:
            return False, 0.0

        if gap / total < 0.05 and left > 10 and right > 10:
            return True, mid
        return False, 0.0

    @staticmethod
    def _reorder_blocks(
        blocks: list[dict], gap_center: float, page_rect: fitz.Rect
    ) -> list[dict]:
        left: list[tuple[float, dict]] = []
        right: list[tuple[float, dict]] = []
        full_top: list[tuple[float, dict]] = []
        full_bot: list[tuple[float, dict]] = []

        for b in blocks:
            bbox = fitz.Rect(b["bbox"])
            cy = bbox.y0
            cx = (bbox.x0 + bbox.x1) / 2

            if bbox.x0 < gap_center - 20 and bbox.x1 > gap_center + 20:
                (full_top if cy < 120 else full_bot).append((cy, b))
            elif cx < gap_center:
                left.append((cy, b))
            else:
                right.append((cy, b))

        left.sort()
        right.sort()
        full_top.sort()
        full_bot.sort()

        return (
            [b for _, b in full_top]
            + [b for _, b in left]
            + [b for _, b in right]
            + [b for _, b in full_bot]
        )

    # ── block splitting ─────────────────────────────────────────────

    @staticmethod
    def _split_block_at(
        block: dict, gap_x: float
    ) -> tuple[dict | None, dict | None]:
        """Split a text block into left/right halves at *gap_x*."""
        left_lines: list[dict] = []
        right_lines: list[dict] = []

        for line in block.get("lines", []):
            left_spans: list[dict] = []
            right_spans: list[dict] = []
            for sp in line.get("spans", []):
                cx = (sp["bbox"][0] + sp["bbox"][2]) / 2
                if cx < gap_x:
                    left_spans.append(sp)
                else:
                    right_spans.append(sp)
            if left_spans:
                left_lines.append({"spans": left_spans})
            if right_spans:
                right_lines.append({"spans": right_spans})

        def _synth(lines: list[dict]) -> dict | None:
            if not lines:
                return None
            bboxes = [
                sp["bbox"]
                for ln in lines
                for sp in ln["spans"]
                if sp.get("text", "").strip()
            ]
            if not bboxes:
                return None
            return {
                "type": 0,
                "lines": lines,
                "bbox": [
                    min(b[0] for b in bboxes),
                    min(b[1] for b in bboxes),
                    max(b[2] for b in bboxes),
                    max(b[3] for b in bboxes),
                ],
            }

        return _synth(left_lines), _synth(right_lines)

    # ── overlap helper ────────────────────────────────────────────────

    @staticmethod
    def _overlaps_any(
        rect: fitz.Rect,
        rects: list[fitz.Rect],
        threshold: float = 0.3,
    ) -> bool:
        """Check if *rect* overlaps significantly with any rect in *rects*."""
        for r in rects:
            intersection = rect & r
            if intersection.is_empty:
                continue
            overlap_area = intersection.get_area()
            min_area = min(rect.get_area(), r.get_area())
            if min_area > 0 and overlap_area / min_area > threshold:
                return True
        return False

    # ── detection helpers ─────────────────────────────────────────────

    @staticmethod
    def _is_watermark(block: dict, page_rect: fitz.Rect) -> bool:
        all_text = ""
        max_size = 0.0
        for ln in block.get("lines", []):
            for sp in ln.get("spans", []):
                all_text += sp.get("text", "")
                sz = sp.get("size", 0)
                if sz > max_size:
                    max_size = sz
        blk_area = fitz.Rect(block["bbox"]).get_area()
        page_area = page_rect.get_area()
        if max_size > 28 and blk_area / page_area > 0.02:
            return True
        if re.search(r"(?i)(accepted\s*manuscript|article\s*in\s*press)", all_text):
            return True
        return False

    @staticmethod
    def _is_formula(block: dict) -> bool:
        total = math_n = 0
        for ln in block.get("lines", []):
            for sp in ln.get("spans", []):
                t = sp.get("text", "").strip()
                if not t:
                    continue
                n = len(t)
                total += n
                if _is_math_font(sp.get("font", "")) or _has_math(t):
                    math_n += n
        return total > 0 and math_n / total > 0.25

    @staticmethod
    def _is_table(block: dict) -> bool:
        lines = block.get("lines", [])
        if len(lines) < 4:
            return False

        # Collect full text — long flowing text is never a table
        full_text = ""
        for ln in lines:
            for sp in ln.get("spans", []):
                full_text += sp.get("text", "")
        if len(full_text.strip()) > 1500:
            return False

        # Group spans by Y row
        row_xs: dict[float, list[float]] = {}
        for ln in lines:
            for sp in ln.get("spans", []):
                t = sp.get("text", "").strip()
                if not t:
                    continue
                y = round(sp["bbox"][1], 0)
                x = round(sp["bbox"][0], 0)
                matched_y = None
                for ey in row_xs:
                    if abs(ey - y) < 3:
                        matched_y = ey
                        break
                if matched_y is not None:
                    row_xs[matched_y].append(x)
                else:
                    row_xs[y] = [x]

        if len(row_xs) < 3:
            return False

        # Count rows that have >= 2 spatially distinct cells (> 20 pt apart)
        multi_cell_rows = 0
        for _y, xs in row_xs.items():
            clusters: list[float] = []
            for x in sorted(xs):
                if not clusters or x - clusters[-1] > 20:
                    clusters.append(x)
            if len(clusters) >= 2:
                multi_cell_rows += 1

        return multi_cell_rows >= 3 and multi_cell_rows >= len(row_xs) * 0.5

    @staticmethod
    def _parse_table(block: dict) -> list[list[str]]:
        rows_map: dict[float, list[tuple[float, str]]] = {}
        for ln in block.get("lines", []):
            for sp in ln.get("spans", []):
                y = round(sp["bbox"][1], 0)
                x = sp["bbox"][0]
                t = sp.get("text", "").strip()
                if not t:
                    continue
                matched = False
                for ey in rows_map:
                    if abs(ey - y) < 3:
                        rows_map[ey].append((x, t))
                        matched = True
                        break
                if not matched:
                    rows_map[y] = [(x, t)]

        result: list[list[str]] = []
        for _y, cells in sorted(rows_map.items()):
            cells.sort(key=lambda c: c[0])
            result.append([t for _, t in cells])
        return result

    def _rasterise(
        self, page: fitz.Page, rect: fitz.Rect, pn: int, kind: ElemType
    ) -> SemElement | None:
        try:
            padded = fitz.Rect(
                rect.x0 - 2, rect.y0 - 2, rect.x1 + 2, rect.y1 + 2
            )
            pix = page.get_pixmap(clip=padded, dpi=200)
            return SemElement(
                kind=kind,
                image_bytes=pix.tobytes("png"),
                image_width=rect.width,
                image_height=rect.height,
                page_num=pn,
            )
        except Exception as exc:
            logger.warning("Rasterise failed: %s", exc)
            return None

    # ── post-process ──────────────────────────────────────────────────

    def _post_process(self, elements: list[SemElement]) -> list[SemElement]:
        result: list[SemElement] = []
        in_abstract = False
        in_references = False
        seen_title: str | None = None

        i = 0
        while i < len(elements):
            el = elements[i]
            low = el.text.strip().lower()

            # Track first title to de-duplicate (cover page + body page)
            if el.kind == ElemType.TITLE:
                if seen_title is None:
                    seen_title = low
                elif _similarity(low, seen_title) > 0.7:
                    i += 1
                    continue  # skip duplicate title

            # "Abstract" as standalone element → mark subsequent paras
            if el.kind == ElemType.ABSTRACT:
                in_abstract = True
                in_references = False
                # If just the word "Abstract" → skip (renderer adds label)
                if len(el.text.strip()) < 12:
                    i += 1
                    continue
                # otherwise keep as abstract content (strip the "Abstract" prefix)
                result.append(el)
                i += 1
                continue

            if el.kind in (ElemType.HEADING, ElemType.SUBHEADING):
                if low in ("abstract", "abstract."):
                    in_abstract = True
                    in_references = False
                    i += 1
                    continue  # skip the heading — renderer adds label
                if any(
                    kw in low
                    for kw in [
                        "introduction",
                        "1.",
                        "1 ",
                        "i.",
                        "i ",
                        "related",
                    ]
                ):
                    in_abstract = False
                if any(
                    kw in low
                    for kw in ["references", "bibliography", "tài liệu"]
                ):
                    in_references = True
                    in_abstract = False

            if in_abstract and el.kind == ElemType.PARAGRAPH:
                el.kind = ElemType.ABSTRACT

            if in_references and el.kind == ElemType.PARAGRAPH:
                el.kind = ElemType.REFERENCE

            # Drop empties
            if (
                not el.text.strip()
                and el.image_bytes is None
                and el.table_data is None
            ):
                i += 1
                continue

            result.append(el)
            i += 1

        return result


# ═══════════════════════════════════════════════════════════════════════
# RENDERING
# ═══════════════════════════════════════════════════════════════════════


class PdfCleanRenderer:
    """Renders a clean, single-column PDF from semantic elements."""

    MAX_IMG_W = 15 * cm
    MAX_IMG_H = 20 * cm

    def render(self, elements: list[SemElement], target_lang: str = "vi") -> bytes:
        font = _register_fonts()
        styles = _build_styles(font)

        buf = BytesIO()
        doc = SimpleDocTemplate(
            buf,
            pagesize=A4,
            leftMargin=2.5 * cm,
            rightMargin=2.5 * cm,
            topMargin=2.5 * cm,
            bottomMargin=2.5 * cm,
            title="LinguaMind AI — Translated Document",
            author="LinguaMind AI",
        )

        flowables = self._build_flowables(elements, styles, target_lang)

        # Page callback for footer
        page_cb = self._make_page_cb(font)
        try:
            doc.build(flowables, onFirstPage=page_cb, onLaterPages=page_cb)
        except Exception as exc:
            logger.error("ReportLab build failed: %s", exc)
            # Retry without Table flowables (most common cause of LayoutError)
            from reportlab.platypus.tables import Table as RLTable
            buf = BytesIO()
            doc = SimpleDocTemplate(
                buf,
                pagesize=A4,
                leftMargin=2.5 * cm,
                rightMargin=2.5 * cm,
                topMargin=2.5 * cm,
                bottomMargin=2.5 * cm,
            )
            safe_flowables = [f for f in flowables if not isinstance(f, RLTable)]
            if not safe_flowables:
                safe_flowables = [Paragraph("(Translation completed — rendering error)", styles["body"])]
            try:
                doc.build(safe_flowables, onFirstPage=page_cb, onLaterPages=page_cb)
            except Exception as exc2:
                logger.error("Fallback render also failed: %s", exc2)
                # Last resort: just text
                buf = BytesIO()
                doc = SimpleDocTemplate(buf, pagesize=A4)
                doc.build(
                    [Paragraph("(Translation completed — PDF rendering error)", styles["body"])],
                    onFirstPage=page_cb, onLaterPages=page_cb,
                )
        return buf.getvalue()

    @staticmethod
    def _make_page_cb(font_name: str):
        def _cb(canvas, doc):
            canvas.saveState()
            canvas.setFont(font_name, 8)
            canvas.setFillColor(HexColor("#94a3b8"))
            w, h = A4
            canvas.drawCentredString(w / 2, 1.2 * cm, f"— {canvas.getPageNumber()} —")
            canvas.drawRightString(w - 2.5 * cm, 1.2 * cm, "LinguaMind AI")
            canvas.restoreState()

        return _cb

    def _build_flowables(
        self,
        elements: list[SemElement],
        styles: dict[str, ParagraphStyle],
        target_lang: str,
    ) -> list:
        fl: list = []

        for el in elements:
          try:
            # Visual elements (images, tables, formulas) have no text — handle first
            if el.kind in (ElemType.FIGURE, ElemType.FORMULA, ElemType.TABLE):
                img_fl = self._img_flowable(el)
                if img_fl:
                    fl.append(Spacer(1, 3 * mm))
                    fl.append(img_fl)
                    fl.append(Spacer(1, 3 * mm))
                continue

            text = _xml_esc((el.translated or el.text).strip())
            if not text:
                continue

            if el.kind == ElemType.TITLE:
                fl.append(Spacer(1, 5 * mm))
                fl.append(Paragraph(text, styles["title"]))
                fl.append(Spacer(1, 3 * mm))

            elif el.kind == ElemType.HEADING:
                p = Paragraph(text, styles["heading"])
                fl.append(KeepTogether([Spacer(1, 4 * mm), p, Spacer(1, 1 * mm)]))

            elif el.kind == ElemType.SUBHEADING:
                p = Paragraph(text, styles["subheading"])
                fl.append(KeepTogether([p, Spacer(1, 1 * mm)]))

            elif el.kind == ElemType.ABSTRACT:
                # Render abstract label if this is the first abstract element
                if not fl or not any(
                    isinstance(f, Paragraph) and "LM_AbsH" in str(getattr(f, "style", ""))
                    for f in fl[-3:]
                ):
                    label = _ABSTRACT_LABELS.get(target_lang, "Abstract")
                    fl.append(Paragraph(label, styles["abstract_head"]))

                clean = re.sub(r"^(?i)abstract[\s\-—:]*", "", text).strip()
                if clean:
                    fl.append(Paragraph(clean, styles["abstract"]))
                fl.append(Spacer(1, 3 * mm))

            elif el.kind == ElemType.PARAGRAPH:
                fl.append(Paragraph(text, styles["body"]))

            elif el.kind == ElemType.LIST_ITEM:
                fl.append(Paragraph(text, styles["list_item"]))

            elif el.kind == ElemType.CAPTION:
                fl.append(Paragraph(text, styles["caption"]))

            elif el.kind == ElemType.REFERENCE:
                fl.append(Paragraph(text, styles["reference"]))

          except Exception as exc:
            logger.warning("Skipping element %s: %s", el.kind, exc)
            continue

        if not fl:
            fl.append(Paragraph("(No content extracted)", styles["body"]))

        return fl

    def _img_flowable(self, el: SemElement):
        if not el.image_bytes:
            return None
        try:
            buf = BytesIO(el.image_bytes)

            if el.kind in (ElemType.FORMULA, ElemType.TABLE):
                # Rasterised from source PDF at 200 DPI
                # image_width/image_height are in PDF points
                # At 200 DPI, pixels = points * 200/72
                # Display at original size: points = pixels * 72/200
                pix_w = el.image_width * 200.0 / 72.0
                pix_h = el.image_height * 200.0 / 72.0
                w = pix_w * 72.0 / 200.0  # back to points = original size
                h = pix_h * 72.0 / 200.0
            else:
                # Embedded images: pixel dimensions, assume 150 DPI
                w = el.image_width * 72.0 / 150.0
                h = el.image_height * 72.0 / 150.0

            # Scale to fit
            if w > self.MAX_IMG_W:
                scale = self.MAX_IMG_W / w
                w, h = self.MAX_IMG_W, h * scale
            if h > self.MAX_IMG_H:
                scale = self.MAX_IMG_H / h
                w, h = w * scale, self.MAX_IMG_H

            return RLImage(buf, width=w, height=h, hAlign="CENTER")
        except Exception as exc:
            logger.warning("Image flowable failed: %s", exc)
            return None

    # Maximum columns that can reasonably fit on an A4 page
    MAX_TABLE_COLS = 10

    def _table_flowable(self, el: SemElement, styles: dict):
        data = el.translated_table or el.table_data
        if not data:
            return None
        try:
            max_cols = max(len(r) for r in data)

            # Tables that are too wide for A4 → render as plain text
            if max_cols > self.MAX_TABLE_COLS:
                logger.info(
                    "Table has %d cols (>%d), rendering as text",
                    max_cols, self.MAX_TABLE_COLS,
                )
                return self._table_as_text(data, styles)

            font = _register_fonts()
            cell_style = ParagraphStyle(
                "LM_Cell", fontName=font, fontSize=9, leading=12
            )

            table_rows: list[list] = []
            for i, row in enumerate(data):
                cells = list(row) + [""] * (max_cols - len(row))
                styled: list = []
                for cell in cells:
                    ct = _xml_esc(str(cell))
                    if i == 0:
                        ct = f"<b>{ct}</b>"
                    styled.append(Paragraph(ct, cell_style))
                table_rows.append(styled)

            if not table_rows:
                return None

            # Compute column widths that fit the available page width
            avail_w = A4[0] - 5 * cm  # page width minus margins
            col_w = avail_w / max_cols
            col_widths = [col_w] * max_cols

            tbl = Table(table_rows, repeatRows=1, hAlign="CENTER",
                        colWidths=col_widths)
            tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), HexColor("#e2e8f0")),
                        ("TEXTCOLOR", (0, 0), (-1, 0), HexColor("#1e293b")),
                        ("ALIGN", (0, 0), (-1, -1), "LEFT"),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                        ("TOPPADDING", (0, 0), (-1, -1), 6),
                        ("LEFTPADDING", (0, 0), (-1, -1), 6),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                        ("GRID", (0, 0), (-1, -1), 0.5, HexColor("#cbd5e1")),
                        (
                            "ROWBACKGROUNDS",
                            (0, 1),
                            (-1, -1),
                            [white, HexColor("#f8fafc")],
                        ),
                    ]
                )
            )
            return tbl
        except Exception as exc:
            logger.warning("Table flowable failed: %s", exc)
            # fallback: render table as text
            try:
                return self._table_as_text(data, styles)
            except Exception:
                return None

    @staticmethod
    def _table_as_text(data: list[list[str]], styles: dict):
        """Render a table as simple text paragraphs (fallback for wide tables)."""
        lines: list[str] = []
        for i, row in enumerate(data):
            cells = [str(c).strip() for c in row if str(c).strip()]
            if not cells:
                continue
            line = " | ".join(cells)
            if i == 0:
                line = f"<b>{_xml_esc(line)}</b>"
            else:
                line = _xml_esc(line)
            lines.append(line)
        if not lines:
            return None
        text = "<br/>".join(lines)
        return Paragraph(text, styles["body"])


# ═══════════════════════════════════════════════════════════════════════
# TRANSLATION (batched)
# ═══════════════════════════════════════════════════════════════════════


class PdfSemanticTranslatorService:
    """Public API: extract → translate → render clean PDF."""

    BATCH_SIZE = 15
    SEP = "@@SEP@@"

    def __init__(self) -> None:
        self._provider = TranslationProvider()
        self._extractor = PdfSemanticExtractor()
        self._renderer = PdfCleanRenderer()

    def translate_pdf(
        self,
        pdf_bytes: bytes,
        source_language: str,
        target_language: str,
    ) -> bytes:
        logger.info("Starting semantic PDF translation")

        # 1. Extract
        elements = self._extractor.extract(pdf_bytes)
        logger.info("Extracted %d semantic elements", len(elements))

        # 2. Translate
        self._translate_elements(elements, source_language, target_language)

        # 3. Render
        out = self._renderer.render(elements, target_language)
        logger.info("Rendered clean PDF (%d bytes)", len(out))
        return out

    # ── batch text translation ────────────────────────────────────────

    def _translate_elements(
        self,
        elements: list[SemElement],
        src: str,
        tgt: str,
    ) -> None:
        # Gather translatable indices (skip images, formulas, tables — kept as-is)
        translatable: list[tuple[int, str]] = []
        for i, el in enumerate(elements):
            if el.kind in (ElemType.FIGURE, ElemType.FORMULA, ElemType.TABLE):
                continue
            if el.text.strip():
                translatable.append((i, el.text.strip()))

        total_batches = (len(translatable) + self.BATCH_SIZE - 1) // self.BATCH_SIZE
        logger.info("Translating %d text elements in %d batches (size %d)",
                     len(translatable), total_batches, self.BATCH_SIZE)

        for batch_num, batch_start in enumerate(
            range(0, len(translatable), self.BATCH_SIZE), 1
        ):
            batch = translatable[batch_start: batch_start + self.BATCH_SIZE]
            combined = f"\n{self.SEP}\n".join(t for _, t in batch)

            logger.info("Batch %d/%d: translating %d items...",
                        batch_num, total_batches, len(batch))

            try:
                translated = self._provider.translate(
                    combined, src, tgt, mode="document"
                )
            except Exception as exc:
                logger.warning("Batch %d/%d failed: %s", batch_num, total_batches, exc)
                for idx, orig in batch:
                    elements[idx].translated = orig
                continue

            parts = translated.split(self.SEP)
            if len(parts) == len(batch):
                for j, (idx, _) in enumerate(batch):
                    elements[idx].translated = parts[j].strip()
            else:
                # Separator mangled — fall back to individual calls
                logger.warning(
                    "SEP mismatch (%d parts vs %d items), retrying individually",
                    len(parts), len(batch),
                )
                for idx, orig in batch:
                    try:
                        elements[idx].translated = self._provider.translate(
                            orig, src, tgt, mode="text"
                        )
                    except Exception:
                        elements[idx].translated = orig

    # ── table translation ─────────────────────────────────────────────

    def _translate_table(self, el: SemElement, src: str, tgt: str) -> None:
        if not el.table_data:
            return

        # Flatten non-empty cells
        flat: list[str] = []
        for row in el.table_data:
            flat.extend(row)
        non_empty = [(i, c) for i, c in enumerate(flat) if c.strip()]

        if not non_empty:
            el.translated_table = el.table_data
            return

        combined = f"\n{self.SEP}\n".join(c for _, c in non_empty)
        try:
            translated = self._provider.translate(combined, src, tgt, mode="document")
            parts = translated.split(self.SEP)
        except Exception:
            el.translated_table = el.table_data
            return

        result = list(flat)
        for j, (orig_idx, _) in enumerate(non_empty):
            if j < len(parts):
                result[orig_idx] = parts[j].strip()

        # Rebuild rows
        el.translated_table = []
        idx = 0
        for row in el.table_data:
            new_row = result[idx: idx + len(row)]
            el.translated_table.append(new_row)
            idx += len(row)
