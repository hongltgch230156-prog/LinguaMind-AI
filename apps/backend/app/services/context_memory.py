from __future__ import annotations


class ContextMemoryService:
    def __init__(self) -> None:
        self._store: dict[str, dict[str, str]] = {}

    def get_terms(self, key: str) -> dict[str, str]:
        return self._store.get(key, {})

    def upsert_terms(self, key: str, terms: dict[str, str]) -> dict[str, str]:
        current = self._store.get(key, {})
        current.update(terms)
        self._store[key] = current
        return current
