"""
Tests for core/story_review.py and the story safeguards in database/db.py.

Run from the project root (venv active):
    python -m unittest tests.test_story_review -v

Safety:
  - Every test uses its own temporary SQLite file. The real database
    (database/tooniverse.db) is never opened.
  - Gemini is patched to raise an error if anything tries to call it.
"""

import copy
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import story_agent, story_review
from database import db

# ---------------------------------------------------------------------------
# Test data: a valid 9-scene story with 630 spoken words (inside 500-700)
# ---------------------------------------------------------------------------
CHARACTERS = [
    {
        "name": "Chintu",
        "role": "Curious explorer",
        "visual_description": "Small boy with a red cap and a green scarf",
        "personality": "Brave and funny",
    },
    {
        "name": "Meetu",
        "role": "Clever friend",
        "visual_description": "Girl with two braids and a yellow raincoat",
        "personality": "Smart and kind",
    },
    {
        "name": "Bholu",
        "role": "Sleepy bear",
        "visual_description": "Round brown bear with a blue backpack",
        "personality": "Gentle and hungry",
    },
]

SCENE_COUNT = 9
NARRATION_WORDS = 40
LINE_WORDS = 10
LINES_PER_SCENE = 3
BASE_WORDS = SCENE_COUNT * (NARRATION_WORDS + LINES_PER_SCENE * LINE_WORDS)  # 630


def words(count: int, tag: str) -> str:
    return " ".join(f"{tag}{i}" for i in range(count))


def make_valid_story(title: str = "Chintu ka Safar") -> dict:
    """Build a story and run it through the real Story Agent validator."""
    scenes = []
    for n in range(1, SCENE_COUNT + 1):
        dialogues = [
            {
                "character": CHARACTERS[j % len(CHARACTERS)]["name"],
                "line": words(LINE_WORDS, f"s{n}d{j}w"),
            }
            for j in range(LINES_PER_SCENE)
        ]
        scenes.append(
            {
                "scene_number": n,
                "location": f"Location {n}",
                "description": f"Visual description for scene {n}",
                "narration": words(NARRATION_WORDS, f"s{n}nw"),
                "dialogues": dialogues,
            }
        )
    raw = {
        "title": title,
        "topic": "A test topic",
        "genre": "Adventure",
        "moral": "Always be kind",
        "summary": "A short test summary",
        "characters": copy.deepcopy(CHARACTERS),
        "scenes": scenes,
    }
    return story_agent._validate_and_clean(raw)


# ---------------------------------------------------------------------------
# Base class: temporary database, Gemini blocked
# ---------------------------------------------------------------------------
class ReviewTestCase(unittest.TestCase):
    def setUp(self):
        self.real_db_path = db.DB_PATH
        self.real_initialized = db._initialized

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self._restore_db)  # runs before tmp.cleanup (last in, first out)

        db.DB_PATH = Path(self.tmp.name) / "test_tooniverse.db"
        db._initialized = False
        self.assertNotEqual(db.DB_PATH, self.real_db_path)

        patcher = mock.patch.object(
            story_agent,
            "generate_text",
            side_effect=AssertionError("Gemini must never be called in tests."),
        )
        self.gemini = patcher.start()
        self.addCleanup(patcher.stop)

    def _restore_db(self):
        db.DB_PATH = self.real_db_path
        db._initialized = self.real_initialized

    def tearDown(self):
        self.assertFalse(self.gemini.called, "Gemini was called during a test.")

    # ---- helpers ----------------------------------------------------------
    def save_valid(self, title: str = "Chintu ka Safar") -> int:
        return db.save_story(make_valid_story(title))

    def save_legacy_invalid(self) -> int:
        """A tiny one-scene story, like the rows created by early manual tests."""
        return db.save_story(
            {
                "title": "Old test",
                "topic": "",
                "genre": "",
                "moral": "m",
                "summary": "s",
                "characters": [{"name": "A"}],
                "scenes": [{"scene_number": 1}],
                "spoken_word_count": 10,
                "estimated_duration_seconds": 4,
            }
        )

    def edited_copy(self, story_id: int) -> dict:
        return copy.deepcopy(story_review.load_story(story_id))

    def raw_row(self, story_id: int):
        db._ensure_initialized()
        with db._connect() as conn:
            row = conn.execute(
                "SELECT * FROM stories WHERE story_id = ?", (story_id,)
            ).fetchone()
        return dict(row) if row else None

    def assert_save_refused(self, story_id: int, edited: dict, expected_text: str = ""):
        """The save must raise StoryReviewError and leave the database untouched."""
        before = self.raw_row(story_id)
        snapshot = copy.deepcopy(edited)
        with self.assertRaises(story_review.StoryReviewError) as ctx:
            story_review.save_story_edits(story_id, edited)
        if expected_text:
            self.assertIn(expected_text, str(ctx.exception))
        self.assertEqual(self.raw_row(story_id), before, "Database row changed.")
        self.assertEqual(edited, snapshot, "The edited input was modified.")


