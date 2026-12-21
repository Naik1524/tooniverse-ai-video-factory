"""
Tests for core/visual_production.py.

Run from the project root:
    python -m unittest tests.test_visual_production -v

Every test uses a temporary SQLite database (never your real one) and Gemini
is blocked.
"""

import inspect
import unittest
from unittest import mock

from core import scene_manager, visual_production
from database import db
from tests.test_scene_manager import char, make_custom_story
from tests.test_story_review import ReviewTestCase

ALL_STATUSES = (
    "draft", "rejected", "failed", "approved", "in_production", "rendered", "published",
)
ELIGIBLE = ("approved", "in_production", "rendered", "published")
EXCLUDED = ("draft", "rejected", "failed")


class TestEligibleStories(ReviewTestCase):
    def save_with_status(self, status, title=None):
        story_id = self.save_valid(title or f"Story {status}")
        if status != "draft":
            self.assertTrue(db.update_story_status(story_id, status))
        return story_id

    def test_the_eligible_statuses_are_exactly_the_four_production_statuses(self):
        self.assertEqual(set(visual_production.ELIGIBLE_STATUSES), set(ELIGIBLE))
        self.assertEqual(visual_production.ELIGIBLE_STATUSES, db.PRODUCTION_READY_STATUSES)

    def test_all_four_eligible_statuses_are_listed(self):
        ids = {status: self.save_with_status(status) for status in ELIGIBLE}
        listed = visual_production.list_eligible_stories()
        self.assertEqual({s["story_id"] for s in listed}, set(ids.values()))
        self.assertEqual({s["status"] for s in listed}, set(ELIGIBLE))

    def test_draft_rejected_and_failed_stories_are_excluded(self):
        excluded = [self.save_with_status(status) for status in EXCLUDED]
        approved = self.save_with_status("approved")
        listed_ids = [s["story_id"] for s in visual_production.list_eligible_stories()]
        self.assertEqual(listed_ids, [approved])
        for story_id in excluded:
            self.assertNotIn(story_id, listed_ids)

    def test_every_status_is_either_listed_or_excluded(self):
        for status in ALL_STATUSES:
            with self.subTest(status=status):
                story_id = self.save_with_status(status)
                listed = story_id in [s["story_id"] for s in visual_production.list_eligible_stories()]
                self.assertEqual(listed, status in ELIGIBLE)

    def test_newest_story_comes_first(self):
        first = self.save_with_status("approved", "First")
        second = self.save_with_status("approved", "Second")
        third = self.save_with_status("published", "Third")
        self.assertEqual(
            [s["story_id"] for s in visual_production.list_eligible_stories()],
            [third, second, first],
        )

    def test_empty_database_gives_an_empty_list(self):
        self.assertEqual(visual_production.list_eligible_stories(), [])

    def test_no_eligible_story_gives_an_empty_list(self):
        self.save_with_status("draft")
        self.save_with_status("rejected")
        self.assertEqual(visual_production.list_eligible_stories(), [])

    def test_items_have_the_summary_fields_the_page_needs(self):
        self.save_with_status("approved", "Mera Title")
        item = visual_production.list_eligible_stories()[0]
        for field in ("story_id", "title", "status", "spoken_word_count",
                      "estimated_duration_seconds", "created_at"):
            self.assertIn(field, item)
        self.assertEqual(item["title"], "Mera Title")

    def test_listing_does_not_change_the_database(self):
        story_id = self.save_with_status("approved")
        draft_id = self.save_with_status("draft")
        before = (self.raw_row(story_id), self.raw_row(draft_id))
        visual_production.list_eligible_stories()
        self.assertEqual((self.raw_row(story_id), self.raw_row(draft_id)), before)

    def test_database_errors_become_visual_production_errors(self):
        with mock.patch.object(db, "get_all_stories", side_effect=db.DatabaseError("disk problem")):
            with self.assertRaises(visual_production.VisualProductionError) as ctx:
                visual_production.list_eligible_stories()
        self.assertIn("disk problem", str(ctx.exception))

    def test_a_row_with_an_unknown_status_is_not_listed(self):
        with mock.patch.object(db, "get_all_stories", return_value=[
            {"story_id": 1, "status": "mystery"}, {"story_id": 2, "status": "approved"}, {"story_id": 3},
        ]):
            listed = visual_production.list_eligible_stories()
        self.assertEqual([s["story_id"] for s in listed], [2])


