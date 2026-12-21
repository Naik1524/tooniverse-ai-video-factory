"""
Tooniverse - Story Review (core/story_review.py).

Business logic for reviewing saved stories: edit, approve, reject and reopen.
There is no Streamlit code here, so everything can be tested on its own.

Rules enforced by this module:
  - Only 'draft' and 'rejected' stories can be edited.
  - Every save runs the complete Story Agent validation (9 scenes, characters,
    speakers, 500-700 spoken words, duration). An invalid edit is refused with
    a clear message and nothing is saved.
  - Locked and never editable: characters, topic, genre, scene count, order,
    numbers and locations, dialogue count and dialogue speaker names.
  - Approval validates the latest SAVED story and is refused while there are
    unsaved edits.
  - Status changes are atomic (db.transition_story_status), so a stale page
    cannot move a story that has already changed.

This module never calls Gemini.
"""

import logging
import sqlite3
from typing import Optional

from core import story_agent
from database import db

logger = logging.getLogger(__name__)

# Database failures. db._connect() can raise a raw sqlite3 error when the
# database file cannot be opened, so both kinds are handled here.
_DB_ERRORS = (db.DatabaseError, sqlite3.Error)

# Errors the Story Agent validator can raise when the data has a wrong shape.
_SHAPE_ERRORS = (TypeError, KeyError, AttributeError)


class StoryReviewError(Exception):
    """Raised when a review action cannot be completed. The message is safe to show."""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _norm(value) -> str:
    """Text with leading and trailing spaces removed ('' for None)."""
    return str(value).strip() if value is not None else ""


def _as_list(value) -> list:
    return value if isinstance(value, list) else []


def _editable_view(story: dict) -> dict:
    """Only the parts of a story the reviewer is allowed to change."""
    scenes = []
    for scene in _as_list(story.get("scenes")):
        scene = scene if isinstance(scene, dict) else {}
        scenes.append(
            {
                "description": _norm(scene.get("description")),
                "narration": _norm(scene.get("narration")),
                "lines": [
                    _norm(line.get("line")) if isinstance(line, dict) else ""
                    for line in _as_list(scene.get("dialogues"))
                ],
            }
        )
    return {
        "title": _norm(story.get("title")),
        "moral": _norm(story.get("moral")),
        "summary": _norm(story.get("summary")),
        "scenes": scenes,
    }


def _check_locked_parts(saved: dict, edited: dict) -> None:
    """
    Make sure nothing locked was changed.

    Raises:
        StoryReviewError: describing the first locked part that differs.
    """
    if not isinstance(edited, dict):
        raise StoryReviewError("The edited story has an invalid format.")

    if edited.get("characters") != saved.get("characters"):
        raise StoryReviewError("Characters and their definitions cannot be changed.")

    for field in ("topic", "genre"):
        if _norm(edited.get(field)) != _norm(saved.get(field)):
            raise StoryReviewError(f"The story {field} cannot be changed.")

    old_scenes = _as_list(saved.get("scenes"))
    new_scenes = edited.get("scenes")
    if not isinstance(new_scenes, list) or any(not isinstance(s, dict) for s in new_scenes):
        raise StoryReviewError("The edited scenes have an invalid format.")
    if len(new_scenes) != len(old_scenes):
        raise StoryReviewError(
            f"Scenes cannot be added or removed (the story has {len(old_scenes)} scenes)."
        )

    for index, (old, new) in enumerate(zip(old_scenes, new_scenes), start=1):
        if old.get("scene_number") != new.get("scene_number"):
            raise StoryReviewError(f"Scene {index}: the scene number and order cannot be changed.")
        if _norm(old.get("location")) != _norm(new.get("location")):
            raise StoryReviewError(f"Scene {index}: the location cannot be changed.")

        old_lines = _as_list(old.get("dialogues"))
        new_lines = new.get("dialogues") or []
        if not isinstance(new_lines, list) or any(not isinstance(d, dict) for d in new_lines):
            raise StoryReviewError(f"Scene {index}: the dialogues have an invalid format.")
        if len(new_lines) != len(old_lines):
            raise StoryReviewError(
                f"Scene {index}: dialogue lines cannot be added or removed."
            )
        for number, (old_line, new_line) in enumerate(zip(old_lines, new_lines), start=1):
            if old_line.get("character") != new_line.get("character"):
                raise StoryReviewError(
                    f"Scene {index}, dialogue {number}: the speaker cannot be changed."
                )
            # The Story Agent validator silently drops blank dialogue lines,
            # which would delete a dialogue entry. Refuse instead.
            if not _norm(new_line.get("line")):
                raise StoryReviewError(
                    f"Scene {index}, dialogue {number}: the dialogue text cannot be empty."
                )


def _change_status(story_id: int, expected: str, new: str) -> dict:
    """Atomically move a story from one status to another and return it."""
    try:
        changed = db.transition_story_status(story_id, expected, new)
    except ValueError as exc:
        raise StoryReviewError(str(exc)) from exc
    except _DB_ERRORS as exc:
        logger.error("Status change failed for story %s: %s", story_id, exc)
        raise StoryReviewError(f"Database error: {exc}") from exc

    if not changed:
        current = load_story(story_id)  # raises StoryReviewError if it is missing
        raise StoryReviewError(
            f"The story is '{current['status']}', not '{expected}'. Nothing was changed."
        )

    logger.info("Story %s: %s -> %s", story_id, expected, new)
    return load_story(story_id)


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------
def list_stories() -> list[dict]:
    """Return all saved stories (summary fields), newest first."""
    try:
        return db.get_all_stories()
    except _DB_ERRORS as exc:
        logger.error("Could not list stories: %s", exc)
        raise StoryReviewError(f"Could not load the stories: {exc}") from exc