# ---------------------------------------------------------------------------
# 1-2. Listing and loading
# ---------------------------------------------------------------------------
class TestListingAndLoading(ReviewTestCase):
    def test_fixture_is_valid(self):
        story = make_valid_story()
        self.assertEqual(story["spoken_word_count"], BASE_WORDS)
        self.assertTrue(500 <= BASE_WORDS <= 700)
        self.assertEqual(len(story["scenes"]), 9)

    def test_list_stories_newest_first_with_table_fields(self):
        first = self.save_valid("First")
        second = self.save_valid("Second")
        listed = story_review.list_stories()
        self.assertEqual([s["story_id"] for s in listed], [second, first])
        for field in (
            "story_id",
            "title",
            "spoken_word_count",
            "estimated_duration_seconds",
            "status",
            "created_at",
        ):
            self.assertIn(field, listed[0])

    def test_list_stories_when_empty(self):
        self.assertEqual(story_review.list_stories(), [])

    def test_load_complete_story(self):
        story_id = self.save_valid()
        story = story_review.load_story(story_id)
        self.assertEqual(story["story_id"], story_id)
        self.assertEqual(story["status"], "draft")
        self.assertEqual(len(story["scenes"]), 9)
        self.assertEqual(len(story["characters"]), 3)
        self.assertEqual(story["scenes"][0]["dialogues"][0]["character"], "Chintu")

    def test_load_missing_story(self):
        with self.assertRaises(story_review.StoryReviewError):
            story_review.load_story(9999)

    def test_corrupt_stored_json_gives_review_error(self):
        story_id = self.save_valid()
        with db._connect() as conn:
            conn.execute(
                "UPDATE stories SET story_json = ? WHERE story_id = ?",
                ("{not valid json", story_id),
            )
        with self.assertRaises(story_review.StoryReviewError):
            story_review.load_story(story_id)

    def test_database_failure_gives_review_error(self):
        db.DB_PATH = Path(self.tmp.name)  # a folder, so SQLite cannot open it
        db._initialized = False
        with self.assertRaises(story_review.StoryReviewError):
            story_review.list_stories()


