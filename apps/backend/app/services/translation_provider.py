from __future__ import annotations

import logging
import os
import time

from deep_translator import GoogleTranslator
from dotenv import load_dotenv

load_dotenv()                        # reads apps/backend/.env

logger = logging.getLogger(__name__)


class GeminiQuotaExhaustedError(Exception):
    """Raised when Gemini daily quota is exhausted and no fallback is possible."""
    pass

MAX_CHUNK = 4500

# ---------------------------------------------------------------------------
# Lazy singleton for the Gemini provider (avoids import-time API call)
# ---------------------------------------------------------------------------

_gemini_instance = None
_gemini_init_attempted = False
_gemini_daily_quota_exhausted = False  # set True when daily quota hit
_gemini_quota_ts: float = 0.0         # time when detected (reset after 1 h)


def _get_gemini():
    global _gemini_instance, _gemini_init_attempted
    if _gemini_init_attempted:
        return _gemini_instance
    _gemini_init_attempted = True
    try:
        from app.services.gemini_provider import GeminiTranslationProvider
        _gemini_instance = GeminiTranslationProvider()
        logger.info("Gemini provider initialised successfully")
    except Exception as exc:
        logger.warning("Gemini provider unavailable: %s — falling back to Google Translate", exc)
        _gemini_instance = None
    return _gemini_instance


def _want_gemini() -> bool:
    return os.getenv("TRANSLATION_PROVIDER", "google").strip().lower() == "gemini"