def load_story(story_id: int) -> dict:
    """Return one complete story, or raise StoryReviewError if it cannot be loaded."""
    try:
        story = db.get_story_by_id(story_id)
    except _DB_ERRORS as exc:
        logger.error("Could not load story %s: %s", story_id, exc)
        raise StoryReviewError(f"Could not load the story: {exc}") from exc
    if story is None:
        raise StoryReviewError(f"Story {story_id} does not exist.")
    return story


def is_editable(story: dict) -> bool:
    """True if the story's status allows editing (draft or rejected)."""
    return story.get("status") in db.EDITABLE_STORY_STATUSES


# ---------------------------------------------------------------------------
# Validation helpers (all reuse the Story Agent validator)
# ---------------------------------------------------------------------------
def get_validation_problem(story: dict) -> Optional[str]:
    """
    Return None if the story passes the complete Story Agent validation,
    otherwise a readable description of the first problem.
    """
    try:
        story_agent._validate_and_clean(story)
    except ValueError as exc:  # includes StoryLengthError
        return str(exc)
    except _SHAPE_ERRORS:
        return "The story data is not in the expected format."
    return None


def preview_counts(story: dict) -> Optional[tuple[int, int]]:
    """
    Spoken word count and estimated duration (seconds) of the given story
    content, calculated by the Story Agent. Also works for stories that are
    too short or too long. Returns None if the structure is invalid.
    """
    try:
        cleaned = story_agent._validate_and_clean(story)
    except story_agent.StoryLengthError as exc:
        cleaned = exc.story
    except ValueError:
        return None
    except _SHAPE_ERRORS:
        return None
    return cleaned["spoken_word_count"], cleaned["estimated_duration_seconds"]


def has_unsaved_changes(saved: dict, edited: dict) -> bool:
    """
    True if the editable text in 'edited' differs from the saved story.
    Spaces at the start and end of a text are ignored, because saving trims them.
    """
    return _editable_view(saved) != _editable_view(edited)


def get_edit_problem(saved: dict, edited: dict) -> Optional[str]:
    """
    Return None if save_story_edits() would accept this edited content,
    otherwise the reason it would be refused. Nothing is saved.

    It runs the same checks as save_story_edits() on the content: locked
    parts, blank dialogue lines and the complete Story Agent validation.
    It does NOT check the story's status; use is_editable() for that.
    """
    try:
        _check_locked_parts(saved, edited)
        story_agent._validate_and_clean(edited)
    except StoryReviewError as exc:
        return str(exc)
    except ValueError as exc:  # includes StoryLengthError
        return str(exc)
    except _SHAPE_ERRORS:
        return "The story data is not in the expected format."
    return None


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------
def save_story_edits(story_id: int, edited: dict) -> dict:
    """
    Validate and save edits to a draft or rejected story.

    Editable: title, moral, summary, and each scene's visual description,
    narration and dialogue text. The status is never changed.

    Returns:
        The reloaded story, with recalculated word count and duration.

    Raises:
        StoryReviewError: the story is missing or not editable, a locked part
            was changed, the content fails validation, or the save failed.
            Nothing is saved in any of these cases.
    """
    saved = load_story(story_id)
    if not is_editable(saved):
        raise StoryReviewError(
            f"Only draft or rejected stories can be edited (this story is '{saved['status']}')."
        )

    try:
        _check_locked_parts(saved, edited)
        cleaned = story_agent._validate_and_clean(edited)
    except ValueError as exc:  # includes StoryLengthError
        raise StoryReviewError(f"The changes were not saved: {exc}") from exc
    except _SHAPE_ERRORS as exc:
        raise StoryReviewError(
            "The changes were not saved: the story data is not in the expected format."
        ) from exc

    try:
        found = db.update_story_content(story_id, cleaned)
    except ValueError as exc:  # e.g. the status changed since it was loaded
        raise StoryReviewError(str(exc)) from exc
    except _DB_ERRORS as exc:
        logger.error("Could not save story %s: %s", story_id, exc)
        raise StoryReviewError(f"Database error: {exc}") from exc
    if not found:
        raise StoryReviewError("This story no longer exists.")

    logger.info("Saved edits to story %s", story_id)
    return load_story(story_id)


def approve_story(story_id: int, edited: Optional[dict] = None) -> dict:
    """
    Approve a draft story.

    The latest SAVED version is validated with the complete Story Agent
    validation. If 'edited' (what is currently typed on screen) is given and
    differs from the saved story, approval is refused.

    Raises:
        StoryReviewError: not a draft, unsaved changes, validation failed,
            story missing or changed, or a database error.
    """
    saved = load_story(story_id)
    if saved["status"] != "draft":
        raise StoryReviewError(
            f"Only draft stories can be approved (this story is '{saved['status']}')."
        )
    if edited is not None and has_unsaved_changes(saved, edited):
        raise StoryReviewError(
            "You have unsaved changes. Save them before approving the story."
        )
    problem = get_validation_problem(saved)
    if problem:
        raise StoryReviewError(f"The story does not pass validation: {problem}")
    return _change_status(story_id, "draft", "approved")


def reject_story(story_id: int) -> dict:
    """Reject a draft story. No reason is required."""
    return _change_status(story_id, "draft", "rejected")


def reopen_story(story_id: int) -> dict:
    """Reopen a rejected story as a draft."""
    return _change_status(story_id, "rejected", "draft")