# ---------------------------------------------------------------------------
# 3-5, 13. Editing and saving
# ---------------------------------------------------------------------------
class TestEditing(ReviewTestCase):
    def test_save_valid_edits(self):
        story_id = self.save_valid()
        edited = self.edited_copy(story_id)
        edited["title"] = "Naya Title"
        edited["moral"] = "Naya moral"
        edited["summary"] = "Naya summary"
        edited["scenes"][0]["description"] = "Naya visual"
        edited["scenes"][0]["narration"] = words(NARRATION_WORDS, "newnarr")
        edited["scenes"][0]["dialogues"][1]["line"] = words(LINE_WORDS, "newline")

        saved = story_review.save_story_edits(story_id, edited)

        self.assertEqual(saved["title"], "Naya Title")
        self.assertEqual(saved["moral"], "Naya moral")
        self.assertEqual(saved["summary"], "Naya summary")
        self.assertEqual(saved["scenes"][0]["description"], "Naya visual")
        self.assertTrue(saved["scenes"][0]["narration"].startswith("newnarr0"))
        self.assertTrue(saved["scenes"][0]["dialogues"][1]["line"].startswith("newline0"))
        # It was really written to SQLite.
        reloaded = story_review.load_story(story_id)
        self.assertEqual(reloaded["title"], "Naya Title")

    def test_json_and_columns_stay_in_sync(self):
        import json

        story_id = self.save_valid()
        edited = self.edited_copy(story_id)
        edited["title"] = "Synced Title"
        edited["scenes"][2]["narration"] += " extra1 extra2"
        story_review.save_story_edits(story_id, edited)

        row = self.raw_row(story_id)
        blob = json.loads(row["story_json"])
        self.assertEqual(row["title"], blob["title"])
        self.assertEqual(row["moral"], blob["moral"])
        self.assertEqual(row["spoken_word_count"], blob["spoken_word_count"])
        self.assertEqual(row["estimated_duration_seconds"], blob["estimated_duration_seconds"])
        for metadata in ("story_id", "status", "created_at", "updated_at"):
            self.assertNotIn(metadata, blob)

    def test_status_unchanged_when_saving_draft_or_rejected(self):
        story_id = self.save_valid()
        edited = self.edited_copy(story_id)
        edited["title"] = "Draft edit"
        self.assertEqual(story_review.save_story_edits(story_id, edited)["status"], "draft")

        story_review.reject_story(story_id)
        edited = self.edited_copy(story_id)
        edited["title"] = "Rejected edit"
        saved = story_review.save_story_edits(story_id, edited)
        self.assertEqual(saved["status"], "rejected")
        self.assertEqual(saved["title"], "Rejected edit")

    def test_word_count_and_duration_recalculated(self):
        story_id = self.save_valid()
        edited = self.edited_copy(story_id)
        edited["scenes"][3]["narration"] += " extra1 extra2 extra3 extra4 extra5"

        saved = story_review.save_story_edits(story_id, edited)

        expected_words = BASE_WORDS + 5
        self.assertEqual(saved["spoken_word_count"], expected_words)
        self.assertEqual(
            saved["estimated_duration_seconds"],
            round(expected_words / story_agent.WORDS_PER_SECOND),
        )
        # Same numbers from the validator and from the database column.
        validated = story_agent._validate_and_clean(saved)
        self.assertEqual(validated["spoken_word_count"], expected_words)
        listed = [s for s in db.get_all_stories() if s["story_id"] == story_id][0]
        self.assertEqual(listed["spoken_word_count"], expected_words)
        self.assertEqual(
            listed["estimated_duration_seconds"], saved["estimated_duration_seconds"]
        )

    def test_dialogue_edits_change_the_word_count(self):
        story_id = self.save_valid()
        edited = self.edited_copy(story_id)
        edited["scenes"][0]["dialogues"][0]["line"] += " more words here"
        saved = story_review.save_story_edits(story_id, edited)
        self.assertEqual(saved["spoken_word_count"], BASE_WORDS + 3)

    def test_visual_descriptions_are_not_counted(self):
        story_id = self.save_valid()
        edited = self.edited_copy(story_id)
        edited["scenes"][0]["description"] = words(300, "longvisual")
        saved = story_review.save_story_edits(story_id, edited)
        self.assertEqual(saved["spoken_word_count"], BASE_WORDS)

    def test_too_short_is_rejected(self):
        story_id = self.save_valid()
        edited = self.edited_copy(story_id)
        for scene in edited["scenes"]:
            scene["narration"] = "short"
        self.assert_save_refused(story_id, edited, "too short")

    def test_too_long_is_rejected(self):
        story_id = self.save_valid()
        edited = self.edited_copy(story_id)
        edited["scenes"][0]["narration"] += " " + words(100, "padding")
        self.assert_save_refused(story_id, edited, "too long")

    def test_blank_required_text_is_rejected(self):
        story_id = self.save_valid()
        for field_path in ("title", "moral"):
            edited = self.edited_copy(story_id)
            edited[field_path] = "   "
            self.assert_save_refused(story_id, edited, "cannot be empty")

        edited = self.edited_copy(story_id)
        edited["scenes"][4]["narration"] = ""
        self.assert_save_refused(story_id, edited, "Scene 5")

        edited = self.edited_copy(story_id)
        edited["scenes"][4]["description"] = " "
        self.assert_save_refused(story_id, edited, "Scene 5")

    def test_blank_dialogue_line_is_rejected_not_dropped(self):
        story_id = self.save_valid()
        edited = self.edited_copy(story_id)
        edited["scenes"][1]["dialogues"][2]["line"] = "   "
        self.assert_save_refused(story_id, edited, "dialogue text cannot be empty")

    # ---- 6. Invalid structure ---------------------------------------------
    def test_scene_count_cannot_change(self):
        story_id = self.save_valid()
        edited = self.edited_copy(story_id)
        edited["scenes"].pop()
        self.assert_save_refused(story_id, edited, "Scenes cannot be added or removed")

        edited = self.edited_copy(story_id)
        edited["scenes"].append(copy.deepcopy(edited["scenes"][0]))
        self.assert_save_refused(story_id, edited, "Scenes cannot be added or removed")

    def test_malformed_scenes_are_rejected(self):
        story_id = self.save_valid()
        edited = self.edited_copy(story_id)
        edited["scenes"] = "not a list"
        self.assert_save_refused(story_id, edited, "invalid format")

        edited = self.edited_copy(story_id)
        edited["scenes"][0] = "not a scene"
        self.assert_save_refused(story_id, edited, "invalid format")

        edited = self.edited_copy(story_id)
        edited["scenes"][0]["dialogues"] = "not a list"
        self.assert_save_refused(story_id, edited, "invalid format")

    # ---- 7-8. Locked parts ------------------------------------------------
    def test_characters_are_locked(self):
        story_id = self.save_valid()

        edited = self.edited_copy(story_id)
        edited["characters"][0]["visual_description"] = "Changed look"
        self.assert_save_refused(story_id, edited, "Characters")

        edited = self.edited_copy(story_id)
        edited["characters"][1]["name"] = "Renamed"
        self.assert_save_refused(story_id, edited, "Characters")

        edited = self.edited_copy(story_id)
        edited["characters"].pop()
        self.assert_save_refused(story_id, edited, "Characters")

        edited = self.edited_copy(story_id)
        edited["characters"].append(dict(CHARACTERS[0], name="Extra"))
        self.assert_save_refused(story_id, edited, "Characters")

    def test_topic_and_genre_are_locked(self):
        story_id = self.save_valid()
        edited = self.edited_copy(story_id)
        edited["topic"] = "Another topic"
        self.assert_save_refused(story_id, edited, "topic")

        edited = self.edited_copy(story_id)
        edited["genre"] = "Comedy"
        self.assert_save_refused(story_id, edited, "genre")

    def test_scene_order_number_and_location_are_locked(self):
        story_id = self.save_valid()

        edited = self.edited_copy(story_id)
        edited["scenes"][0], edited["scenes"][1] = edited["scenes"][1], edited["scenes"][0]
        self.assert_save_refused(story_id, edited, "scene number and order")

        edited = self.edited_copy(story_id)
        edited["scenes"][2]["scene_number"] = 99
        self.assert_save_refused(story_id, edited, "scene number and order")

        edited = self.edited_copy(story_id)
        edited["scenes"][2]["location"] = "Somewhere else"
        self.assert_save_refused(story_id, edited, "location cannot be changed")

    def test_dialogue_speakers_and_count_are_locked(self):
        story_id = self.save_valid()

        edited = self.edited_copy(story_id)
        edited["scenes"][0]["dialogues"][0]["character"] = "Meetu"
        self.assert_save_refused(story_id, edited, "speaker cannot be changed")

        edited = self.edited_copy(story_id)
        edited["scenes"][0]["dialogues"][0]["character"] = "Ghost"
        self.assert_save_refused(story_id, edited, "speaker cannot be changed")

        edited = self.edited_copy(story_id)
        edited["scenes"][0]["dialogues"].pop()
        self.assert_save_refused(story_id, edited, "dialogue lines cannot be added or removed")

        edited = self.edited_copy(story_id)
        edited["scenes"][0]["dialogues"].append({"character": "Chintu", "line": "extra line"})
        self.assert_save_refused(story_id, edited, "dialogue lines cannot be added or removed")

    # ---- 13. Non-editable statuses ----------------------------------------
    def test_approved_story_cannot_be_edited(self):
        story_id = self.save_valid()
        story_review.approve_story(story_id)
        edited = self.edited_copy(story_id)
        edited["title"] = "Should not be saved"
        self.assert_save_refused(story_id, edited, "Only draft or rejected")

    def test_later_stage_stories_cannot_be_edited(self):
        for status in ("in_production", "rendered", "published", "failed"):
            with self.subTest(status=status):
                story_id = self.save_valid(f"Story {status}")
                db.update_story_status(story_id, status)
                edited = self.edited_copy(story_id)
                edited["title"] = "Should not be saved"
                self.assert_save_refused(story_id, edited, "Only draft or rejected")

    def test_database_layer_also_blocks_non_editable_content_updates(self):
        story_id = self.save_valid()
        story_review.approve_story(story_id)
        before = self.raw_row(story_id)
        with self.assertRaises(ValueError):
            db.update_story_content(story_id, make_valid_story("Overwrite attempt"))
        self.assertEqual(self.raw_row(story_id), before)

    def test_database_update_of_missing_story_returns_false(self):
        self.assertFalse(db.update_story_content(9999, make_valid_story()))

    def test_save_edits_to_missing_story(self):
        with self.assertRaises(story_review.StoryReviewError):
            story_review.save_story_edits(9999, make_valid_story())

    def test_legacy_invalid_story_cannot_be_saved(self):
        story_id = self.save_legacy_invalid()
        edited = self.edited_copy(story_id)
        edited["title"] = "Edited legacy"
        before = self.raw_row(story_id)
        with self.assertRaises(story_review.StoryReviewError):
            story_review.save_story_edits(story_id, edited)
        self.assertEqual(self.raw_row(story_id), before)


