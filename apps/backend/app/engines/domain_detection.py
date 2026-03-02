from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class DomainDetectionResult:
    domain: str
    confidence: float


class DomainDetectionEngine:
    _patterns = {
        "academic": [r"\bmethodology\b", r"\bhypothesis\b", r"\bcitation\b", r"\bresearch\b"],
        "technical": [r"\bapi\b", r"\barchitecture\b", r"\bdeployment\b", r"\balgorithm\b"],
        "fiction": [r"\bsaid\b", r"\bchapter\b", r"\bwhispered\b", r"\bheart\b"],
        "journalism": [r"\breported\b", r"\bofficial\b", r"\baccording to\b", r"\bnews\b"],
    }

    def detect(self, text: str) -> DomainDetectionResult:
        normalized = text.lower()
        scores: dict[str, int] = {domain: 0 for domain in self._patterns}

        for domain, patterns in self._patterns.items():
            for pattern in patterns:
                scores[domain] += len(re.findall(pattern, normalized))

        top_domain = max(scores, key=scores.get)
        top_score = scores[top_domain]

        if top_score == 0:
            return DomainDetectionResult(domain="general", confidence=0.35)

        total = sum(scores.values()) or 1
        return DomainDetectionResult(domain=top_domain, confidence=top_score / total)
