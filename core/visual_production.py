"""
Tooniverse - Visual Production helpers (core/visual_production.py).

Small, read-only helpers for the Visual Production page. There is no
Streamlit code here, so everything can be tested on its own.

  - list_eligible_stories(): the stories allowed to enter visual production.
  - scene_status():          the production status of one scene.
  - scene_table_rows():      the rows of the scene table.

Nothing in this module writes to the database, calls an AI service or
generates images.
"""

import logging

from database import db

logger = logging.getLogger(__name__)

# Statuses that may enter visual production (the same list db.get_approved_story uses).
ELIGIBLE_STATUSES = db.PRODUCTION_READY_STATUSES

# Prompt status wording
PROMPTS_READY = "Ready"
PROMPTS_NO_CHARACTERS = "Ready (no character identified)"
PROMPTS_MISSING = "Missing"

# Image status wording. No images exist yet: there is no place to store them
# until a later milestone, so every scene is "Not generated".
IMAGE_NOT_GENERATED = "Not generated"

NO_CHARACTERS_TEXT = "-"


class VisualProductionError(Exception):
    """Raised when the eligible stories cannot be loaded. Safe to show."""


def list_eligible_stories() -> list[dict]:
    """
    Return the stories that may enter visual production, newest first.

    Only stories whose status is approved, in_production, rendered or
    published are returned. Drafts, rejected, failed and any other status are
    left out. Each item has the summary fields of db.get_all_stories().

    Raises:
        VisualProductionError: if the stories cannot be read.
    """
    try:
        stories = db.get_all_stories()
    except db.DatabaseError as exc:
        logger.error("Could not list stories for visual production: %s", exc)
        raise VisualProductionError(f"Could not load the stories: {exc}") from exc
    return [story for story in stories if story.get("status") in ELIGIBLE_STATUSES]


def scene_status(scene: dict) -> dict:
    """
    Return the production status of one scene record from
    core.scene_manager.build_scene_breakdown().

    The status is worked out from the record. Nothing is stored:
        {"prompts": text, "prompts_ok": bool, "image": text, "label": text}

    Only the prompt stage can be known today. The image stage is always
    "Not generated" because no image has been created or saved yet.
    """
    has_prompts = bool(
        str(scene.get("landscape_prompt") or "").strip()
        and str(scene.get("vertical_prompt") or "").strip()
    )
    if not has_prompts:
        prompts = PROMPTS_MISSING
    elif not scene.get("has_characters"):
        prompts = PROMPTS_NO_CHARACTERS
    else:
        prompts = PROMPTS_READY
    return {
        "prompts": prompts,
        "prompts_ok": has_prompts,
        "image": IMAGE_NOT_GENERATED,
        "label": f"Prompts: {prompts} | Image: {IMAGE_NOT_GENERATED}",
    }


def character_names(scene: dict) -> str:
    """The detected character names of a scene as text, or '-' if there are none."""
    names = [c["name"] for c in scene.get("characters_present") or []]
    return ", ".join(names) if names else NO_CHARACTERS_TEXT


def scene_table_rows(breakdown: dict) -> list[dict]:
    """One table row per scene, in scene order."""
    rows = []
    for scene in breakdown.get("scenes", []):
        status = scene_status(scene)
        rows.append(
            {
                "Scene": scene["scene_number"],
                "Location": scene["location"],
                "Duration": f"{scene['estimated_duration_seconds']}s",
                "Characters": character_names(scene),
                "Prompts": status["prompts"],
                "Image": status["image"],
            }
        )
    return rows
