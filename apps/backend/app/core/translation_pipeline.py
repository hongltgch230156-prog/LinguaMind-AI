from __future__ import annotations

from app.engines.character_relationship import CharacterRelationshipEngine
from app.engines.domain_detection import DomainDetectionEngine
from app.engines.style_refinement import StyleRefinementEngine
from app.engines.terminology_consistency import TerminologyConsistencyEngine
from app.schemas.translation import TranslationComparison, TranslationRequest, TranslationResponse
from app.services.context_memory import ContextMemoryService
from app.services.translation_provider import TranslationProvider


class SmartTranslationPipeline:
    def __init__(self, memory_service: ContextMemoryService) -> None:
        self.domain_engine = DomainDetectionEngine()
        self.term_engine = TerminologyConsistencyEngine()
        self.character_engine = CharacterRelationshipEngine()
        self.style_engine = StyleRefinementEngine()
        self.memory = memory_service
        self.translation_provider = TranslationProvider()

    def translate(self, request: TranslationRequest) -> TranslationResponse:
        detection = self.domain_engine.detect(request.text)
        applied_mode = detection.domain if request.mode == "auto" else request.mode

        memory_key = f"{request.source_language}->{request.target_language}"
        memory_terms = self.memory.get_terms(memory_key) if request.use_context_memory else {}

        locked_terms = {item.term: item.translation for item in request.terminology_locks if item.locked}
        merged_terms = self.term_engine.merge_maps(memory_terms, locked_terms)

        baseline = self._baseline_translate(
            request.text,
            request.source_language,
            request.target_language,
        )

        translated = self._contextual_translate(
            request.text,
            request.source_language,
            request.target_language,
            applied_mode,
        )
        translated = self.term_engine.apply(translated, merged_terms)
        translated = self.character_engine.apply(translated, request.character_relations)
        translated = self.style_engine.refine(translated, applied_mode)

        if request.use_context_memory and merged_terms:
            self.memory.upsert_terms(memory_key, merged_terms)

        return TranslationResponse(
            detected_domain=detection.domain,
            applied_mode=applied_mode,
            translation=translated,
            terminology_map=merged_terms,
            character_context=request.character_relations,
            comparison=TranslationComparison(
                baseline_translation=baseline,
                linguamind_translation=translated,
            ),
        )

    def _baseline_translate(self, text: str, source_language: str, target_language: str) -> str:
        return self.translation_provider.safe_translate(text, source_language, target_language)

    def _contextual_translate(self, text: str, source_language: str, target_language: str, mode: str) -> str:
        return self.translation_provider.safe_translate(text, source_language, target_language)