# ---------------------------------------------------------------------------
# 9-10. Approval
# ---------------------------------------------------------------------------
class TestApproval(ReviewTestCase):
    def test_approve_valid_story(self):
        story_id = self.save_valid()
        approved = story_review.approve_story(story_id)
        self.assertEqual(approved["status"], "approved")
        self.assertEqual(story_review.load_story(story_id)["status"], "approved")

    def test_approve_with_matching_screen_content(self):
        story_id = self.save_valid()
        edited = self.edited_copy(story_id)
        edited["title"] += "   "  # trailing spaces are not a real change
        approved = story_review.approve_story(story_id, edited)
        self.assertEqual(approved["status"], "approved")

    def test_approve_blocked_with_unsaved_changes(self):
        story_id = self.save_valid()
        edited = self.edited_copy(story_id)
        edited["scenes"][0]["narration"] += " unsaved words"
        with self.assertRaises(story_review.StoryReviewError) as ctx:
            story_review.approve_story(story_id, edited)
        self.assertIn("unsaved changes", str(ctx.exception))
        self.assertEqual(story_review.load_story(story_id)["status"], "draft")

    def test_approve_blocked_for_legacy_invalid_story(self):
        story_id = self.save_legacy_invalid()
        with self.assertRaises(story_review.StoryReviewError) as ctx:
            story_review.approve_story(story_id)
        self.assertIn("does not pass validation", str(ctx.exception))
        self.assertEqual(story_review.load_story(story_id)["status"], "draft")

    def test_approve_blocked_for_wrong_word_count(self):
        story = make_valid_story()
        for scene in story["scenes"]:
            scene["narration"] = "short"
        story_id = db.save_story(story)  # saved directly, bypassing review
        with self.assertRaises(story_review.StoryReviewError) as ctx:
            story_review.approve_story(story_id)
        self.assertIn("too short", str(ctx.exception))
        self.assertEqual(story_review.load_story(story_id)["status"], "draft")

    def test_approve_requires_draft(self):
        story_id = self.save_valid()
        story_review.reject_story(story_id)
        with self.assertRaises(story_review.StoryReviewError):
            story_review.approve_story(story_id)  # rejected must be reopened first
        story_review.reopen_story(story_id)
        story_review.approve_story(story_id)
        with self.assertRaises(story_review.StoryReviewError):
            story_review.approve_story(story_id)  # already approved
        self.assertEqual(story_review.load_story(story_id)["status"], "approved")

    def test_approve_missing_story(self):
        with self.assertRaises(story_review.StoryReviewError):
            story_review.approve_story(9999)

    def test_validation_problem_helper(self):
        valid_id = self.save_valid()
        self.assertIsNone(story_review.get_validation_problem(story_review.load_story(valid_id)))
        legacy_id = self.save_legacy_invalid()
        self.assertIsInstance(
            story_review.get_validation_problem(story_review.load_story(legacy_id)), str
        )
        self.assertIsInstance(story_review.get_validation_problem(None), str)


