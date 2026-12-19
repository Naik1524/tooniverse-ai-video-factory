"""
Tooniverse - SQLite database module.

Uses only Python's built-in sqlite3 and json libraries.
The database file is created automatically at database/tooniverse.db
the first time any function in this module is used.

Tables:
    characters (Milestone 2)
    stories    (Story Storage milestone)
"""

import json
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
DB_PATH = Path(__file__).resolve().parent / "tooniverse.db"

CREATE_CHARACTERS_TABLE = """
CREATE TABLE IF NOT EXISTS characters (
    character_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name               TEXT NOT NULL,
    role               TEXT NOT NULL DEFAULT '',
    visual_description TEXT NOT NULL DEFAULT '',
    personality        TEXT NOT NULL DEFAULT '',
    created_at         TEXT NOT NULL,
    updated_at         TEXT NOT NULL
)
"""

CREATE_STORIES_TABLE = """
CREATE TABLE IF NOT EXISTS stories (
    story_id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    title                      TEXT NOT NULL,
    topic                      TEXT NOT NULL DEFAULT '',
    genre                      TEXT NOT NULL DEFAULT '',
    moral                      TEXT NOT NULL DEFAULT '',
    summary                    TEXT NOT NULL DEFAULT '',
    story_json                 TEXT NOT NULL,
    spoken_word_count          INTEGER NOT NULL DEFAULT 0,
    estimated_duration_seconds INTEGER NOT NULL DEFAULT 0,
    status                     TEXT NOT NULL DEFAULT 'draft',
    created_at                 TEXT NOT NULL,
    updated_at                 TEXT NOT NULL
)
"""

DEFAULT_STORY_STATUS = "draft"
VALID_STORY_STATUSES = (
    "draft",
    "in_production",
    "rendered",
    "approved",
    "published",
    "failed",
    "rejected",
)

# Statuses in which a story's content may still be edited.
EDITABLE_STORY_STATUSES = ("draft", "rejected")

# Statuses allowed to enter visual production (see get_approved_story).
PRODUCTION_READY_STATUSES = ("approved", "in_production", "rendered", "published")

# Added when a story is loaded; these must never be stored inside story_json.
_STORY_METADATA_KEYS = ("story_id", "status", "created_at", "updated_at")

# Columns returned by get_all_stories (everything except the large story_json).
_STORY_LIST_COLUMNS = (
    "story_id, title, topic, genre, moral, summary, spoken_word_count, "
    "estimated_duration_seconds, status, created_at, updated_at"
)

_initialized = False


class DatabaseError(Exception):
    """Raised when a database operation fails."""

class StoryNotApprovedError(ValueError):
    """Raised when a story that is not approved is requested for production."""

# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------
def _now() -> str:
    """Current UTC time as an ISO 8601 string."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def _connect() -> Iterator[sqlite3.Connection]:
    """
    Open a connection, commit on success, roll back on error,
    and always close the connection afterwards.
    """
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        yield conn
        conn.commit()
    except sqlite3.Error as exc:
        conn.rollback()
        logger.error("Database error: %s", exc)
        raise DatabaseError(str(exc)) from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _ensure_initialized() -> None:
    """Create the database and tables once per application run."""
    global _initialized
    if not _initialized:
        init_db()


def _clean(value: Optional[str]) -> str:
    return (value or "").strip()


def _require_name(name: str) -> str:
    cleaned = _clean(name)
    if not cleaned:
        raise ValueError("Character name cannot be empty.")
    return cleaned


def _require_status(status: str) -> str:
    cleaned = _clean(status).lower()
    if cleaned not in VALID_STORY_STATUSES:
        raise ValueError(
            f"Invalid story status '{status}'. "
            f"Allowed values: {', '.join(VALID_STORY_STATUSES)}."
        )
    return cleaned


def _to_non_negative_int(value, field_name: str) -> int:
    try:
        number = int(value or 0)
    except (TypeError, ValueError):
        raise ValueError(f"Story field '{field_name}' must be a number.") from None
    if number < 0:
        raise ValueError(f"Story field '{field_name}' cannot be negative.")
    return number


def _validate_story(story: dict) -> dict:
    """Check that a generated story has the minimum required structure."""
    if not isinstance(story, dict):
        raise ValueError("Story must be a dictionary.")

    title = _clean(story.get("title"))
    if not title:
        raise ValueError("Story title cannot be empty.")

    characters = story.get("characters")
    if not isinstance(characters, list) or not characters:
        raise ValueError("Story must contain a non-empty 'characters' list.")

    scenes = story.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        raise ValueError("Story must contain a non-empty 'scenes' list.")

    return {
        "title": title,
        "topic": _clean(story.get("topic")),
        "genre": _clean(story.get("genre")),
        "moral": _clean(story.get("moral")),
        "summary": _clean(story.get("summary")),
        "spoken_word_count": _to_non_negative_int(
            story.get("spoken_word_count"), "spoken_word_count"
        ),
        "estimated_duration_seconds": _to_non_negative_int(
            story.get("estimated_duration_seconds"), "estimated_duration_seconds"
        ),
    }


def _row_to_story(row: sqlite3.Row) -> dict:
    """Convert a full stories row into a complete story dictionary."""
    try:
        full_story = json.loads(row["story_json"])
    except json.JSONDecodeError as exc:
        logger.error("Stored story JSON is corrupt (story_id=%s)", row["story_id"])
        raise DatabaseError(
            f"Stored data for story {row['story_id']} is corrupt."
        ) from exc

    story = dict(full_story)
    story.update(
        {
            "story_id": row["story_id"],
            "title": row["title"],
            "topic": row["topic"],
            "genre": row["genre"],
            "moral": row["moral"],
            "summary": row["summary"],
            "spoken_word_count": row["spoken_word_count"],
            "estimated_duration_seconds": row["estimated_duration_seconds"],
            "status": row["status"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
    )
    return story


# ---------------------------------------------------------------------------
# Public API - database setup
# ---------------------------------------------------------------------------
def init_db() -> None:
    """Create the database file and all tables if missing."""
    global _initialized
    with _connect() as conn:
        conn.execute(CREATE_CHARACTERS_TABLE)
        conn.execute(CREATE_STORIES_TABLE)
    _initialized = True
    logger.info("Database ready at %s", DB_PATH)


# ---------------------------------------------------------------------------
# Public API - characters
# ---------------------------------------------------------------------------
def add_character(
    name: str,
    role: str = "",
    visual_description: str = "",
    personality: str = "",
) -> int:
    """Add a character and return its new character_id."""
    name = _require_name(name)
    _ensure_initialized()
    timestamp = _now()
    with _connect() as conn:
        cursor = conn.execute(
            """
            INSERT INTO characters
                (name, role, visual_description, personality, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                name,
                _clean(role),
                _clean(visual_description),
                _clean(personality),
                timestamp,
                timestamp,
            ),
        )
        character_id = cursor.lastrowid
    logger.info("Added character %s (id=%s)", name, character_id)
    return character_id


