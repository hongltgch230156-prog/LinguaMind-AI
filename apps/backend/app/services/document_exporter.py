from __future__ import annotations

from io import BytesIO
from pathlib import Path

from docx import Document
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from app.schemas.translation import ExportFormat


class DocumentExportService:
    def export(self, text: str, export_format: ExportFormat) -> tuple[bytes, str]:
        if export_format == "txt":
            return text.encode("utf-8"), "text/plain"
        if export_format == "docx":
            return self._export_docx(text), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        return self._export_pdf(text), "application/pdf"

    def _export_docx(self, text: str) -> bytes:
        document = Document()
        for block in text.split("\n"):
            document.add_paragraph(block)

        output = BytesIO()
        document.save(output)
        return output.getvalue()

    def _export_pdf(self, text: str) -> bytes:
        output = BytesIO()
        pdf = canvas.Canvas(output, pagesize=A4)

        font_name = self._register_unicode_font()
        pdf.setFont(font_name, 11)

        width, height = A4
        y = height - 50
        for paragraph in text.split("\n"):
            line = paragraph.strip() or " "
            for chunk in self._wrap_text(line, 95):
                pdf.drawString(50, y, chunk)
                y -= 16
                if y < 50:
                    pdf.showPage()
                    pdf.setFont(font_name, 11)
                    y = height - 50

        pdf.save()
        return output.getvalue()

    def _wrap_text(self, text: str, chunk_size: int) -> list[str]:
        return [text[i : i + chunk_size] for i in range(0, len(text), chunk_size)] or [""]

    def _register_unicode_font(self) -> str:
        if "DejaVu" in pdfmetrics.getRegisteredFontNames():
            return "DejaVu"

        candidates = [
            Path("C:/Windows/Fonts/arial.ttf"),
            Path("C:/Windows/Fonts/DejaVuSans.ttf"),
        ]

        for path in candidates:
            if path.exists():
                pdfmetrics.registerFont(TTFont("DejaVu", str(path)))
                return "DejaVu"

        return "Helvetica"