# ---------------------------------------------------------------------------
# 11-12. Rejecting and reopening
# ---------------------------------------------------------------------------
class TestRejectAndReopen(ReviewTestCase):
    def test_reject_draft_without_a_reason(self):
        story_id = self.save_valid()
        rejected = story_review.reject_story(story_id)
        self.assertEqual(rejected["status"], "rejected")

    def test_reopen_rejected_story(self):
        story_id = self.save_valid()
        story_review.reject_story(story_id)
        reopened = story_review.reopen_story(story_id)
        self.assertEqual(reopened["status"], "draft")

    def test_reject_requires_draft(self):
        story_id = self.save_valid()
        story_review.approve_story(story_id)
        with self.assertRaises(story_review.StoryReviewError):
            story_review.reject_story(story_id)
        self.assertEqual(story_review.load_story(story_id)["status"], "approved")

    def test_reopen_requires_rejected(self):
        story_id = self.save_valid()
        with self.assertRaises(story_review.StoryReviewError):
            story_review.reopen_story(story_id)  # still a draft
        story_review.approve_story(story_id)
        with self.assertRaises(story_review.StoryReviewError):
            story_review.reopen_story(story_id)  # approved stories cannot be reopened
        self.assertEqual(story_review.load_story(story_id)["status"], "approved")

    def test_status_actions_on_missing_story(self):
        for action in (story_review.reject_story, story_review.reopen_story):
            with self.assertRaises(story_review.StoryReviewError):
                action(9999)

    def test_stale_status_change_is_blocked_at_database_level(self):
        story_id = self.save_valid()
        story_review.reject_story(story_id)
        # A stale page still thinks the story is a draft.
        self.assertFalse(db.transition_story_status(story_id, "draft", "approved"))
        self.assertEqual(story_review.load_story(story_id)["status"], "rejected")
        self.assertFalse(db.transition_story_status(9999, "draft", "approved"))
        with self.assertRaises(ValueError):
            db.transition_story_status(story_id, "rejected", "not_a_status")


