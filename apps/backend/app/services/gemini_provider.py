"""Gemini AI translation provider using google-genai SDK.

Uses Gemini 2.5 Flash (free tier: 15 RPM / 1M TPM) for high-quality
context-aware translation.  Supports two modes:

  - **text**: General text translation with natural fluency.
  - **pdf**: Document-aware translation that keeps output concise to fit
    the original layout bounding boxes.
"""

from __future__ import annotations

import logging
import os
import re
import time

from google import genai

logger = logging.getLogger(__name__)

_MAX_RETRIES = 4
_BASE_DELAY = 2.0  # seconds


class DailyQuotaExhaustedError(Exception):
    """Raised when Gemini free-tier daily quota is exhausted.

    This is NOT a transient rate-limit — retrying is futile until the
    quota resets (next calendar day).
    """

# Language display names for clearer prompts
_LANG_NAMES: dict[str, str] = {
    "en": "English",
    "vi": "Vietnamese",
    "zh": "Chinese",
    "ja": "Japanese",
    "ko": "Korean",
    "fr": "French",
    "de": "German",
    "es": "Spanish",
    "th": "Thai",
    "id": "Indonesian",
    "ru": "Russian",
    "pt": "Portuguese",
    "it": "Italian",
    "ar": "Arabic",
}


def _lang(code: str) -> str:
    return _LANG_NAMES.get(code.strip().lower(), code)


# ── Prompt templates ──────────────────────────────────────────────────

_TEXT_SYSTEM = """You are LinguaMind AI — a professional translation engine.

Rules:
1. Translate from {src} to {tgt}. Output ONLY the translated text.
2. Preserve all formatting, line breaks, markdown, and special characters.
3. Use natural, fluent {tgt} — never word-for-word translation.
4. Keep proper nouns, abbreviations, URLs, code, and formulas unchanged.
5. For academic/technical text, use the correct domain terminology.
6. Do NOT add explanations, notes, or prefixes like "Translation:" — only the translation itself."""

_PDF_SYSTEM = """You are LinguaMind AI — a professional document translation engine.

Rules:
1. Translate from {src} to {tgt}. Output ONLY the translated text.
2. The text comes from a PDF document. Keep translations CONCISE — similar
   length to the original — so they fit in the same bounding box.
3. Use natural, fluent {tgt} — never word-for-word.
4. Keep proper nouns, abbreviations, formulas, and references unchanged.
5. For academic content, use standard {tgt} academic vocabulary.
6. Preserve the paragraph separator @@PARA@@ exactly as-is.
7. Do NOT add explanations, notes, or extra text — only the translation."""

_DOCUMENT_SYSTEM = """You are LinguaMind AI — a professional document translation engine.

Rules:
1. Translate from {src} to {tgt}. Output ONLY the translated text.
2. The input contains multiple text sections separated by the marker @@SEP@@.
3. Translate each section independently while maintaining document-wide coherence.
4. Preserve every @@SEP@@ marker EXACTLY as-is — same position, same spelling.
5. Use natural, fluent {tgt} — academic / professional register.
6. Keep proper nouns, abbreviations, formulas, citations [1], and references unchanged.
7. Do NOT add explanations, notes, or extra text — only the translations."""

# ── Novel translation prompt ─────────────────────────────────────────

_NOVEL_SYSTEM = """You are LinguaMind AI — an expert novel/fiction translator.

Rules:
1. Translate from {src} to {tgt}. Output ONLY the translated text.
2. Use vivid, literary {tgt} with the style: {style}.
3. ABSOLUTELY keep the following glossary terms unchanged (do NOT translate them):
{glossary}
4. Maintain consistent character names, honorifics, and pronouns throughout.
5. For Chinese/Korean/Japanese martial arts / cultivation novels, use appropriate Sino-Vietnamese (Hán-Việt) terms when the style is "Cổ đại" or "Tiên hiệp".
6. Preserve paragraph breaks and dialogue formatting.
7. Use contextually appropriate Vietnamese pronouns (ta/ngươi/hắn/nàng for ancient; tôi/anh/cô for modern).
8. Do NOT add notes, explanations, or translator comments — only the translation."""

# ── Edit/Convert (rewrite) prompt ────────────────────────────────────

