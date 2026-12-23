"""
Extract plain text from an uploaded PDF or image, so every text tool
(paraphrase, plagiarism, AI detection, summarize, research gaps) can
accept files as well as pasted text.

- PDF: local text extraction (same parser as PDF chat), page markers
  stripped so tools see clean prose.
- Image: OCR via Gemini vision (the same Google AI Studio key used as
  the LLM fallback). Transcribes visible text only -- no commentary.
"""
import base64
import re

import httpx

from app.config import settings
from app.tools.pdf_parser import parse_pdf

IMAGE_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

_GEMINI_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)


def extract_pdf_text(contents: bytes, filename: str) -> str:
    text = parse_pdf(contents, filename)
    # Drop the "--- Page N ---" markers PDF chat relies on.
    text = re.sub(r"^--- Page \d+ ---\n", "", text, flags=re.MULTILINE)
    return text.strip()


def extract_image_text(contents: bytes, mime_type: str) -> str:
    if not settings.google_api_key:
        raise RuntimeError(
            "Image upload needs GOOGLE_API_KEY configured on the server "
            "(used for OCR). PDF upload works without it."
        )
    payload = {
        "contents": [{
            "parts": [
                {"text": (
                    "Transcribe ALL text visible in this image exactly as "
                    "written, preserving line breaks and paragraph order. "
                    "Output only the transcribed text -- no commentary, no "
                    "explanation. If there is no readable text, output "
                    "exactly: NO_TEXT_FOUND"
                )},
                {"inline_data": {
                    "mime_type": mime_type,
                    "data": base64.b64encode(contents).decode(),
                }},
            ],
        }],
        "generationConfig": {"temperature": 0},
    }
    resp = httpx.post(
        _GEMINI_URL.format(model=settings.gemini_model),
        headers={"x-goog-api-key": settings.google_api_key},
        json=payload,
        timeout=60.0,
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"Image OCR failed (HTTP {resp.status_code}). Try a clearer image."
        )
    data = resp.json()
    try:
        text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
    except (KeyError, IndexError, TypeError):
        raise RuntimeError("Image OCR returned no text. Try a clearer image.")
    if not text or text == "NO_TEXT_FOUND":
        raise ValueError("No readable text found in this image.")
    return text