# ---------------------------------------------------------------------------
# Production gate
# ---------------------------------------------------------------------------
class TestProductionGate(ReviewTestCase):
    def test_only_production_ready_statuses_pass(self):
        story_id = self.save_valid()
        allowed = ("approved", "in_production", "rendered", "published")
        blocked = ("draft", "rejected", "failed")
        for status in allowed:
            with self.subTest(status=status):
                db.update_story_status(story_id, status)
                self.assertEqual(db.get_approved_story(story_id)["status"], status)
        for status in blocked:
            with self.subTest(status=status):
                db.update_story_status(story_id, status)
                with self.assertRaises(db.StoryNotApprovedError):
                    db.get_approved_story(story_id)

    def test_missing_story_returns_none(self):
        self.assertIsNone(db.get_approved_story(9999))

    def test_fresh_draft_is_blocked(self):
        story_id = self.save_valid()
        with self.assertRaises(db.StoryNotApprovedError):
            db.get_approved_story(story_id)


# ---------------------------------------------------------------------------
# 14. Existing data stays intact
# ---------------------------------------------------------------------------
class TestIntegrity(ReviewTestCase):
    def test_other_stories_and_characters_are_untouched(self):
        edited_id = self.save_valid("Story A")
        other_id = self.save_valid("Story B")
        db.add_character("Chintu", "Explorer", "Red cap", "Brave")
        other_before = self.raw_row(other_id)
        characters_before = db.get_all_characters()

        edited = self.edited_copy(edited_id)
        edited["title"] = "Story A edited"
        story_review.save_story_edits(edited_id, edited)
        story_review.reject_story(edited_id)

        self.assertEqual(self.raw_row(other_id), other_before)
        self.assertEqual(db.get_all_characters(), characters_before)
        self.assertEqual(len(db.get_all_stories()), 2)

    def test_id_and_creation_time_are_preserved(self):
        story_id = self.save_valid()
        before = self.raw_row(story_id)
        edited = self.edited_copy(story_id)
        edited["title"] = "Edited"
        story_review.save_story_edits(story_id, edited)
        story_review.reject_story(story_id)
        after = self.raw_row(story_id)
        self.assertEqual(after["story_id"], before["story_id"])
        self.assertEqual(after["created_at"], before["created_at"])

    def test_updated_at_changes_for_content_and_status(self):
        story_id = self.save_valid()
        original = self.raw_row(story_id)["updated_at"]

        with mock.patch.object(db, "_now", return_value="2099-01-01T00:00:00+00:00"):
            edited = self.edited_copy(story_id)
            edited["title"] = "Edited"
            story_review.save_story_edits(story_id, edited)
        after_content = self.raw_row(story_id)["updated_at"]
        self.assertEqual(after_content, "2099-01-01T00:00:00+00:00")
        self.assertNotEqual(after_content, original)

        with mock.patch.object(db, "_now", return_value="2100-01-01T00:00:00+00:00"):
            story_review.reject_story(story_id)
        self.assertEqual(self.raw_row(story_id)["updated_at"], "2100-01-01T00:00:00+00:00")

    def test_story_content_other_than_edits_is_preserved(self):
        story_id = self.save_valid()
        before = story_review.load_story(story_id)
        edited = self.edited_copy(story_id)
        edited["title"] = "Edited"
        after = story_review.save_story_edits(story_id, edited)
        self.assertEqual(after["characters"], before["characters"])
        self.assertEqual(after["topic"], before["topic"])
        self.assertEqual(after["genre"], before["genre"])
        for old, new in zip(before["scenes"], after["scenes"]):
            self.assertEqual(old["scene_number"], new["scene_number"])
            self.assertEqual(old["location"], new["location"])
            self.assertEqual(
                [d["character"] for d in old["dialogues"]],
                [d["character"] for d in new["dialogues"]],
            )


