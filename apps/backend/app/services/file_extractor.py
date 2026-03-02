from __future__ import annotations

from io import BytesIO

from docx import Document
from pypdf import PdfReader


class FileExtractionError(Exception):
    pass


class FileExtractorService:
    def extract_text(self, filename: str, content: bytes) -> str:
        lower_name = filename.lower()

        if lower_name.endswith(".pdf"):
            return self._extract_pdf(content)
        if lower_name.endswith(".docx"):
            return self._extract_docx(content)

        raise FileExtractionError("Only PDF and DOCX files are supported.")

    def _extract_pdf(self, content: bytes) -> str:
        try:
            reader = PdfReader(BytesIO(content))
            text = "\n".join((page.extract_text() or "") for page in reader.pages).strip()
        except Exception as exc:
            raise FileExtractionError("Unable to extract text from PDF.") from exc

        if not text:
            raise FileExtractionError("No readable text found in PDF.")
        return text

    def _extract_docx(self, content: bytes) -> str:
        try:
            document = Document(BytesIO(content))
            text = "\n".join(paragraph.text for paragraph in document.paragraphs).strip()
        except Exception as exc:
            raise FileExtractionError("Unable to extract text from DOCX.") from exc

        if not text:
            raise FileExtractionError("No readable text found in DOCX.")
        return text
