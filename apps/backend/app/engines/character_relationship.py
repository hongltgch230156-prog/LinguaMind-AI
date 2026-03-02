from __future__ import annotations

from app.schemas.translation import CharacterRelation


class CharacterRelationshipEngine:
    _pronoun_map = {
        "mother-child": ("mẹ", "con"),
        "older-younger": ("anh", "em"),
        "teacher-student": ("thầy", "em"),
        "grandparent-grandchild": ("ông", "cháu"),
    }

    def apply(self, text: str, relations: list[CharacterRelation]) -> str:
        adjusted = text
        for relation in relations:
            relation_key = relation.relationship.strip().lower()
            if relation_key in self._pronoun_map:
                a_pronoun, b_pronoun = self._pronoun_map[relation_key]
                adjusted = adjusted.replace(relation.character_a, f"{relation.character_a} ({a_pronoun})")
                adjusted = adjusted.replace(relation.character_b, f"{relation.character_b} ({b_pronoun})")
        return adjusted
