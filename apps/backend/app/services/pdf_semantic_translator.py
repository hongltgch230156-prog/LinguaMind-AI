"""
PDF Semantic Translator — overlay approach.

Keeps original layout, images, tables, formulas intact.
Only redacts text blocks → overlays translated text in place.
"""

from __future__ import annotations

import logging
from typing import List

import fitz
import re

from app.services.translation_provider import TranslationProvider

logger = logging.getLogger(__name__)

# =========================
# CONFIG
# =========================

MAX_SHRINK_RATIO = 0.88
LINE_HEIGHT_RATIO = 1.28
MIN_FONT_SIZE = 7
BATCH_SIZE = 40
FONT_PATH = "C:/Windows/Fonts/arial.ttf"
FONT_NAME = "arial"


# =========================
# PARAGRAPH MODEL
# =========================

class Paragraph:
    def __init__(self, x, y, width, height, font_size, text, color):
        self.x = x
        self.y = y
        self.width = width
        self.original_height = height
        self.font_size = font_size
        self.original_text = text
        self.color = color  # [MỚI] Lưu lại màu sắc nguyên bản
        self.translated: str | None = None


# =========================
# LAYOUT ENGINE
# =========================

class LayoutEngine:
    def __init__(self, page):
        self.page = page

    def render_paragraph(self, paragraph: Paragraph):
        text = paragraph.translated
        if not text:
            return

        expanded_height = paragraph.original_height * 1.15
        
        rect = fitz.Rect(
            paragraph.x,
            paragraph.y,
            paragraph.x + paragraph.width,
            paragraph.y + expanded_height,
        )

        align = fitz.TEXT_ALIGN_LEFT
        if paragraph.width > 350 and paragraph.font_size <= 11:
            align = fitz.TEXT_ALIGN_JUSTIFY
        elif paragraph.font_size > 14:
            align = fitz.TEXT_ALIGN_CENTER

        target_fontsize = paragraph.font_size * 0.95
        if target_fontsize < MIN_FONT_SIZE:
            target_fontsize = MIN_FONT_SIZE

        font = fitz.Font(fontfile=FONT_PATH)
        
        while target_fontsize >= MIN_FONT_SIZE:
            text_length = font.text_length(text, fontsize=target_fontsize)
            estimated_lines = (text_length / paragraph.width) * 1.15 
            estimated_height = estimated_lines * (target_fontsize * LINE_HEIGHT_RATIO)
            
            if estimated_height <= expanded_height:
                break
            
            target_fontsize -= 0.5 

        if target_fontsize < MIN_FONT_SIZE:
            target_fontsize = MIN_FONT_SIZE

        # [MỚI] Chuyển đổi mã màu int của PyMuPDF sang tuple RGB (0 -> 1)
        r = ((paragraph.color >> 16) & 255) / 255.0
        g = ((paragraph.color >> 8) & 255) / 255.0
        b = (paragraph.color & 255) / 255.0

        self.page.insert_textbox(
            rect,
            text,
            fontname=FONT_NAME,
            fontfile=FONT_PATH,
            fontsize=target_fontsize,
            align=align,
            color=(r, g, b),  # [MỚI] In text với màu gốc (giúp watermark giữ nguyên độ mờ)
        )


# =========================
# SKIP REGIONS (tables / images / formulas)
# =========================

def _get_skip_rects(page) -> List[fitz.Rect]:
    skip: list[fitz.Rect] = []

    # [ĐÃ SỬA]: Loại bỏ "text" vì nó hiểu nhầm bố cục 2 cột là 1 bảng khổng lồ.
    # Chỉ giữ lại "lines" và "lines_strict" để tìm các bảng có đường kẻ.
    for strat in ["lines", "lines_strict"]:
        try:
            tables = page.find_tables(strategy=strat)
            for table in tables:
                r = fitz.Rect(table.bbox)
                skip.append(r + (-2, -2, 2, 2))
        except Exception:
            pass

    for img in page.get_images(full=True):
        try:
            for r in page.get_image_rects(img[0]):
                skip.append(fitz.Rect(r) + (-2, -2, 2, 2))
        except Exception:
            pass

    for d in page.get_drawings():
        r = fitz.Rect(d["rect"])
        if r.width > 10 or r.height > 10:
            skip.append(r)

    return skip