# ---------------------------------------------------------------------------
# Helpers used by the screen
# ---------------------------------------------------------------------------
class TestHelpers(ReviewTestCase):
    def test_has_unsaved_changes(self):
        story_id = self.save_valid()
        saved = story_review.load_story(story_id)

        self.assertFalse(story_review.has_unsaved_changes(saved, copy.deepcopy(saved)))

        spaced = copy.deepcopy(saved)
        spaced["summary"] = "  " + spaced["summary"] + "  "
        self.assertFalse(story_review.has_unsaved_changes(saved, spaced))

        for change in (
            lambda s: s.__setitem__("title", "x"),
            lambda s: s.__setitem__("moral", "x"),
            lambda s: s.__setitem__("summary", "x"),
            lambda s: s["scenes"][0].__setitem__("description", "x"),
            lambda s: s["scenes"][0].__setitem__("narration", "x"),
            lambda s: s["scenes"][0]["dialogues"][0].__setitem__("line", "x"),
        ):
            changed = copy.deepcopy(saved)
            change(changed)
            self.assertTrue(story_review.has_unsaved_changes(saved, changed))

    def test_preview_counts_match_the_validator(self):
        story = make_valid_story()
        words_count, seconds = story_review.preview_counts(story)
        self.assertEqual(words_count, BASE_WORDS)
        self.assertEqual(seconds, story["estimated_duration_seconds"])

    def test_preview_counts_work_for_out_of_range_content(self):
        story = make_valid_story()
        for scene in story["scenes"]:
            scene["narration"] = "short"
        words_count, seconds = story_review.preview_counts(story)
        self.assertEqual(words_count, SCENE_COUNT * (1 + LINES_PER_SCENE * LINE_WORDS))
        self.assertEqual(seconds, round(words_count / story_agent.WORDS_PER_SECOND))

    def test_preview_counts_return_none_for_invalid_structure(self):
        story = make_valid_story()
        story["scenes"] = "not a list"
        self.assertIsNone(story_review.preview_counts(story))
        self.assertIsNone(story_review.preview_counts(None))

    def test_is_editable(self):
        self.assertTrue(story_review.is_editable({"status": "draft"}))
        self.assertTrue(story_review.is_editable({"status": "rejected"}))
        for status in ("approved", "in_production", "rendered", "published", "failed"):
            self.assertFalse(story_review.is_editable({"status": status}))


