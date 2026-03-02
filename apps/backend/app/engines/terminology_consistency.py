from __future__ import annotations

import re


class TerminologyConsistencyEngine:
    def apply(self, text: str, terminology_map: dict[str, str]) -> str:
        translated = text
        for source_term, target_term in terminology_map.items():
            translated = re.sub(
                rf"\b{re.escape(source_term)}\b",
                target_term,
                translated,
                flags=re.IGNORECASE,
            )
        return translated

    def merge_maps(self, persistent_map: dict[str, str], locked_map: dict[str, str]) -> dict[str, str]:
        merged = dict(persistent_map)
        merged.update(locked_map)
        return merged