def _overlaps_any(rect: fitz.Rect, skip_rects: List[fitz.Rect], threshold: float = 0.3) -> bool:
    """True if *rect* overlaps significantly with any skip region."""
    for sr in skip_rects:
        inter = rect & sr
        if inter.is_empty:
            continue
        if inter.get_area() / max(rect.get_area(), 1) > threshold:
            return True
    return False

# =========================
# BLOCK GROUPING (BỘ LỌC THÔNG MINH HƠN)
# =========================
def group_paragraphs(page, skip_rects: List[fitz.Rect]) -> List[Paragraph]:
    blocks = page.get_text("dict")["blocks"]
    paragraphs: list[Paragraph] = []

    for b in blocks:
        if b["type"] != 0:
            continue

        x0, y0, x1, y1 = b["bbox"]
        block_rect = fitz.Rect(x0, y0, x1, y1)

        if _overlaps_any(block_rect, skip_rects):
            continue

        width = x1 - x0
        height = y1 - y0

        text = ""
        font_size = 11.0
        color = 0
        total_chars = 0
        math_chars_count = 0
        is_rotated = False

        for line in b["lines"]:
            if abs(line["dir"][0]) < 0.9: 
                is_rotated = True

            for span in line["spans"]:
                span_text = span["text"]
                text += span_text + " "
                
                if len(span_text) > 3 or font_size == 11.0:
                    font_size = span["size"]
                    color = span["color"]
                
                font_name = span["font"].lower()
                if any(kw in font_name for kw in ["math", "symbol", "cmsy", "cmmi", "cmex", "arialcm"]):
                    math_chars_count += len(span_text)
                total_chars += len(span_text)

        text = text.strip()
        if not text or is_rotated:
            continue

        # BẢO VỆ TÀI LIỆU THAM KHẢO
        is_reference = bool(re.match(r'^\[\d+\]', text))

        if not is_reference:
            # [MỚI] Chỉ lọc bỏ công thức nếu đoạn text NGẮN (< 150 ký tự) và TỶ LỆ TOÁN HỌC CAO (> 50%)
            # Nhờ đó các đoạn văn dài có chứa biến số ở giữa vẫn được dịch đầy đủ
            if total_chars > 0 and (math_chars_count / total_chars) > 0.5 and len(text) < 150:
                continue

            math_symbols = [c for c in text if c in "+=><≈∑∫×÷±∈∉√∞"]
            # [MỚI] Tăng số lượng ký tự toán học cần thiết lên 3 để tránh lọc nhầm câu bình thường
            if len(math_symbols) >= 3 and len(text) < 40:
                continue

            # [MỚI] Nới lỏng giới hạn màu sắc (> 0.95 thay vì 0.9). 
            # Chỉ chặn các màu GẦN NHƯ TRẮNG TUYỆT ĐỐI (tàng hình)
            r = ((color >> 16) & 255) / 255.0
            g = ((color >> 8) & 255) / 255.0
            b = (color & 255) / 255.0
            if r > 0.95 and g > 0.95 and b > 0.95:
                continue
                
            if "ARTICLE IN PRESS" in text.upper():
                continue

        paragraphs.append(
            Paragraph(x=x0, y=y0, width=width, height=height,
                      font_size=font_size, text=text, color=color)
        )

    return paragraphs
# =========================
# LINK HELPERS (ĐÃ NÂNG CẤP)
# =========================

def _save_links_with_text(page) -> list:
    """Lưu lại link VÀ nội dung text nằm bên dưới link đó ở bản gốc."""
    saved_links = []
    for link in page.get_links():
        rect = link.get("from")
        if not rect:
            continue
        # Trích xuất chữ nằm dưới vùng link (VD: "[15]", "Fig. 1")
        text_under_link = page.get_text("text", clip=rect).strip()
        
        saved_links.append({
            "link_dict": dict(link),
            "text": text_under_link
        })
    return saved_links

