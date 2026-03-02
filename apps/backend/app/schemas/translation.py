from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

DomainMode = Literal["auto", "academic", "fiction", "technical", "journalism", "general"]
ExportFormat = Literal["txt", "docx", "pdf"]


class TerminologyLock(BaseModel):
    term: str = Field(min_length=1)
    translation: str = Field(min_length=1)
    locked: bool = True


class CharacterRelation(BaseModel):
    character_a: str = Field(min_length=1)
    character_b: str = Field(min_length=1)
    relationship: str = Field(min_length=1)


class TranslationRequest(BaseModel):
    text: str = Field(min_length=1)
    source_language: str = Field(default="en")
    target_language: str = Field(default="vi")
    mode: DomainMode = "auto"
    terminology_locks: list[TerminologyLock] = Field(default_factory=list)
    character_relations: list[CharacterRelation] = Field(default_factory=list)
    use_context_memory: bool = True


class TranslationComparison(BaseModel):
    baseline_translation: str
    linguamind_translation: str


class TranslationResponse(BaseModel):
    detected_domain: str
    applied_mode: str
    translation: str
    terminology_map: dict[str, str]
    character_context: list[CharacterRelation]
    comparison: TranslationComparison


class DocumentTranslationResponse(BaseModel):
    document_id: str
    filename: str
    detected_domain: str
    applied_mode: str
    translated_text: str
    available_exports: list[ExportFormat]
