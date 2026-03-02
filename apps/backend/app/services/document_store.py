from __future__ import annotations

from dataclasses import dataclass, field
from uuid import uuid4


@dataclass
class DocumentRecord:
    document_id: str
    filename: str
    source_language: str
    target_language: str
    translated_text: str
    original_bytes: bytes = field(default=b"", repr=False)
    original_content_type: str = "application/octet-stream"
    translated_file_bytes: bytes = field(default=b"", repr=False)
    translated_content_type: str = "application/octet-stream"


class DocumentStoreService:
    def __init__(self) -> None:
        self._store: dict[str, DocumentRecord] = {}

    def create(
        self,
        filename: str,
        source_language: str,
        target_language: str,
        translated_text: str,
        original_bytes: bytes = b"",
        original_content_type: str = "application/octet-stream",
        translated_file_bytes: bytes = b"",
        translated_content_type: str = "application/octet-stream",
    ) -> DocumentRecord:
        document_id = uuid4().hex
        record = DocumentRecord(
            document_id=document_id,
            filename=filename,
            source_language=source_language,
            target_language=target_language,
            translated_text=translated_text,
            original_bytes=original_bytes,
            original_content_type=original_content_type,
            translated_file_bytes=translated_file_bytes,
            translated_content_type=translated_content_type,
        )
        self._store[document_id] = record
        return record

    def get(self, document_id: str) -> DocumentRecord | None:
        return self._store.get(document_id)
