from __future__ import annotations

import asyncio
import logging
import mimetypes
import traceback

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response

from app.core.translation_pipeline import SmartTranslationPipeline
from app.schemas.translation import (
    DocumentTranslationResponse,
    ExportFormat,
    TranslationRequest,
    TranslationResponse,
)
from app.services.context_memory import ContextMemoryService
from app.services.document_exporter import DocumentExportService
from app.services.document_store import DocumentStoreService
from app.services.file_extractor import FileExtractionError, FileExtractorService
from app.services.pdf_semantic_translator import PdfSemanticTranslatorService
from app.services.translation_provider import TranslationProvider, GeminiQuotaExhaustedError

router = APIRouter(tags=["translation"])
memory_service = ContextMemoryService()
pipeline = SmartTranslationPipeline(memory_service=memory_service)
file_extractor = FileExtractorService()
document_store = DocumentStoreService()
document_exporter = DocumentExportService()
pdf_translator = PdfSemanticTranslatorService()
_provider = TranslationProvider()

MIME_MAP = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
}


def _guess_mime(filename: str) -> str:
    ext = ("." + filename.rsplit(".", 1)[-1]).lower() if "." in filename else ""
    return MIME_MAP.get(ext, mimetypes.guess_type(filename)[0] or "application/octet-stream")


@router.post("/translate", response_model=TranslationResponse)
def translate(payload: TranslationRequest) -> TranslationResponse:
    return pipeline.translate(payload)


@router.post("/extract")
async def extract_file_text(file: UploadFile = File(...)) -> dict[str, str]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing file name.")

    raw_content = await file.read()
    try:
        text = file_extractor.extract_text(file.filename, raw_content)
    except FileExtractionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {"filename": file.filename, "text": text}


@router.post("/document/translate", response_model=DocumentTranslationResponse)
async def translate_document(
    file: UploadFile = File(...),
    source_language: str = Form("en"),
    target_language: str = Form("vi"),
    mode: str = Form("auto"),
) -> DocumentTranslationResponse:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing file name.")

    raw_content = await file.read()
    original_mime = _guess_mime(file.filename)
    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else "txt"

    is_pdf = ext == "pdf"

    if is_pdf:
        # ── In-place PDF translation: preserve layout, images, charts ──
        # Run in thread pool to avoid blocking the async event loop
        try:
            translated_pdf_bytes = await asyncio.to_thread(
                pdf_translator.translate_pdf,
                raw_content, source_language, target_language,
            )
        except Exception as exc:
            logging.getLogger(__name__).error(
                "PDF translation failed:\n%s", traceback.format_exc(),
            )
            raise HTTPException(
                status_code=500, detail=f"PDF translation failed: {exc}"
            ) from exc

        # Also extract plain text for the pipeline metadata (domain detection etc.)
        try:
            extracted_text = file_extractor.extract_text(file.filename, raw_content)
        except FileExtractionError:
            extracted_text = ""

        # Run pipeline on extracted text just for metadata
        request = TranslationRequest(
            text=extracted_text[:2000] if extracted_text else "document",
            source_language=source_language,
            target_language=target_language,
            mode=mode,
        )
        try:
            meta = pipeline.translate(request)
            detected_domain = meta.detected_domain
            applied_mode = meta.applied_mode
            translated_text_snippet = meta.translation
        except Exception as exc:
            logging.getLogger(__name__).warning("Pipeline metadata failed: %s", exc)
            detected_domain = "general"
            applied_mode = mode
            translated_text_snippet = ""

        record = document_store.create(
            filename=file.filename,
            source_language=source_language,
            target_language=target_language,
            translated_text=translated_text_snippet,
            original_bytes=raw_content,
            original_content_type=original_mime,
            translated_file_bytes=translated_pdf_bytes,
            translated_content_type="application/pdf",
        )

        return DocumentTranslationResponse(
            document_id=record.document_id,
            filename=record.filename,
            detected_domain=detected_domain,
            applied_mode=applied_mode,
            translated_text="[PDF dịch tại chỗ — xem trực tiếp bản PDF đã dịch]",
            available_exports=["pdf", "txt", "docx"],
        )

    # ── Non-PDF: extract text → translate → export ──
    try:
        extracted_text = file_extractor.extract_text(file.filename, raw_content)
    except FileExtractionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    request = TranslationRequest(
        text=extracted_text,
        source_language=source_language,
        target_language=target_language,
        mode=mode,
    )
    translated = pipeline.translate(request)

    export_fmt: ExportFormat = ext if ext in ("pdf", "docx", "txt") else "pdf"  # type: ignore[assignment]
    translated_bytes, translated_mime = document_exporter.export(translated.translation, export_fmt)

    record = document_store.create(
        filename=file.filename,
        source_language=source_language,
        target_language=target_language,
        translated_text=translated.translation,
        original_bytes=raw_content,
        original_content_type=original_mime,
        translated_file_bytes=translated_bytes,
        translated_content_type=translated_mime,
    )

    return DocumentTranslationResponse(
        document_id=record.document_id,
        filename=record.filename,
        detected_domain=translated.detected_domain,
        applied_mode=translated.applied_mode,
        translated_text=translated.translation,
        available_exports=["txt", "docx", "pdf"],
    )


