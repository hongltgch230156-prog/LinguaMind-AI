# LinguaMind AI Architecture

## Processing Layers

### Layer 1 — Core Translation
- Base translation flow from source to target language.

### Layer 2 — Domain Detection
- Detects document genre/domain (academic, fiction, technical, journalism, general).

### Layer 3 — Consistency Engines
- Terminology Consistency Engine
- Character Relationship Engine

### Layer 4 — Style Refinement
- Post-processing to optimize final text style based on detected/selected domain.

## Backend Modules

- `core/translation_pipeline.py`: orchestration across all engines
- `engines/domain_detection.py`
- `engines/terminology_consistency.py`
- `engines/character_relationship.py`
- `engines/style_refinement.py`
- `services/context_memory.py`
- `services/file_extractor.py`
- `api/routes/translation.py`

## Frontend Modules

- `app/page.tsx`: two-column translation workspace
- `components/translation-workspace.tsx`
- `components/domain-controls.tsx`
- `components/terminology-locks.tsx`
- `components/comparison-panel.tsx`
- `lib/api.ts`

## Extensibility

- Swap mock translators with LLM provider adapters.
- Add persistent DB (PostgreSQL/Redis) for long-term context memory.
- Add async workers for large PDF/DOCX processing.