# ---------------------------------------------------------------------------
# get_edit_problem(): a dry run of save_story_edits()
# ---------------------------------------------------------------------------
class TestEditProblem(ReviewTestCase):
    def test_valid_edit_has_no_problem(self):
        story_id = self.save_valid()
        saved = story_review.load_story(story_id)
        edited = copy.deepcopy(saved)
        self.assertIsNone(story_review.get_edit_problem(saved, edited))
        edited["title"] = "A new title"
        edited["scenes"][0]["narration"] += " one more"
        self.assertIsNone(story_review.get_edit_problem(saved, edited))

    def test_reports_the_reason_save_would_refuse(self):
        story_id = self.save_valid()
        saved = story_review.load_story(story_id)

        cases = {
            "too short": lambda e: [s.__setitem__("narration", "short") for s in e["scenes"]],
            "too long": lambda e: e["scenes"][0].__setitem__(
                "narration", e["scenes"][0]["narration"] + " " + words(100, "pad")
            ),
            "dialogue text cannot be empty": lambda e: e["scenes"][1]["dialogues"][0].__setitem__(
                "line", "  "
            ),
            "Characters": lambda e: e["characters"][0].__setitem__("role", "Changed"),
            "speaker cannot be changed": lambda e: e["scenes"][0]["dialogues"][0].__setitem__(
                "character", "Meetu"
            ),
            "location cannot be changed": lambda e: e["scenes"][0].__setitem__("location", "X"),
            "cannot be empty": lambda e: e.__setitem__("title", ""),
            "Scene 3": lambda e: e["scenes"][2].__setitem__("description", ""),
        }
        for expected, change in cases.items():
            with self.subTest(expected=expected):
                edited = copy.deepcopy(saved)
                change(edited)
                problem = story_review.get_edit_problem(saved, edited)
                self.assertIsNotNone(problem)
                self.assertIn(expected, problem)

    def test_invalid_shapes_are_reported_not_raised(self):
        story_id = self.save_valid()
        saved = story_review.load_story(story_id)
        for bad in (None, "text", 5, [], {"scenes": "x"}):
            with self.subTest(bad=bad):
                self.assertIsInstance(story_review.get_edit_problem(saved, bad), str)

    def test_get_edit_problem_agrees_with_save_story_edits(self):
        """The helper says 'no problem' exactly when a real save succeeds."""
        saved_id = self.save_valid()
        saved = story_review.load_story(saved_id)

        def add_words(e):
            e["scenes"][0]["narration"] += " plus words"

        changes = [
            lambda e: None,
            add_words,
            lambda e: e.__setitem__("summary", "New summary"),
            lambda e: e["scenes"][4].__setitem__("narration", ""),
            lambda e: e["scenes"][4]["dialogues"][0].__setitem__("line", ""),
            lambda e: e["scenes"].pop(),
            lambda e: e["characters"].pop(),
            lambda e: e.__setitem__("genre", "Comedy"),
            lambda e: [s.__setitem__("narration", "x") for s in e["scenes"]],
        ]
        for number, change in enumerate(changes):
            with self.subTest(case=number):
                edited = copy.deepcopy(saved)
                change(edited)
                problem = story_review.get_edit_problem(saved, edited)
                try:
                    story_review.save_story_edits(saved_id, copy.deepcopy(edited))
                    saved_ok = True
                except story_review.StoryReviewError:
                    saved_ok = False
                self.assertEqual(problem is None, saved_ok)
                if saved_ok:  # keep the stored story in sync for the next case
                    saved = story_review.load_story(saved_id)

    def test_get_edit_problem_never_saves_anything(self):
        story_id = self.save_valid()
        saved = story_review.load_story(story_id)
        edited = copy.deepcopy(saved)
        edited["title"] = "Not saved"
        before = self.raw_row(story_id)
        story_review.get_edit_problem(saved, edited)
        self.assertEqual(self.raw_row(story_id), before)


if __name__ == "__main__":
    unittest.main()