from dotenv import load_dotenv
load_dotenv()                       # load .env before anything else

import logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
)

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.translation import router as translation_router
from app.services.translation_provider import TranslationProvider

app = FastAPI(title="LinguaMind AI Backend", version="0.2.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(translation_router, prefix="/api")

_provider = TranslationProvider()


@app.get("/health")
def health_check() -> dict:
    return {
        "status": "ok",
        "translation_provider": _provider.active_provider,
        "provider_configured": "gemini" if _provider.active_provider else "google",
    }