def get_all_characters() -> list[dict]:
    """Return all characters, oldest first."""
    _ensure_initialized()
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM characters ORDER BY character_id ASC"
        ).fetchall()
    return [dict(row) for row in rows]


def get_character_by_id(character_id: int) -> Optional[dict]:
    """Return one character as a dict, or None if it does not exist."""
    _ensure_initialized()
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM characters WHERE character_id = ?",
            (character_id,),
        ).fetchone()
    return dict(row) if row else None


def update_character(
    character_id: int,
    name: str,
    role: str = "",
    visual_description: str = "",
    personality: str = "",
) -> bool:
    """Update a character. Returns True if a row was updated, else False."""
    name = _require_name(name)
    _ensure_initialized()
    with _connect() as conn:
        cursor = conn.execute(
            """
            UPDATE characters
            SET name = ?,
                role = ?,
                visual_description = ?,
                personality = ?,
                updated_at = ?
            WHERE character_id = ?
            """,
            (
                name,
                _clean(role),
                _clean(visual_description),
                _clean(personality),
                _now(),
                character_id,
            ),
        )
        updated = cursor.rowcount > 0
    if updated:
        logger.info("Updated character id=%s", character_id)
    return updated


def delete_character(character_id: int) -> bool:
    """Delete a character. Returns True if a row was deleted, else False."""
    _ensure_initialized()
    with _connect() as conn:
        cursor = conn.execute(
            "DELETE FROM characters WHERE character_id = ?",
            (character_id,),
        )
        deleted = cursor.rowcount > 0
    if deleted:
        logger.info("Deleted character id=%s", character_id)
    return deleted