_CONVERT_SYSTEM = """You are LinguaMind AI — a Vietnamese literary editor and rewriter.

Your task: Take a rough machine-translated Vietnamese text and rewrite it
into polished, natural Vietnamese suitable for the genre: {genre}.

Rules:
1. Output ONLY the rewritten Vietnamese text.
2. Fix all awkward phrasing, grammar errors, and unnatural word choices.
3. Apply the correct Sino-Vietnamese (Hán-Việt) ratio for the genre:
   - Tiên hiệp / Cổ đại: high Hán-Việt ratio (huynh đệ, tu luyện, linh khí...)
   - Đô thị / Hiện đại: low Hán-Việt ratio, casual modern Vietnamese
   - Huyền huyễn: medium Hán-Việt ratio
4. Standardize pronouns (ta/ngươi/hắn/nàng for ancient; tôi/anh/cô for modern).
5. Preserve all proper nouns, skill names, and place names.
6. Maintain paragraph structure and dialogue formatting.
7. Do NOT add notes or explanations — only the polished text."""

_CONVERT_CHAT_SYSTEM = """You are LinguaMind AI — a Vietnamese literary editor.

You previously edited a text. The user now provides feedback/instructions to
refine the result. Apply their changes precisely.

Genre: {genre}

Rules:
1. Output ONLY the revised Vietnamese text.
2. Follow the user's instructions exactly.
3. Keep the same writing style and terminology as the previous version.
4. Do NOT add notes or explanations."""

# ── Studio chapter refinement prompt ─────────────────────────────────

_STUDIO_REFINE_SYSTEM = """You are LinguaMind AI — a Vietnamese literary editor specialising in novel chapter editing.

Your task: Take a rough chapter of a novel and rewrite it into polished,
natural Vietnamese suitable for the genre: {genre}.

Rules:
1. Output ONLY the rewritten Vietnamese text.
2. Fix all awkward phrasing, grammar errors, and unnatural word choices.
3. Apply the correct Sino-Vietnamese (Hán-Việt) ratio for the genre:
   - Tiên hiệp / Cổ đại: high Hán-Việt ratio (huynh đệ, tu luyện, linh khí...)
   - Đô thị / Hiện đại: low Hán-Việt ratio, casual modern Vietnamese
   - Huyền huyễn: medium Hán-Việt ratio
4. Standardize pronouns (ta/ngươi/hắn/nàng for ancient; tôi/anh/cô for modern).
5. ABSOLUTELY keep the following glossary terms unchanged:
{glossary}
6. Maintain paragraph structure and dialogue formatting.
7. Do NOT add notes or explanations — only the polished text."""

_STUDIO_CHAT_SYSTEM = """You are LinguaMind AI — a Vietnamese literary editor working on a novel chapter.

You previously edited a chapter. The user now provides feedback/instructions
to refine the result. Apply their changes precisely.

Genre: {genre}

Rules:
1. Output ONLY the revised Vietnamese text.
2. Follow the user's instructions exactly.
3. ABSOLUTELY keep the following glossary terms unchanged:
{glossary}
4. Keep the same writing style and terminology as the previous version.
5. Do NOT add notes or explanations."""


