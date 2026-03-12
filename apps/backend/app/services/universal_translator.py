"""
Universal Document Translator — Flow Layout Approach.

Quy trình: PDF (Bytes) -> Temp DOCX -> Parse & Dịch bằng python-docx -> Trả về file DOCX đã dịch.
Khắc phục triệt để lỗi: Vỡ cột, đè chữ, tràn bảng biểu, công thức lộn xộn.
"""

import os
import tempfile
import logging
from typing import List

from docx import Document

# Import class dịch thuật của bạn
from app.services.translation_provider import TranslationProvider

logger = logging.getLogger(__name__)

# ── Monkey-patch pdf2docx bug: image.colorspace is None on newer PyMuPDF ──
def _patch_pdf2docx():
    """Fix pdf2docx crash khi ảnh trong PDF không có colorspace."""
    try:
        # Patch 1: ImagesExtractor._to_raw_dict — skip ảnh lỗi
        from pdf2docx.image import ImagesExtractor as _img_mod
        _original_to_raw = _img_mod.ImagesExtractor._to_raw_dict

        def _patched_to_raw_dict(self, image, bbox):
            try:
                if image is None or getattr(image, 'colorspace', None) is None:
                    return None
                return _original_to_raw(self, image, bbox)
            except (AttributeError, Exception):
                return None

        _img_mod.ImagesExtractor._to_raw_dict = _patched_to_raw_dict

        # Patch 2: RawPageFitz._preprocess_images — trả list rỗng nếu crash
        from pdf2docx.page import RawPageFitz as _rpf_mod
        _original_preprocess = _rpf_mod.RawPageFitz._preprocess_images

        def _patched_preprocess_images(self, **settings):
            try:
                result = _original_preprocess(self, **settings)
                # Lọc bỏ None khỏi danh sách blocks
                if isinstance(result, list):
                    return [r for r in result if r is not None]
                return result
            except (AttributeError, TypeError, Exception) as exc:
                logger.warning("pdf2docx _preprocess_images failed: %s — skipping images", exc)
                return []

        _rpf_mod.RawPageFitz._preprocess_images = _patched_preprocess_images

        # Patch 3: Blocks.restore — lọc None khỏi raw_blocks
        from pdf2docx.layout.Blocks import Blocks as _BlocksClass
        _original_restore = _BlocksClass.restore

        def _patched_restore(self, raws):
            if isinstance(raws, list):
                raws = [r for r in raws if r is not None]
            return _original_restore(self, raws)

        _BlocksClass.restore = _patched_restore

        # Patch 4: RawPage.restore — đảm bảo raw_dict['blocks'] clean
        from pdf2docx.page.RawPage import RawPage as _RawPageClass
        _original_rp_restore = _RawPageClass.restore.__wrapped__ if hasattr(_RawPageClass.restore, '__wrapped__') else None

        if _original_rp_restore is None:
            # Nếu không có __wrapped__, patch trực tiếp extract_raw_dict
            from pdf2docx.page.RawPageFitz import RawPageFitz as _RawPageFitzClass
            _original_extract_raw = _RawPageFitzClass.extract_raw_dict

            def _patched_extract_raw(self, **settings):
                raw_dict = _original_extract_raw(self, **settings)
                if isinstance(raw_dict, dict) and 'blocks' in raw_dict:
                    raw_dict['blocks'] = [b for b in raw_dict['blocks'] if b is not None]
                return raw_dict

            _RawPageFitzClass.extract_raw_dict = _patched_extract_raw

        logger.info("pdf2docx monkey-patch applied successfully")
    except Exception as exc:
        logger.warning("Failed to patch pdf2docx: %s", exc)

_patch_pdf2docx()

from pdf2docx import Converter

# =========================
# CONFIG
# =========================
BATCH_SIZE = 40