# ---------------------------------------------------------------------------
# Public API - stories
# ---------------------------------------------------------------------------
def save_story(story: dict) -> int:
    """
    Save a generated story (the dictionary returned by
    core.story_agent.generate_story) and return its new story_id.

    The new story always starts with the status 'draft'.

    Raises:
        ValueError: if the story is missing a title, characters or scenes.
        DatabaseError: if the story cannot be stored.
    """
    fields = _validate_story(story)

    try:
        story_json = json.dumps(story, ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Story contains data that cannot be saved: {exc}") from exc

    _ensure_initialized()
    timestamp = _now()
    with _connect() as conn:
        cursor = conn.execute(
            """
            INSERT INTO stories
                (title, topic, genre, moral, summary, story_json,
                 spoken_word_count, estimated_duration_seconds,
                 status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fields["title"],
                fields["topic"],
                fields["genre"],
                fields["moral"],
                fields["summary"],
                story_json,
                fields["spoken_word_count"],
                fields["estimated_duration_seconds"],
                DEFAULT_STORY_STATUS,
                timestamp,
                timestamp,
            ),
        )
        story_id = cursor.lastrowid
    logger.info("Saved story '%s' (id=%s)", fields["title"], story_id)
    return story_id


def get_story_by_id(story_id: int) -> Optional[dict]:
    """
    Return one complete story (including characters and all scenes) plus
    its story_id, status and timestamps, or None if it does not exist.
    """
    _ensure_initialized()
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM stories WHERE story_id = ?",
            (story_id,),
        ).fetchone()
    return _row_to_story(row) if row else None


def get_all_stories() -> list[dict]:
    """
    Return all stories, newest first.

    Each item holds the story details (story_id, title, topic, genre, moral,
    summary, spoken_word_count, estimated_duration_seconds, status and
    timestamps) but NOT the full characters and scenes, to keep list pages
    fast. Use get_story_by_id() to load a complete story.
    """
    _ensure_initialized()
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT {_STORY_LIST_COLUMNS} FROM stories "
            "ORDER BY created_at DESC, story_id DESC"
        ).fetchall()
    return [dict(row) for row in rows]


def update_story_status(story_id: int, status: str) -> bool:
    """
    Update a story's production status.

    Allowed values: draft, in_production, rendered, approved, published, failed.

    Returns True if a row was updated, else False (story not found).

    Raises:
        ValueError: if the status is not an allowed value.
    """
    status = _require_status(status)
    _ensure_initialized()
    with _connect() as conn:
        cursor = conn.execute(
            "UPDATE stories SET status = ?, updated_at = ? WHERE story_id = ?",
            (status, _now(), story_id),
        )
        updated = cursor.rowcount > 0
    if updated:
        logger.info("Story id=%s status set to '%s'", story_id, status)
    return updated


def update_story_content(story_id: int, story: dict) -> bool:
    """
    Save edited story content. Only 'draft' and 'rejected' stories can be edited.

    The story passed in should already be validated by the Story Agent
    (core.story_review does this). The word count and duration are taken
    from the story as given; nothing is recalculated here.

    The JSON and every copied column (title, topic, genre, moral, summary,
    spoken_word_count, estimated_duration_seconds) are written together in
    ONE UPDATE statement, so they cannot disagree. The status, story_id and
    created_at are never changed. updated_at is refreshed.

    Returns:
        True if the story was saved, False if the story does not exist.

    Raises:
        ValueError: invalid story data, or the story is not editable.
        DatabaseError: the database operation failed.
    """
    fields = _validate_story(story)

    # Store the story without load-time metadata, and make sure the JSON
    # uses the same cleaned values as the columns.
    stored = {k: v for k, v in story.items() if k not in _STORY_METADATA_KEYS}
    stored.update(fields)
    try:
        story_json = json.dumps(stored, ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Story contains data that cannot be saved: {exc}") from exc

    _ensure_initialized()
    placeholders = ", ".join("?" for _ in EDITABLE_STORY_STATUSES)
    with _connect() as conn:
        cursor = conn.execute(
            f"""
            UPDATE stories
            SET title = ?, topic = ?, genre = ?, moral = ?, summary = ?,
                story_json = ?, spoken_word_count = ?,
                estimated_duration_seconds = ?, updated_at = ?
            WHERE story_id = ? AND status IN ({placeholders})
            """,
            (
                fields["title"],
                fields["topic"],
                fields["genre"],
                fields["moral"],
                fields["summary"],
                story_json,
                fields["spoken_word_count"],
                fields["estimated_duration_seconds"],
                _now(),
                story_id,
                *EDITABLE_STORY_STATUSES,
            ),
        )
        if cursor.rowcount == 0:
            # Nothing was updated: either the story is missing or not editable.
            row = conn.execute(
                "SELECT status FROM stories WHERE story_id = ?",
                (story_id,),
            ).fetchone()
            if row is None:
                return False
            raise ValueError(
                "Only draft or rejected stories can be edited "
                f"(this story is '{row['status']}')."
            )
    logger.info("Updated content of story id=%s", story_id)
    return True


def transition_story_status(story_id: int, expected_status: str, new_status: str) -> bool:
    """
    Change a story's status only if it currently has the expected status.

    The check and the change happen in one UPDATE statement, so a stale
    page cannot move a story that has already changed.

    Note: update_story_status() has no such check. Review actions
    (approve, reject, reopen) should use this function instead.

    Returns:
        True if the status was changed. False if the story does not exist
        or is no longer in the expected status.

    Raises:
        ValueError: if either status is not an allowed value.
    """
    expected = _require_status(expected_status)
    new = _require_status(new_status)
    _ensure_initialized()
    with _connect() as conn:
        cursor = conn.execute(
            """
            UPDATE stories
            SET status = ?, updated_at = ?
            WHERE story_id = ? AND status = ?
            """,
            (new, _now(), story_id, expected),
        )
        changed = cursor.rowcount > 0
    if changed:
        logger.info("Story id=%s status changed from '%s' to '%s'", story_id, expected, new)
    return changed


def get_approved_story(story_id: int) -> Optional[dict]:
    """
    Gate for visual production. Return the complete story only if its status
    is approved, in_production, rendered or published.

    Returns:
        The complete story, or None if it does not exist.

    Raises:
        StoryNotApprovedError: if the story is a draft, rejected or failed.
    """
    story = get_story_by_id(story_id)
    if story is None:
        return None
    if story["status"] not in PRODUCTION_READY_STATUSES:
        raise StoryNotApprovedError(
            f"Story {story_id} is '{story['status']}' and cannot enter production. "
            "Only approved stories are allowed."
        )
    return story