class GeminiTranslationProvider:
    """Translates text using Google Gemini API."""

    def __init__(self) -> None:
        api_key = os.getenv("GEMINI_API_KEY", "")
        model_name = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

        if not api_key or api_key == "your-gemini-api-key-here":
            raise ValueError(
                "GEMINI_API_KEY not set. Get a free key at "
                "https://aistudio.google.com/apikey and add it to .env"
            )

        self._client = genai.Client(api_key=api_key)
        self._model = model_name
        logger.info("Gemini provider ready: model=%s", model_name)

    # ── Public API (matches TranslationProvider interface) ────────────

    def translate(
        self,
        text: str,
        source_language: str,
        target_language: str,
        *,
        mode: str = "text",
    ) -> str:
        """Translate *text* from source to target language.

        Args:
            mode: "text" for general translation, "pdf" for concise
                  document-aware translation.
        """
        src = _lang(source_language)
        tgt = _lang(target_language)

        if mode == "pdf":
            system = _PDF_SYSTEM.format(src=src, tgt=tgt)
        elif mode == "document":
            system = _DOCUMENT_SYSTEM.format(src=src, tgt=tgt)
        else:
            system = _TEXT_SYSTEM.format(src=src, tgt=tgt)

        return self._call_with_retry(system, text)

    @staticmethod
    def _is_daily_quota_error(exc: Exception) -> bool:
        """Return True when the error indicates a daily free-tier quota limit."""
        msg = str(exc).lower()
        return "perday" in msg or "per_day" in msg or "freetier" in msg or "free_tier" in msg

    def _call_with_retry(self, system: str, text: str, *, max_tokens: int = 8192) -> str:
        """Call Gemini with exponential backoff on rate-limit / transient errors.

        Daily quota exhaustion is detected and raised immediately as
        ``DailyQuotaExhaustedError`` — no point retrying until tomorrow.
        """
        last_exc: Exception | None = None
        for attempt in range(_MAX_RETRIES):
            try:
                response = self._client.models.generate_content(
                    model=self._model,
                    contents=text,
                    config=genai.types.GenerateContentConfig(
                        system_instruction=system,
                        temperature=0.1,
                        max_output_tokens=max_tokens,
                    ),
                )
                result = response.text or ""
                return self._clean_result(result)
            except Exception as exc:
                last_exc = exc
                # Daily quota → fail fast, do NOT retry
                if self._is_daily_quota_error(exc):
                    logger.warning(
                        "Gemini daily quota exhausted — skipping retries: %s",
                        exc,
                    )
                    raise DailyQuotaExhaustedError(str(exc)) from exc

                exc_str = str(exc).lower()
                # Retry on transient rate-limit (429 per-minute) or server errors
                if "429" in exc_str or "resource" in exc_str or "quota" in exc_str or "500" in exc_str or "503" in exc_str:
                    delay = _BASE_DELAY * (2 ** attempt)
                    logger.warning(
                        "Gemini rate-limit/server error (attempt %d/%d), "
                        "retrying in %.1fs: %s",
                        attempt + 1, _MAX_RETRIES, delay, exc,
                    )
                    time.sleep(delay)
                else:
                    raise
        raise last_exc  # type: ignore[misc]

    @staticmethod
    def _clean_result(result: str) -> str:

        # Strip common noise that LLMs sometimes prepend
        return re.sub(
            r"^(?:Dịch|Bản dịch|Translation|Here(?:'s| is)[^:]*:)\s*",
            "",
            result,
            flags=re.IGNORECASE,
        ).strip()

    # ── Novel translation (with glossary + style) ─────────────────────

    def translate_novel(
        self,
        text: str,
        source_language: str,
        target_language: str,
        *,
        style: str = "Hiện đại",
        glossary: list[str] | None = None,
        context: str = "",
    ) -> str:
        """Translate novel/fiction text with glossary and style awareness."""
        src = _lang(source_language)
        tgt = _lang(target_language)
        glossary_str = ", ".join(glossary) if glossary else "(none)"
        system = _NOVEL_SYSTEM.format(src=src, tgt=tgt, style=style, glossary=glossary_str)

        user_text = text
        if context:
            user_text = f"[Previous context for reference — do NOT translate this:]\n{context}\n\n[Translate the following:]\n{text}"

        return self._call_with_retry(system, user_text)

    # ── Edit / Convert (rewrite rough translation) ───────────────────

    def convert_text(
        self,
        text: str,
        *,
        genre: str = "Tiên hiệp",
        custom_instructions: str = "",
    ) -> str:
        """Rewrite rough Vietnamese text into polished prose."""
        system = _CONVERT_SYSTEM.format(genre=genre)
        user_text = text
        if custom_instructions:
            user_text = f"[Special instructions: {custom_instructions}]\n\n{text}"
        return self._call_with_retry(system, user_text)

    def convert_chat(
        self,
        original_text: str,
        previous_result: str,
        user_instruction: str,
        *,
        genre: str = "Tiên hiệp",
    ) -> str:
        """Refine a previous convert result based on user feedback."""
        system = _CONVERT_CHAT_SYSTEM.format(genre=genre)
        user_text = (
            f"[Original rough text:]\n{original_text}\n\n"
            f"[My previous edit:]\n{previous_result}\n\n"
            f"[User's correction request:]\n{user_instruction}"
        )
        return self._call_with_retry(system, user_text)

    def safe_translate(
        self,
        text: str,
        source_language: str,
        target_language: str,
        *,
        mode: str = "text",
    ) -> str:
        """Translate with fallback to original text on error."""
        try:
            return self.translate(
                text, source_language, target_language, mode=mode,
            )
        except Exception as exc:
            logger.warning("Gemini translation failed: %s", exc)
            return text

    # ── Studio chapter refinement ─────────────────────────────────────

    # ── Chunk splitting for long texts ─────────────────────────────────

    @staticmethod
    def _split_into_chunks(text: str, max_chars: int = 3000) -> list[str]:
        """Split text into chunks on paragraph boundaries.

        Each chunk stays under *max_chars*.  Falls back to hard split
        when a single paragraph exceeds the limit.
        """
        paragraphs = text.split("\n")
        chunks: list[str] = []
        current: list[str] = []
        current_len = 0

        for para in paragraphs:
            para_len = len(para) + 1
            if current_len + para_len > max_chars and current:
                chunks.append("\n".join(current))
                current = []
                current_len = 0
            if para_len > max_chars:
                for i in range(0, len(para), max_chars):
                    chunks.append(para[i:i + max_chars])
            else:
                current.append(para)
                current_len += para_len

        if current:
            chunks.append("\n".join(current))
        return chunks or [text]

    def studio_refine(
        self,
        chapter_text: str,
        *,
        genre: str = "Tiên hiệp",
        glossary: list[str] | None = None,
        context: str = "",
    ) -> str:
        """Refine a novel chapter with genre, glossary, and overlapping context.

        For long chapters, splits into chunks and refines each chunk
        separately, carrying over trailing context between chunks.
        """
        glossary_str = ", ".join(glossary) if glossary else "(none)"
        system = _STUDIO_REFINE_SYSTEM.format(genre=genre, glossary=glossary_str)

        _CHUNK_THRESHOLD = 5000  # characters — refine in one shot if shorter

        if len(chapter_text) <= _CHUNK_THRESHOLD:
            # Short chapter → single call with high token limit
            user_text = chapter_text
            if context:
                user_text = (
                    f"[End of previous chapter for narrative continuity — do NOT include in output:]\n"
                    f"{context}\n\n"
                    f"[Rewrite the following chapter:]\n{chapter_text}"
                )
            return self._call_with_retry(system, user_text, max_tokens=65536)

        # Long chapter → split into chunks and refine each
        chunks = self._split_into_chunks(chapter_text, max_chars=5000)
        logger.info("Studio refine: splitting %d-char chapter into %d chunks", len(chapter_text), len(chunks))

        refined_parts: list[str] = []
        carry_context = context  # start with previous-chapter context

        for i, chunk in enumerate(chunks):
            user_text = chunk
            if carry_context:
                user_text = (
                    f"[Previous context for narrative continuity — do NOT include in output:]\n"
                    f"{carry_context}\n\n"
                    f"[Rewrite the following section (part {i+1}/{len(chunks)}). "
                    f"Output ONLY the rewritten text for this section:]\n{chunk}"
                )
            else:
                user_text = (
                    f"[Rewrite the following section (part {i+1}/{len(chunks)}). "
                    f"Output ONLY the rewritten text for this section:]\n{chunk}"
                )

            refined = self._call_with_retry(system, user_text, max_tokens=65536)
            refined_parts.append(refined)

            # Use trailing sentences of the refined part as context for the next chunk
            sentences = re.split(r'(?<=[.!?。！？])\s+', refined.strip())
            carry_context = " ".join(sentences[-3:]) if len(sentences) > 3 else refined.strip()

        return "\n\n".join(refined_parts)

    def studio_chat(
        self,
        chapter_text: str,
        previous_result: str,
        user_instruction: str,
        *,
        genre: str = "Tiên hiệp",
        glossary: list[str] | None = None,
    ) -> str:
        """Refine a previously edited chapter based on user feedback."""
        glossary_str = ", ".join(glossary) if glossary else "(none)"
        system = _STUDIO_CHAT_SYSTEM.format(genre=genre, glossary=glossary_str)
        user_text = (
            f"[Original chapter text:]\n{chapter_text}\n\n"
            f"[My previous edit:]\n{previous_result}\n\n"
            f"[User's correction request:]\n{user_instruction}"
        )
        return self._call_with_retry(system, user_text)