@router.get("/document/{document_id}/preview-original")
def preview_original(document_id: str) -> Response:
    """Serve the original uploaded file so the frontend can embed it in an iframe."""
    record = document_store.get(document_id)
    if not record or not record.original_bytes:
        raise HTTPException(status_code=404, detail="Original document not found.")

    return Response(
        content=record.original_bytes,
        media_type=record.original_content_type,
        headers={"Content-Disposition": f"inline; filename={record.filename}"},
    )


@router.get("/document/{document_id}/preview-translated")
def preview_translated(document_id: str) -> Response:
    """Serve the translated document for inline preview."""
    record = document_store.get(document_id)
    if not record or not record.translated_file_bytes:
        raise HTTPException(status_code=404, detail="Translated document not found.")

    ext = record.filename.rsplit(".", 1)[-1].lower() if "." in record.filename else "txt"
    out_name = f"{record.filename.rsplit('.', 1)[0]}-translated.{ext}"
    return Response(
        content=record.translated_file_bytes,
        media_type=record.translated_content_type,
        headers={"Content-Disposition": f"inline; filename={out_name}"},
    )


@router.get("/document/{document_id}/download")
def download_document(document_id: str, export_format: ExportFormat = Query("txt")) -> Response:
    record = document_store.get(document_id)
    if not record:
        raise HTTPException(status_code=404, detail="Document translation not found.")

    # For PDF export, if we already have the in-place translated PDF, serve it directly
    if export_format == "pdf" and record.translated_content_type == "application/pdf":
        filename = f"{record.filename.rsplit('.', 1)[0]}-translated.pdf"
        return Response(
            content=record.translated_file_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f"attachment; filename={filename}"},
        )

    content, mime_type = document_exporter.export(record.translated_text, export_format)
    filename = f"{record.filename.rsplit('.', 1)[0]}-translated.{export_format}"

    return Response(
        content=content,
        media_type=mime_type,
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


# ═══════════════════════════════════════════════════════════════════════
# Novel translation endpoint
# ═══════════════════════════════════════════════════════════════════════

from pydantic import BaseModel, Field


class NovelTranslateRequest(BaseModel):
    text: str = Field(min_length=1)
    source_language: str = "en"
    target_language: str = "vi"
    style: str = "Hiện đại"
    glossary: list[str] = Field(default_factory=list)
    context: str = ""


class NovelTranslateResponse(BaseModel):
    translation: str
    provider: str


@router.post("/novel/translate", response_model=NovelTranslateResponse)
async def translate_novel(payload: NovelTranslateRequest) -> NovelTranslateResponse:
    result = await asyncio.to_thread(
        _provider.translate_novel,
        payload.text,
        payload.source_language,
        payload.target_language,
        style=payload.style,
        glossary=payload.glossary if payload.glossary else None,
        context=payload.context,
    )
    return NovelTranslateResponse(
        translation=result,
        provider=_provider.active_provider,
    )


# ═══════════════════════════════════════════════════════════════════════
# Edit / Convert endpoint
# ═══════════════════════════════════════════════════════════════════════

class ConvertRequest(BaseModel):
    text: str = Field(min_length=1)
    genre: str = "Tiên hiệp"
    custom_instructions: str = ""


class ConvertResponse(BaseModel):
    result: str
    provider: str


@router.post("/convert", response_model=ConvertResponse)
async def convert_text(payload: ConvertRequest) -> ConvertResponse:
    result = await asyncio.to_thread(
        _provider.convert_text,
        payload.text,
        genre=payload.genre,
        custom_instructions=payload.custom_instructions,
    )
    return ConvertResponse(result=result, provider=_provider.active_provider)


class ConvertChatRequest(BaseModel):
    original_text: str = Field(min_length=1)
    previous_result: str = Field(min_length=1)
    user_instruction: str = Field(min_length=1)
    genre: str = "Tiên hiệp"


@router.post("/convert/chat", response_model=ConvertResponse)
async def convert_chat(payload: ConvertChatRequest) -> ConvertResponse:
    result = await asyncio.to_thread(
        _provider.convert_chat,
        payload.original_text,
        payload.previous_result,
        payload.user_instruction,
        genre=payload.genre,
    )
    return ConvertResponse(result=result, provider=_provider.active_provider)


# ═══════════════════════════════════════════════════════════════════════
# Studio Tài Liệu — chapter-based novel editing
# ═══════════════════════════════════════════════════════════════════════

from app.services import studio_service


class StudioChapterInfo(BaseModel):
    index: int
    title: str
    status: str  # "pending" | "processing" | "done"
    has_refined: bool


class StudioUploadResponse(BaseModel):
    session_id: str
    filename: str
    genre: str
    chapters: list[StudioChapterInfo]


class StudioChapterDetail(BaseModel):
    index: int
    title: str
    status: str
    content: str
    refined: str


class StudioRefineRequest(BaseModel):
    genre: str = "Tiên hiệp"
    glossary: list[str] = Field(default_factory=list)


class StudioChatRequest(BaseModel):
    user_instruction: str = Field(min_length=1)
    genre: str = "Tiên hiệp"
    glossary: list[str] = Field(default_factory=list)


class StudioRefineResponse(BaseModel):
    refined: str
    provider: str


class StudioSaveRequest(BaseModel):
    refined_text: str = Field(min_length=1)
    glossary_additions: list[str] = Field(default_factory=list)


class StudioSessionInfo(BaseModel):
    session_id: str
    filename: str
    genre: str
    glossary: list[str]
    chapters: list[StudioChapterInfo]


@router.post("/studio/upload", response_model=StudioUploadResponse)
async def studio_upload(
    file: UploadFile = File(...),
    genre: str = Form("Tiên hiệp"),
) -> StudioUploadResponse:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing file name.")

    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext not in ("txt", "docx"):
        raise HTTPException(status_code=400, detail="Only .txt and .docx files are supported.")

    raw_content = await file.read()
    try:
        session = studio_service.upload_and_parse(file.filename, raw_content, genre=genre)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    chapters_info = [
        StudioChapterInfo(
            index=ch.index, title=ch.title, status=ch.status,
            has_refined=bool(ch.refined),
        )
        for ch in session.chapters
    ]

    return StudioUploadResponse(
        session_id=session.session_id,
        filename=session.filename,
        genre=session.genre,
        chapters=chapters_info,
    )


@router.get("/studio/{session_id}", response_model=StudioSessionInfo)
def studio_get_session(session_id: str) -> StudioSessionInfo:
    session = studio_service.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found.")

    chapters_info = [
        StudioChapterInfo(
            index=ch.index, title=ch.title, status=ch.status,
            has_refined=bool(ch.refined),
        )
        for ch in session.chapters
    ]

    return StudioSessionInfo(
        session_id=session.session_id,
        filename=session.filename,
        genre=session.genre,
        glossary=session.glossary,
        chapters=chapters_info,
    )


@router.get("/studio/{session_id}/chapter/{chapter_index}", response_model=StudioChapterDetail)
def studio_get_chapter(session_id: str, chapter_index: int) -> StudioChapterDetail:
    chapter = studio_service.get_chapter(session_id, chapter_index)
    if chapter is None:
        raise HTTPException(status_code=404, detail="Chapter not found.")

    return StudioChapterDetail(
        index=chapter.index,
        title=chapter.title,
        status=chapter.status,
        content=chapter.content,
        refined=chapter.refined,
    )


@router.post(
    "/studio/{session_id}/chapter/{chapter_index}/refine",
    response_model=StudioRefineResponse,
)
async def studio_refine_chapter(
    session_id: str,
    chapter_index: int,
    payload: StudioRefineRequest,
) -> StudioRefineResponse:
    chapter = studio_service.get_chapter(session_id, chapter_index)
    if chapter is None:
        raise HTTPException(status_code=404, detail="Chapter not found.")

    # Mark as processing
    studio_service.update_chapter_status(session_id, chapter_index, "processing")

    # Get overlapping context from previous chapter
    context = studio_service.get_overlapping_context(session_id, chapter_index)

    # Get accumulated glossary from session + user-provided glossary
    session = studio_service.get_session(session_id)
    combined_glossary = list(set((session.glossary if session else []) + payload.glossary))

    try:
        result = await asyncio.to_thread(
            _provider.studio_refine,
            chapter.content,
            genre=payload.genre,
            glossary=combined_glossary if combined_glossary else None,
            context=context,
        )
    except GeminiQuotaExhaustedError as exc:
        studio_service.update_chapter_status(session_id, chapter_index, "pending")
        raise HTTPException(status_code=429, detail=str(exc))

    # Store the refined text in the chapter
    chapter.refined = result
    chapter.status = "processing"

    return StudioRefineResponse(refined=result, provider=_provider.active_provider)


@router.post(
    "/studio/{session_id}/chapter/{chapter_index}/chat",
    response_model=StudioRefineResponse,
)
async def studio_chat_chapter(
    session_id: str,
    chapter_index: int,
    payload: StudioChatRequest,
) -> StudioRefineResponse:
    chapter = studio_service.get_chapter(session_id, chapter_index)
    if chapter is None:
        raise HTTPException(status_code=404, detail="Chapter not found.")
    if not chapter.refined:
        raise HTTPException(status_code=400, detail="Chapter has not been refined yet. Refine first.")

    session = studio_service.get_session(session_id)
    combined_glossary = list(set((session.glossary if session else []) + payload.glossary))

    try:
        result = await asyncio.to_thread(
            _provider.studio_chat,
            chapter.content,
            chapter.refined,
            payload.user_instruction,
            genre=payload.genre,
            glossary=combined_glossary if combined_glossary else None,
        )
    except GeminiQuotaExhaustedError as exc:
        raise HTTPException(status_code=429, detail=str(exc))

    # Update refined text
    chapter.refined = result

    return StudioRefineResponse(refined=result, provider=_provider.active_provider)


@router.post("/studio/{session_id}/chapter/{chapter_index}/save")
async def studio_save_chapter(
    session_id: str,
    chapter_index: int,
    payload: StudioSaveRequest,
) -> dict:
    chapter = studio_service.save_chapter(
        session_id, chapter_index,
        payload.refined_text,
        glossary_additions=payload.glossary_additions if payload.glossary_additions else None,
    )
    if chapter is None:
        raise HTTPException(status_code=404, detail="Chapter not found.")

    return {"status": "saved", "chapter_index": chapter.index, "chapter_status": chapter.status}


@router.get("/studio/{session_id}/export")
def studio_export(session_id: str) -> Response:
    docx_bytes = studio_service.export_docx(session_id)
    if docx_bytes is None:
        raise HTTPException(status_code=404, detail="Session not found.")

    session = studio_service.get_session(session_id)
    filename = session.filename.rsplit(".", 1)[0] if session else "studio"

    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f"attachment; filename={filename}-edited.docx"},
    )
