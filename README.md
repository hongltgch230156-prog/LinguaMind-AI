# LinguaMind AI

Context-Aware AI Translation System for portfolio/CV.

## Monorepo Structure

- `apps/frontend`: Next.js UI workspace (two-column translation interface)
- `apps/backend`: FastAPI service with modular translation engines
- `docs`: architecture and API notes

## Quick Start

### 1) Backend

```bash
cd apps/backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### 2) Frontend

```bash
cd apps/frontend
npm install
npm run dev
```

Frontend runs at `http://localhost:3000`, backend at `http://localhost:8000`.

## Key System Layers

1. Core translation
2. Domain detection
3. Consistency engines (terminology + character relationship)
4. Style refinement

## Implemented Modules

- Smart Translation Core with two-column translation workspace
- Domain Detection Engine with auto mode + manual override
- Terminology Consistency Engine with term locks
- Character Relationship Engine for fiction-style pronoun consistency
- Style Refinement Layer for academic/fiction/technical post-processing
- Context Memory (in-memory, extensible to DB)
- Translation Comparison (baseline vs LinguaMind output)
- PDF/DOCX extraction endpoint for upload-based translation flow

## Notes

This repository is intentionally modular to demonstrate architecture thinking for hiring/portfolio review.