class TranslationProvider:
    """Translates text via Gemini AI (preferred) or Google Translate (fallback).

    When ``TRANSLATION_PROVIDER=gemini`` and a valid ``GEMINI_API_KEY`` is
    configured in ``.env``, all calls are routed to Gemini 2.0 Flash.
    Otherwise falls back to Google Translate automatically.
    """

    def translate(
        self,
        text: str,
        source_language: str,
        target_language: str,
        *,
        mode: str = "text",
    ) -> str:
        global _gemini_daily_quota_exhausted, _gemini_quota_ts

        # Auto-reset the quota flag after 1 hour (in case a new day starts)
        if _gemini_daily_quota_exhausted and (time.time() - _gemini_quota_ts) > 3600:
            _gemini_daily_quota_exhausted = False
            logger.info("Gemini daily-quota cooldown expired, re-enabling Gemini")

        if _want_gemini() and not _gemini_daily_quota_exhausted:
            gemini = _get_gemini()
            if gemini is not None:
                try:
                    return gemini.translate(
                        text, source_language, target_language, mode=mode,
                    )
                except Exception as exc:
                    # Check for daily quota error (fast-path import)
                    from app.services.gemini_provider import DailyQuotaExhaustedError
                    if isinstance(exc, DailyQuotaExhaustedError):
                        _gemini_daily_quota_exhausted = True
                        _gemini_quota_ts = time.time()
                        logger.warning(
                            "Gemini daily quota exhausted — all calls will "
                            "use Google Translate until cooldown expires"
                        )
                    else:
                        logger.warning(
                            "Gemini call failed (%s), falling back to Google Translate",
                            exc,
                        )

        # Fallback: Google Translate (free, no key)
        return self._google_translate(text, source_language, target_language)

    def safe_translate(
        self,
        text: str,
        source_language: str,
        target_language: str,
        *,
        mode: str = "text",
    ) -> str:
        try:
            return self.translate(
                text, source_language, target_language, mode=mode,
            )
        except Exception:
            return text

    @property
    def active_provider(self) -> str:
        """Return name of the currently active translation backend."""
        if _want_gemini() and _get_gemini() is not None and not _gemini_daily_quota_exhausted:
            return "gemini"
        return "google"



    # ──────────────────────────────────────────────────────────────────
    # Novel translation (Gemini only — no Google Translate fallback)
    # ──────────────────────────────────────────────────────────────────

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
        global _gemini_daily_quota_exhausted, _gemini_quota_ts
        if _gemini_daily_quota_exhausted and (time.time() - _gemini_quota_ts) > 3600:
            _gemini_daily_quota_exhausted = False

        gemini = _get_gemini()
        if gemini is not None and not _gemini_daily_quota_exhausted:
            try:
                return gemini.translate_novel(
                    text, source_language, target_language,
                    style=style, glossary=glossary, context=context,
                )
            except Exception as exc:
                from app.services.gemini_provider import DailyQuotaExhaustedError
                if isinstance(exc, DailyQuotaExhaustedError):
                    _gemini_daily_quota_exhausted = True
                    _gemini_quota_ts = time.time()
                else:
                    logger.warning("Gemini novel translate failed: %s", exc)

        # Fallback: simple Google Translate (no style/glossary)
        return self._google_translate(text, source_language, target_language)

    # ──────────────────────────────────────────────────────────────────
    # Edit / Convert (Gemini only — rewrites Vietnamese text)
    # ──────────────────────────────────────────────────────────────────

    def convert_text(
        self,
        text: str,
        *,
        genre: str = "Tiên hiệp",
        custom_instructions: str = "",
    ) -> str:
        global _gemini_daily_quota_exhausted, _gemini_quota_ts
        if _gemini_daily_quota_exhausted and (time.time() - _gemini_quota_ts) > 3600:
            _gemini_daily_quota_exhausted = False

        gemini = _get_gemini()
        if gemini is not None and not _gemini_daily_quota_exhausted:
            try:
                return gemini.convert_text(
                    text, genre=genre, custom_instructions=custom_instructions,
                )
            except Exception as exc:
                from app.services.gemini_provider import DailyQuotaExhaustedError
                if isinstance(exc, DailyQuotaExhaustedError):
                    _gemini_daily_quota_exhausted = True
                    _gemini_quota_ts = time.time()
                else:
                    logger.warning("Gemini convert failed: %s", exc)

        return text  # cannot rewrite without LLM

    def convert_chat(
        self,
        original_text: str,
        previous_result: str,
        user_instruction: str,
        *,
        genre: str = "Tiên hiệp",
    ) -> str:
        global _gemini_daily_quota_exhausted, _gemini_quota_ts
        if _gemini_daily_quota_exhausted and (time.time() - _gemini_quota_ts) > 3600:
            _gemini_daily_quota_exhausted = False

        gemini = _get_gemini()
        if gemini is not None and not _gemini_daily_quota_exhausted:
            try:
                return gemini.convert_chat(
                    original_text, previous_result, user_instruction,
                    genre=genre,
                )
            except Exception as exc:
                from app.services.gemini_provider import DailyQuotaExhaustedError
                if isinstance(exc, DailyQuotaExhaustedError):
                    _gemini_daily_quota_exhausted = True
                    _gemini_quota_ts = time.time()
                else:
                    logger.warning("Gemini convert_chat failed: %s", exc)

        return previous_result  # cannot refine without LLM

    # ──────────────────────────────────────────────────────────────────
    # Studio chapter refinement (Gemini only)
    # ──────────────────────────────────────────────────────────────────

    def studio_refine(
        self,
        chapter_text: str,
        *,
        genre: str = "Tiên hiệp",
        glossary: list[str] | None = None,
        context: str = "",
    ) -> str:
        global _gemini_daily_quota_exhausted, _gemini_quota_ts
        if _gemini_daily_quota_exhausted and (time.time() - _gemini_quota_ts) > 3600:
            _gemini_daily_quota_exhausted = False

        gemini = _get_gemini()
        if gemini is not None and not _gemini_daily_quota_exhausted:
            try:
                return gemini.studio_refine(
                    chapter_text,
                    genre=genre, glossary=glossary, context=context,
                )
            except Exception as exc:
                from app.services.gemini_provider import DailyQuotaExhaustedError
                if isinstance(exc, DailyQuotaExhaustedError):
                    _gemini_daily_quota_exhausted = True
                    _gemini_quota_ts = time.time()
                    raise GeminiQuotaExhaustedError(
                        "Gemini đã hết quota hàng ngày. Vui lòng thử lại sau ~1 giờ "
                        "hoặc nâng cấp API key."
                    ) from exc
                else:
                    logger.warning("Gemini studio_refine failed: %s", exc)

        if _gemini_daily_quota_exhausted:
            raise GeminiQuotaExhaustedError(
                "Gemini đã hết quota hàng ngày. Vui lòng thử lại sau ~1 giờ "
                "hoặc nâng cấp API key."
            )
        raise GeminiQuotaExhaustedError(
            "Không có Gemini provider. Kiểm tra cấu hình GEMINI_API_KEY."
        )

    def studio_chat(
        self,
        chapter_text: str,
        previous_result: str,
        user_instruction: str,
        *,
        genre: str = "Tiên hiệp",
        glossary: list[str] | None = None,
    ) -> str:
        global _gemini_daily_quota_exhausted, _gemini_quota_ts
        if _gemini_daily_quota_exhausted and (time.time() - _gemini_quota_ts) > 3600:
            _gemini_daily_quota_exhausted = False

        gemini = _get_gemini()
        if gemini is not None and not _gemini_daily_quota_exhausted:
            try:
                return gemini.studio_chat(
                    chapter_text, previous_result, user_instruction,
                    genre=genre, glossary=glossary,
                )
            except Exception as exc:
                from app.services.gemini_provider import DailyQuotaExhaustedError
                if isinstance(exc, DailyQuotaExhaustedError):
                    _gemini_daily_quota_exhausted = True
                    _gemini_quota_ts = time.time()
                    raise GeminiQuotaExhaustedError(
                        "Gemini đã hết quota hàng ngày. Vui lòng thử lại sau ~1 giờ "
                        "hoặc nâng cấp API key."
                    ) from exc
                else:
                    logger.warning("Gemini studio_chat failed: %s", exc)

        if _gemini_daily_quota_exhausted:
            raise GeminiQuotaExhaustedError(
                "Gemini đã hết quota hàng ngày. Vui lòng thử lại sau ~1 giờ "
                "hoặc nâng cấp API key."
            )
        raise GeminiQuotaExhaustedError(
            "Không có Gemini provider. Kiểm tra cấu hình GEMINI_API_KEY."
        )

    # ──────────────────────────────────────────────────────────────────
    # Google Translate (free fallback)
    # ──────────────────────────────────────────────────────────────────

    def _google_translate(
        self, text: str, source_language: str, target_language: str,
    ) -> str:
        source = self._normalize_language(source_language)
        target = self._normalize_language(target_language)

        chunks = self._split_into_chunks(text, MAX_CHUNK)
        translated_parts: list[str] = []

        for chunk in chunks:
            translator = GoogleTranslator(source=source, target=target)
            result = translator.translate(chunk)
            translated_parts.append(result or chunk)

        return "\n".join(translated_parts)

    @staticmethod
    def _split_into_chunks(text: str, max_len: int) -> list[str]:
        """Split text on paragraph boundaries so each chunk stays under
        *max_len* characters.  Falls back to hard split when a single
        paragraph exceeds the limit."""
        paragraphs = text.split("\n")
        chunks: list[str] = []
        current: list[str] = []
        current_len = 0

        for para in paragraphs:
            para_len = len(para) + 1  # +1 for the newline

            if current_len + para_len > max_len and current:
                chunks.append("\n".join(current))
                current = []
                current_len = 0

            if para_len > max_len:
                # Hard-split a very long paragraph
                for i in range(0, len(para), max_len):
                    chunks.append(para[i : i + max_len])
            else:
                current.append(para)
                current_len += para_len

        if current:
            chunks.append("\n".join(current))

        return chunks or [text]

    @staticmethod
    def _normalize_language(code: str) -> str:
        normalized = code.strip().lower()
        if normalized in {"auto", ""}:
            return "auto"
        return normalized