class TestSceneStatus(unittest.TestCase):
    def record(self, **changes):
        base = {
            "landscape_prompt": "landscape text",
            "vertical_prompt": "vertical text",
            "has_characters": True,
            "characters_present": [{"name": "Chintu"}, {"name": "Meetu"}],
            "scene_number": 4,
            "location": "River",
            "estimated_duration_seconds": 31,
        }
        base.update(changes)
        return base

    def test_a_normal_scene_has_ready_prompts_and_no_image(self):
        status = visual_production.scene_status(self.record())
        self.assertEqual(status["prompts"], visual_production.PROMPTS_READY)
        self.assertTrue(status["prompts_ok"])
        self.assertEqual(status["image"], visual_production.IMAGE_NOT_GENERATED)
        self.assertIn("Not generated", status["label"])
        self.assertIn("Ready", status["label"])

    def test_a_scene_without_characters_is_flagged(self):
        status = visual_production.scene_status(self.record(has_characters=False, characters_present=[]))
        self.assertEqual(status["prompts"], visual_production.PROMPTS_NO_CHARACTERS)
        self.assertTrue(status["prompts_ok"])

    def test_missing_prompts_are_reported(self):
        for changes in ({"landscape_prompt": ""}, {"vertical_prompt": "  "}, {"landscape_prompt": None}):
            with self.subTest(changes=changes):
                status = visual_production.scene_status(self.record(**changes))
                self.assertEqual(status["prompts"], visual_production.PROMPTS_MISSING)
                self.assertFalse(status["prompts_ok"])

    def test_the_image_is_always_not_generated_for_now(self):
        for scene in (self.record(), self.record(has_characters=False), self.record(landscape_prompt="")):
            self.assertEqual(visual_production.scene_status(scene)["image"], "Not generated")

    def test_character_names(self):
        self.assertEqual(visual_production.character_names(self.record()), "Chintu, Meetu")
        self.assertEqual(visual_production.character_names(self.record(characters_present=[])), "-")
        self.assertEqual(visual_production.character_names({}), "-")


class TestSceneTable(ReviewTestCase):
    def test_one_row_per_scene_in_order_with_all_columns(self):
        story = make_custom_story(
            [char("Chintu"), char("Meetu")],
            [
                {"location": "Forest", "narration": "Chintu ghoom raha tha."},
                {"location": "Lake", "narration": "Subah ho gayi.", "dialogues": [("Meetu", "Hello")]},
                {"location": "Hill", "narration": "Shaanti."},
            ],
        )
        breakdown = scene_manager.breakdown_story(story)
        rows = visual_production.scene_table_rows(breakdown)
        self.assertEqual([r["Scene"] for r in rows], [1, 2, 3])
        self.assertEqual([r["Location"] for r in rows], ["Forest", "Lake", "Hill"])
        self.assertEqual([r["Characters"] for r in rows], ["Chintu", "Meetu", "-"])
        self.assertEqual([r["Prompts"] for r in rows], ["Ready", "Ready", "Ready (no character identified)"])
        self.assertEqual({r["Image"] for r in rows}, {"Not generated"})
        for row, scene in zip(rows, breakdown["scenes"]):
            self.assertEqual(row["Duration"], f"{scene['estimated_duration_seconds']}s")
        self.assertEqual(set(rows[0]), {"Scene", "Location", "Duration", "Characters", "Prompts", "Image"})

    def test_an_empty_breakdown_gives_no_rows(self):
        self.assertEqual(visual_production.scene_table_rows({}), [])
        self.assertEqual(visual_production.scene_table_rows({"scenes": []}), [])


class TestModuleIsReadOnlyAndAiFree(unittest.TestCase):
    def test_no_write_calls_ai_or_image_code(self):
        source = inspect.getsource(visual_production)
        for forbidden in (
            "update_story", "transition_story", "save_story", "add_character",
            "delete_character", "update_character", "gemini", "generate_text",
            "requests", "urllib", "PIL", "subprocess", "open(",
        ):
            self.assertNotIn(forbidden, source, forbidden)


if __name__ == "__main__":
    unittest.main()
