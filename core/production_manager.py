"""
Tooniverse - Production Manager (core/production_manager.py).

First version: coordinates the story stage of the production pipeline.

    produce_story()
        1. Generates an original story with the Story Agent.
        2. Saves the validated story to SQLite.
        3. Returns the complete story with its story_id and status.

Rules followed:
    - A failed or invalid story is never saved.
    - Nothing is retried automatically (no repeated API calls or DB writes).
      The Story Agent's own built-in follow-up call is part of generating
      one story and is unchanged.

Quick test (from the project root, venv active):
    python -m core.production_manager
"""

import json
import logging
from typing import Optional

from core.story_agent import StoryAgentError, generate_story
from database import db

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------
class ProductionError(Exception):
    """Base class for all Production Manager errors."""


class StoryGenerationError(ProductionError):
    """Raised when the Story Agent could not produce a valid story."""


class StorySaveError(ProductionError):
    """Raised when a generated story could not be saved to the database."""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def produce_story(topic: Optional[str] = None) -> dict:
    """
    Generate an original story and save it to the database.

    Args:
        topic: Optional story topic. If omitted, the Story Agent picks one.

    Returns:
        The complete story dictionary (characters and all scenes) including
        its database 'story_id' and production 'status' (always 'draft'
        for a newly saved story).

    Raises:
        StoryGenerationError: generation failed; nothing was saved.
        StorySaveError: the story was generated but could not be saved.
    """
    # ---- Step 1: generate the story (nothing is saved if this fails) -------
    logger.info("Production started: generating story")
    try:
        story = generate_story(topic)
    except StoryAgentError as exc:
        logger.error("Story generation failed: %s", exc)
        raise StoryGenerationError(f"Story generation failed: {exc}") from exc
    except Exception as exc:
        logger.exception("Unexpected error during story generation")
        raise StoryGenerationError(
            f"Unexpected error during story generation: {exc}"
        ) from exc

    # ---- Step 2: save the validated story (single attempt, no retry) -------
    try:
        story_id = db.save_story(story)
    except (ValueError, db.DatabaseError) as exc:
        logger.error(
            "Could not save story '%s': %s", story.get("title", "(untitled)"), exc
        )
        raise StorySaveError(f"Could not save the story: {exc}") from exc
    except Exception as exc:
        logger.exception("Unexpected error while saving story")
        raise StorySaveError(f"Unexpected error while saving the story: {exc}") from exc

    # ---- Step 3: return the complete story with its ID and status ----------
    result = dict(story)
    result["story_id"] = story_id
    result["status"] = db.DEFAULT_STORY_STATUS

    logger.info("Story saved: '%s' (id=%s, status=%s)", result["title"], story_id, result["status"])
    return result


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        produced = produce_story()
    except ProductionError as error:
        print(f"Production failed: {error}")
    else:
        print(json.dumps(produced, indent=2, ensure_ascii=False))