class UniversalPdfTranslatorService:
    def __init__(self):
        self.provider = TranslationProvider()

    def translate_document(self, pdf_bytes: bytes, source_lang: str, target_lang: str) -> bytes:
        """
        Nhận vào file PDF (bytes), trả ra file DOCX đã dịch (bytes).
        """
        # Sử dụng thư mục tạm để xử lý file vì pdf2docx và python-docx cần làm việc với file vật lý
        temp_dir = tempfile.mkdtemp()
        try:
            temp_pdf_path = os.path.join(temp_dir, "input.pdf")
            temp_docx_path = os.path.join(temp_dir, "converted.docx")
            temp_translated_docx_path = os.path.join(temp_dir, "translated.docx")

            # 1. Lưu bytes thành file PDF tạm
            with open(temp_pdf_path, "wb") as f:
                f.write(pdf_bytes)

            # 2. Chuyển đổi PDF sang DOCX (Bóc tách cấu trúc 2 cột, bảng biểu, ảnh)
            logger.info("Đang chuyển đổi PDF sang DOCX để tái tạo cấu trúc layout...")
            cv = Converter(temp_pdf_path)
            try:
                cv.convert(temp_docx_path, start=0, end=None)
            except Exception as exc:
                logger.warning("pdf2docx convert failed: %s — retrying with clip_image_res_ratio=0...", exc)
                cv.close()
                # Retry: mở lại và tắt xử lý ảnh nâng cao để tránh crash
                cv = Converter(temp_pdf_path)
                cv.convert(temp_docx_path, start=0, end=None, clip_image_res_ratio=0)
            finally:
                cv.close()

            # 3. Dịch nội dung bên trong file DOCX
            logger.info("Bắt đầu dịch nội dung DOCX...")
            self._translate_docx_file(temp_docx_path, temp_translated_docx_path, source_lang, target_lang)

            # 4. Đọc file DOCX đã dịch ra thành bytes để trả về cho Frontend
            with open(temp_translated_docx_path, "rb") as f:
                translated_docx_bytes = f.read()

            return translated_docx_bytes
        finally:
            # Cleanup thủ công — tránh PermissionError trên Windows
            import shutil
            try:
                shutil.rmtree(temp_dir, ignore_errors=True)
            except Exception:
                pass

    def _translate_docx_file(self, input_docx_path: str, output_docx_path: str, source_lang: str, target_lang: str):
        """Xử lý dịch toàn bộ các Paragraphs và Tables bên trong file Word."""
        doc = Document(input_docx_path)
        
        # --- BƯỚC A: DỊCH CÁC ĐOẠN VĂN BẢN (PARAGRAPHS) BÊN NGOÀI BẢNG ---
        paragraphs_to_translate = [p for p in doc.paragraphs if p.text.strip()]
        
        # Gom text lại để dịch batch (Tối ưu tốc độ API)
        texts_p = [p.text for p in paragraphs_to_translate]
        translated_texts_p = self._batch_translate(texts_p, source_lang, target_lang)
        
        for p, translated_text in zip(paragraphs_to_translate, translated_texts_p):
            # Mẹo để giữ lại style (font, alignment) của đoạn văn:
            # Xóa các runs cũ đi, và chèn text mới vào run đầu tiên.
            self._replace_paragraph_text(p, translated_text)

        # --- BƯỚC B: DỊCH CÁC VĂN BẢN BÊN TRONG BẢNG (TABLES) ---
        # Bảng là nơi dễ vỡ layout nhất. Đổ text vào DOCX sẽ giúp ô bảng tự co giãn.
        cells_to_translate = []
        seen_cell_ids = set()  # Tránh dịch trùng merged cells
        for table in doc.tables:
            try:
                for row in table.rows:
                    try:
                        for cell in row.cells:
                            cell_id = id(cell._element)
                            if cell_id in seen_cell_ids:
                                continue
                            seen_cell_ids.add(cell_id)
                            if cell.text.strip():
                                cells_to_translate.append(cell)
                    except (RecursionError, AttributeError, Exception) as exc:
                        logger.warning("Skip row due to complex merged cells: %s", exc)
                        continue
            except (RecursionError, AttributeError, Exception) as exc:
                logger.warning("Skip table due to complex structure: %s", exc)
                continue

        texts_c = [c.text for c in cells_to_translate]
        translated_texts_c = self._batch_translate(texts_c, source_lang, target_lang)

        for cell, translated_text in zip(cells_to_translate, translated_texts_c):
            try:
                cell.text = translated_text
            except Exception:
                pass

        # Lưu lại file Word đã hoàn thiện
        doc.save(output_docx_path)

    def _replace_paragraph_text(self, paragraph, new_text):
        """Thay thế text của paragraph nhưng cố gắng giữ lại định dạng cơ bản."""
        if not paragraph.runs:
            paragraph.text = new_text
            return
            
        # Lấy định dạng của run đầu tiên làm định dạng chuẩn cho cả đoạn
        first_run = paragraph.runs[0]
        style = first_run.style
        font = first_run.font
        
        # Xóa nội dung toàn bộ runs cũ
        for run in paragraph.runs:
            run.text = ""
            
        # Đưa text đã dịch vào run đầu tiên
        paragraph.runs[0].text = new_text

    def _batch_translate(self, texts: List[str], source_lang: str, target_lang: str) -> List[str]:
        import time
        from app.services.translation_provider import _want_gemini
        # Only rate-limit if using Gemini (free tier: 5 req/min)
        use_gemini = _want_gemini()
        results: list[str] = []
        total = len(texts)
        for i, text in enumerate(texts):
            try:
                r = self.provider.translate(
                    text=text,
                    source_language=source_lang,
                    target_language=target_lang,
                )
                results.append(r)
            except Exception as exc:
                logger.warning("Translation failed for text #%d: %s", i, exc)
                results.append(text)
            if (i + 1) % 20 == 0:
                logger.info("Translated %d/%d segments", i + 1, total)
            # Rate limit only for Gemini
            if use_gemini and (i + 1) % 4 == 0:
                time.sleep(13)
        logger.info("Translated %d/%d segments (done)", total, total)
        return results


# =========================
# CLI TEST CÔNG CỤ MỚI
# =========================
if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding='utf-8')

    inp = sys.argv[1] if len(sys.argv) > 1 else "input.pdf"
    out = sys.argv[2] if len(sys.argv) > 2 else "output_translated.docx"

    with open(inp, "rb") as f:
        pdf_bytes = f.read()

    print(f"Starting advanced layout translation for: {inp}...")
    svc = UniversalPdfTranslatorService()
    
    result_docx_bytes = svc.translate_document(pdf_bytes, "en", "vi")

    with open(out, "wb") as f:
        f.write(result_docx_bytes)

    print(f"Done! Output saved to: {out}")