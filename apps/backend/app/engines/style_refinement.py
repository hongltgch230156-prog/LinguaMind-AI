from __future__ import annotations

import re


class StyleRefinementEngine:
    """Post-processing layer that polishes translated text based on the
    detected or selected domain.  Operates on Vietnamese output."""

    def refine(self, text: str, domain: str) -> str:
        if domain == "academic":
            return self._academic_style(text)
        if domain == "fiction":
            return self._fiction_style(text)
        if domain == "technical":
            return self._technical_style(text)
        return text

    # ------------------------------------------------------------------
    # Academic: tighten language, prefer formal phrasing
    # ------------------------------------------------------------------
    def _academic_style(self, text: str) -> str:
        replacements = {
            "rất nhiều": "đáng kể",
            "rất lớn": "đáng kể",
            "nói chung": "nhìn chung",
            "bài báo này": "nghiên cứu này",
            "chúng tôi thấy": "kết quả cho thấy",
        }
        result = text
        for old, new in replacements.items():
            result = result.replace(old, new)
        return result

    # ------------------------------------------------------------------
    # Fiction: soften sentence endings, keep narrative flow
    # ------------------------------------------------------------------
    def _fiction_style(self, text: str) -> str:
        result = text
        result = re.sub(r"(?<=\w)\.$", "…", result, flags=re.MULTILINE)
        return result

    # ------------------------------------------------------------------
    # Technical: normalise technical terms, keep precision
    # ------------------------------------------------------------------
    def _technical_style(self, text: str) -> str:
        # Preserve common English tech terms that should stay untranslated
        keep_english = ["API", "HTTP", "JSON", "REST", "SQL", "SDK"]
        result = text
        for term in keep_english:
            result = re.sub(
                rf"\b{re.escape(term.lower())}\b",
                term,
                result,
                flags=re.IGNORECASE,
            )
        return result