def _restore_links_with_text(page, saved_links: list):
    """Tìm lại vị trí mới của text và gắn lại link."""
    seen: set[tuple] = set()
    for item in saved_links:
        original_text = item["text"]
        link_dict = item["link_dict"]
        
        # Bỏ qua nếu text rỗng hoặc quá phổ biến (như khoảng trắng)
        if not original_text or len(original_text) < 2:
            continue
            
        key = (original_text, link_dict.get("uri", ""), link_dict.get("page", -1))
        if key in seen:
            continue
        seen.add(key)
        
        # Tìm tọa độ MỚI của text này trên trang SAU KHI DỊCH
        new_rects = page.search_for(original_text)
        
        # Gắn lại link cho tất cả các vị trí tìm được
        for r in new_rects:
            new_link = dict(link_dict)
            new_link["from"] = r
            try:
                page.insert_link(new_link)
            except Exception:
                pass


# =========================
# CLEAN ORIGINAL TEXT
# =========================

# [MỚI] Đổi tham số: Chỉ nhận list Paragraph thay vì dùng page.get_text("blocks")
def redact_original(page, paragraphs: List[Paragraph]):
    """Chỉ tô trắng (redact) chính xác những cụm text mà chúng ta đã lấy ra để dịch."""
    for p in paragraphs:
        safe_rect = fitz.Rect(p.x + 1, p.y + 1, p.x + p.width - 1, p.y + p.original_height - 1)
        if safe_rect.is_valid:
            page.add_redact_annot(safe_rect, fill=(1, 1, 1))

    page.apply_redactions(
        images=fitz.PDF_REDACT_IMAGE_NONE,
        graphics=fitz.PDF_REDACT_LINE_ART_NONE,
    )


# =========================
# SERVICE CLASS
# =========================

class PdfSemanticTranslatorService:
    def __init__(self):
        self.provider = TranslationProvider()

    def translate_pdf(
        self, pdf_bytes: bytes, source_lang: str, target_lang: str,
    ) -> bytes:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")

        for page_num in range(len(doc)):
            page = doc[page_num]
            logger.info("Page %d/%d", page_num + 1, len(doc))

            skip_rects = _get_skip_rects(page)
            paragraphs = group_paragraphs(page, skip_rects)

            # Translate all paragraphs
            texts = [p.original_text for p in paragraphs]
            translated = self._batch_translate(texts, source_lang, target_lang)
            for p, t in zip(paragraphs, translated):
                p.translated = t

            # Save links → redact → restore links
            saved_links = _save_links_with_text(page)
            
            # [MỚI] Truyền thẳng danh sách paragraphs vào hàm xóa. 
            # Đảm bảo các công thức, watermark không nằm trong danh sách này sẽ KHÔNG BỊ XÓA.
            redact_original(page, paragraphs)
            
            _restore_links_with_text(page, saved_links)

            # Render translated text
            engine = LayoutEngine(page)
            for p in paragraphs:
                engine.render_paragraph(p)

        result = doc.tobytes(deflate=True)
        doc.close()
        return result

    def _batch_translate(
        self, texts: List[str], source_lang: str, target_lang: str,
    ) -> List[str]:
        results: list[str] = []
        for i in range(0, len(texts), BATCH_SIZE):
            batch = texts[i : i + BATCH_SIZE]
            for text in batch:
                try:
                    r = self.provider.translate(
                        text=text,
                        source_language=source_lang,
                        target_language=target_lang,
                    )
                    results.append(r)
                except Exception as exc:
                    logger.warning("Translation failed: %s", exc)
                    results.append(text) 
        return results


# =========================
# CLI
# =========================

if __name__ == "__main__":
    import sys

    inp = sys.argv[1] if len(sys.argv) > 1 else "input.pdf"
    out = sys.argv[2] if len(sys.argv) > 2 else "output_translated.pdf"

    with open(inp, "rb") as f:
        pdf_bytes = f.read()

    svc = PdfSemanticTranslatorService()
    result = svc.translate_pdf(pdf_bytes, "en", "vi")

    with open(out, "wb") as f:
        f.write(result)

    print(f"Done: {out}")