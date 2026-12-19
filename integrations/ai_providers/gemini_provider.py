"""
Tooniverse - Google Gemini text provider.

Reads GEMINI_API_KEY from the .env file in the project root and exposes
a simple generate_text(prompt) function. The API key is never printed
or logged.
"""

import logging
import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
DEFAULT_MODEL = "gemini-3.1-flash-lite"
API_KEY_ENV_VAR = "GEMINI_API_KEY"

# integrations/ai_providers/gemini_provider.py -> project root is 3 levels up.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_PATH = PROJECT_ROOT / ".env"

_client: Optional[genai.Client] = None


class GeminiError(Exception):
    """Raised when the Gemini provider cannot complete a request."""


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------
def _get_client() -> genai.Client:
    """Create the Gemini client once and reuse it."""
    global _client
    if _client is not None:
        return _client

    load_dotenv(ENV_PATH)
    api_key = (os.getenv(API_KEY_ENV_VAR) or "").strip()
    if not api_key:
        raise GeminiError(
            f"{API_KEY_ENV_VAR} is missing. Add it to the .env file in the project root."
        )

    try:
        _client = genai.Client(api_key=api_key)
    except Exception as exc:
        # Do not include the original message; keep secrets out of errors.
        logger.error("Could not create Gemini client: %s", type(exc).__name__)
        raise GeminiError("Could not initialise the Gemini client.") from exc
    return _client


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def generate_text(prompt: str) -> str:
    """
    Send a prompt to Gemini and return the generated text.

    Raises:
        ValueError: if the prompt is empty.
        GeminiError: if the API key is missing, the API call fails,
                     or the response contains no text.
    """
    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("Prompt cannot be empty.")

    client = _get_client()

    try:
        response = client.models.generate_content(
            model=DEFAULT_MODEL,
            contents=prompt,
        )
    except genai_errors.APIError as exc:
        logger.error("Gemini API error (code=%s)", getattr(exc, "code", "unknown"))
        raise GeminiError(
            f"Gemini API error (code {getattr(exc, 'code', 'unknown')}). "
            "Check your API key, model name and usage limits."
        ) from exc
    except Exception as exc:
        logger.error("Unexpected Gemini failure: %s", type(exc).__name__)
        raise GeminiError(
            "Could not reach Gemini. Check your internet connection and try again."
        ) from exc

    text = (response.text or "").strip()
    if not text:
        raise GeminiError("Gemini returned an empty response. Try rewording the prompt.")
    return text