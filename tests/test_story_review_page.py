"""
Tests for the Story Review page in app/main.py.

Run from the project root (venv active):
    python -m unittest tests.test_story_review_page -v

These tests drive the real Streamlit app with Streamlit's built-in AppTest
(Streamlit 1.28 or newer). They cannot test a real browser, so a short manual
checklist covers that.

Safety:
  - Every test uses its own temporary SQLite file. The real database
    (database/tooniverse.db) is never opened.
  - Gemini, the Story Agent's generate_text and produce_story are all patched
    to raise an error. Each test fails if any of them is called.
"""

import copy
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from streamlit.testing.v1 import AppTest

from database import db
from tests.test_story_review import BASE_WORDS, make_valid_story, words

MAIN_PY = Path(__file__).resolve().parents[1] / "app" / "main.py"

DASHBOARD = "🏠 Dashboard"
CREATE_EPISODE = "🎬 Create Cartoon Episode"
REVIEW = "✅ Story Review"
CREATE_SHORT = "📱 Create YouTube Short"
CHARACTERS_PAGE = "🧸 Manage Characters"
HISTORY = "📜 Production History"

ORIGINAL_PAGES = [DASHBOARD, CREATE_EPISODE, CREATE_SHORT, CHARACTERS_PAGE, HISTORY]


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def key(story_id: int, field: str, version: int = 0) -> str:
    """The widget key the page uses for one editable field."""
    return f"rv_{story_id}_{version}_{field}"


def widget(at: AppTest, widget_key: str):
    for element in list(at.text_input) + list(at.text_area):
        if element.key == widget_key:
            return element
    raise AssertionError(f"No text box with key {widget_key!r} on the page.")


def has_widget(at: AppTest, widget_key: str) -> bool:
    return any(e.key == widget_key for e in list(at.text_input) + list(at.text_area))


def button(at: AppTest, text: str):
    for element in at.button:
        if text in element.label:
            return element
    return None


def metric(at: AppTest, label: str):
    for element in at.metric:
        if element.label == label:
            return element
    raise AssertionError(f"No metric named {label!r}.")


def has_message(elements, fragment: str) -> bool:
    return any(fragment in element.value for element in elements)


def go(at: AppTest, page: str) -> AppTest:
    at.sidebar.radio[0].set_value(page).run()
    return at


# ---------------------------------------------------------------------------
# Base class: temporary database, Gemini blocked
# ---------------------------------------------------------------------------
class PageTestCase(unittest.TestCase):
    def setUp(self):
        self.real_db_path = db.DB_PATH
        self.real_initialized = db._initialized

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self._restore_db)

        db.DB_PATH = Path(self.tmp.name) / "test_tooniverse.db"
        db._initialized = False
        self.assertNotEqual(db.DB_PATH, self.real_db_path)

        self.gemini_mocks = []
        for target in (
            "core.story_agent.generate_text",
            "integrations.ai_providers.gemini_provider.generate_text",
            "core.production_manager.produce_story",
        ):
            patcher = mock.patch(
                target, side_effect=AssertionError(f"{target} must never be called in tests.")
            )
            self.gemini_mocks.append(patcher.start())
            self.addCleanup(patcher.stop)

    def _restore_db(self):
        db.DB_PATH = self.real_db_path
        db._initialized = self.real_initialized

    def tearDown(self):
        for gemini_mock in self.gemini_mocks:
            self.assertFalse(gemini_mock.called, "Gemini generation was triggered.")

    # ---- helpers ----------------------------------------------------------
    def save_story(self, title: str = "Chintu ka Safar") -> int:
        return db.save_story(make_valid_story(title))

    def save_legacy_invalid(self) -> int:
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

    def open_app(self) -> AppTest:
        at = AppTest.from_file(str(MAIN_PY), default_timeout=60).run()
        self.assertEqual(len(at.exception), 0, [e.value for e in at.exception])
        return at

    def open_review(self) -> AppTest:
        at = go(self.open_app(), REVIEW)
        self.assertEqual(len(at.exception), 0, [e.value for e in at.exception])
        return at

    def stored(self, story_id: int) -> dict:
        return db.get_story_by_id(story_id)

    def drafts(self, at: AppTest) -> dict:
        return at.session_state["review_drafts"] if "review_drafts" in at.session_state else {}

    def saved_narration(self, story_id: int, scene: int = 0) -> str:
        return self.stored(story_id)["scenes"][scene]["narration"]


# ---------------------------------------------------------------------------
# Navigation and display
# ---------------------------------------------------------------------------
class TestNavigationAndDisplay(PageTestCase):
    def test_sidebar_has_story_review_and_all_existing_pages(self):
        at = self.open_app()
        options = list(at.sidebar.radio[0].options)
        for page in ORIGINAL_PAGES + [REVIEW]:
            self.assertIn(page, options)
        self.assertEqual(options.index(REVIEW), options.index(CREATE_EPISODE) + 1)

    def test_empty_state(self):
        at = self.open_review()
        self.assertTrue(has_message(at.info, "No saved stories yet"))
        self.assertEqual(len(at.dataframe), 0)

    def test_table_lists_stories_newest_first(self):
        first = self.save_story("First")
        second = self.save_story("Second")
        at = self.open_review()
        table = at.dataframe[0].value
        self.assertEqual(
            list(table.columns), ["ID", "Title", "Status", "Words", "Duration", "Created"]
        )
        self.assertEqual(list(table["ID"]), [second, first])
        self.assertEqual(list(table["Title"]), ["Second", "First"])
        self.assertEqual(list(table["Status"]), ["Draft", "Draft"])
        self.assertEqual(list(table["Words"]), [BASE_WORDS, BASE_WORDS])
        self.assertEqual(table["Duration"][0], "4m 34s")

    def test_selected_story_shows_nine_scenes_and_locked_characters(self):
        story_id = self.save_story()
        at = self.open_review()
        labels = [e.label for e in at.expander]
        scene_labels = [label for label in labels if "Scene" in label]
        character_labels = [label for label in labels if "🧸" in label]
        self.assertEqual(len(scene_labels), 9)
        self.assertEqual(len(character_labels), 3)
        self.assertIn("Scene 1 - Location 1", scene_labels[0])

        # 3 story fields + 9 x (description + narration) + 27 dialogue lines
        boxes = list(at.text_input) + list(at.text_area)
        self.assertEqual(len(boxes), 3 + 9 * 2 + 27)
        # Nothing for characters, locations or scene numbers can be edited.
        for box in boxes:
            self.assertNotIn("location", box.key)
            self.assertNotIn("character", box.key)
            self.assertNotIn("number", box.key)
        self.assertEqual(widget(at, key(story_id, "title")).value, "Chintu ka Safar")

    def test_dialogue_boxes_are_labelled_with_the_locked_speaker(self):
        self.save_story()
        at = self.open_review()
        labels = [e.label for e in at.text_input]
        self.assertIn("Chintu says", labels)
        self.assertIn("Meetu says", labels)
        self.assertIn("Bholu says", labels)

    def test_legacy_invalid_story_renders_and_cannot_be_approved(self):
        story_id = self.save_legacy_invalid()
        at = self.open_review()
        self.assertEqual(len(at.exception), 0)
        self.assertTrue(button(at, "Approve").disabled)
        self.assertTrue(has_message(at.warning, "Validation problem"))
        self.assertTrue(has_message(at.caption, "Approval is disabled"))
        self.assertEqual(self.stored(story_id)["status"], "draft")

    def test_selected_story_is_remembered_across_pages(self):
        first = self.save_story("First")
        self.save_story("Second")
        at = self.open_review()
        at.selectbox[0].set_value(first).run()
        go(at, DASHBOARD)
        go(at, REVIEW)
        self.assertEqual(at.selectbox[0].value, first)

    def test_selector_works_on_every_change_not_every_other_one(self):
        """Regression test: the selector must never ignore a choice."""
        first = self.save_story("First")
        second = self.save_story("Second")
        at = self.open_review()
        for expected in (first, second, first, second, first, first, second):
            at.selectbox[0].set_value(expected).run()
            self.assertEqual(at.selectbox[0].value, expected)
            self.assertTrue(has_widget(at, key(expected, "title")))
            self.assertEqual(metric(at, "Story ID").value, str(expected))

    def test_selection_survives_status_and_title_changes_of_the_selected_story(self):
        """Regression test: changing a story must never bounce you to another story."""
        older = self.save_story("Older story")
        newer = self.save_story("Newer story")  # the default selection
        at = self.open_review()
        at.selectbox[0].set_value(older).run()
        self.assertEqual(at.selectbox[0].value, older)

        widget(at, key(older, "title")).set_value("Older story, edited").run()
        self.assertEqual(at.selectbox[0].value, older)

        button(at, "Save").click().run()  # the saved title changes
        self.assertEqual(at.selectbox[0].value, older)
        self.assertEqual(metric(at, "Story ID").value, str(older))

        button(at, "Reject").click().run()  # the status changes
        self.assertEqual(at.selectbox[0].value, older)
        self.assertEqual(self.stored(older)["status"], "rejected")
        self.assertTrue(has_message(at.success, "Story rejected"))

        button(at, "Reopen").click().run()  # and back again
        self.assertEqual(at.selectbox[0].value, older)
        self.assertEqual(self.stored(older)["status"], "draft")
        self.assertTrue(has_message(at.success, "Story reopened as a draft"))

        button(at, "Approve").click().run()
        self.assertEqual(at.selectbox[0].value, older)
        self.assertEqual(self.stored(older)["status"], "approved")
        self.assertEqual(self.stored(newer)["status"], "draft")  # the other story is untouched

    def test_selector_option_text_never_changes_when_a_story_changes(self):
        """
        Guard for a bug only a real browser shows: if the option text contained the
        title or status, editing/rejecting a story would make the browser treat the
        selector as a new widget and jump back to the first story. AppTest cannot
        reproduce the jump, so this checks the property that prevents it.
        """
        story_id = self.save_story("Original title")
        at = self.open_review()
        before = list(at.selectbox[0].options)
        widget(at, key(story_id, "title")).set_value("A different title").run()
        button(at, "Save").click().run()
        button(at, "Reject").click().run()
        button(at, "Reopen").click().run()
        button(at, "Approve").click().run()
        self.assertEqual(list(at.selectbox[0].options), before)
        for option in before:
            self.assertNotIn("Original title", option)
            self.assertNotIn("draft", option.lower())

    def test_selection_survives_a_new_story_appearing(self):
        first = self.save_story("First")
        self.save_story("Second")
        at = self.open_review()
        at.selectbox[0].set_value(first).run()
        newest = self.save_story("Newly generated")  # e.g. from Create Cartoon Episode
        at.run()
        self.assertEqual(at.selectbox[0].value, first)
        self.assertTrue(
            any(option.startswith(f"Story #{newest} ") for option in at.selectbox[0].options),
            "The new story should be listed in the selector.",
        )

    def test_locked_story_never_shows_unsaved_text(self):
        story_id = self.save_story()
        at = self.open_review()
        button(at, "Approve").click().run()
        for field, expected in (("title", "Chintu ka Safar"), ("moral", "Always be kind")):
            box = widget(at, key(story_id, field, version="1L"))
            self.assertEqual(box.value, expected)
            self.assertTrue(box.disabled)
        self.assertFalse(has_message(at.warning, "unsaved changes"))


# ---------------------------------------------------------------------------
# Live counts and validation messages
# ---------------------------------------------------------------------------
class TestLiveCounts(PageTestCase):
    def test_counts_follow_the_typed_text_without_saving(self):
        story_id = self.save_story()
        at = self.open_review()
        self.assertEqual(metric(at, "Spoken Words").value, str(BASE_WORDS))

        narration_key = key(story_id, "s0_narration")
        original = widget(at, narration_key).value
        widget(at, narration_key).set_value(original + " one two three four five").run()

        self.assertEqual(metric(at, "Spoken Words").value, str(BASE_WORDS + 5))
        self.assertIn("5", metric(at, "Spoken Words").delta)
        self.assertEqual(metric(at, "Est. Duration").value, "4m 36s")  # 635 / 2.3 = 276 s
        self.assertEqual(self.stored(story_id)["spoken_word_count"], BASE_WORDS)  # not saved

    def test_too_short_text_shows_a_problem_but_save_stays_available(self):
        story_id = self.save_story()
        at = self.open_review()
        for i in range(9):
            widget(at, key(story_id, f"s{i}_narration")).set_value("short")
        at.run()
        self.assertTrue(has_message(at.warning, "too short"))
        self.assertTrue(has_message(at.warning, "unsaved changes"))
        self.assertFalse(button(at, "Save").disabled)

    def test_blank_dialogue_line_is_reported_before_saving(self):
        story_id = self.save_story()
        at = self.open_review()
        widget(at, key(story_id, "s1_d0")).set_value("   ").run()
        self.assertTrue(has_message(at.warning, "dialogue text cannot be empty"))

    def test_no_unsaved_warning_on_a_clean_story(self):
        self.save_story()
        at = self.open_review()
        self.assertFalse(has_message(at.warning, "unsaved changes"))
        self.assertTrue(has_message(at.success, "passes all validation"))
        self.assertTrue(button(at, "Save").disabled)


# ---------------------------------------------------------------------------
# Drafts: preserved across pages and stories, independent per story
# ---------------------------------------------------------------------------
class TestDrafts(PageTestCase):
    def test_unsaved_edits_survive_a_page_switch(self):
        story_id = self.save_story()
        at = self.open_review()
        title_key = key(story_id, "title")
        narration_key = key(story_id, "s2_narration")
        narration = widget(at, narration_key).value + " extra words here"
        widget(at, title_key).set_value("Typed title").run()
        widget(at, narration_key).set_value(narration).run()

        go(at, DASHBOARD)
        go(at, REVIEW)

        self.assertEqual(widget(at, title_key).value, "Typed title")
        self.assertEqual(widget(at, narration_key).value, narration)
        self.assertTrue(has_message(at.warning, "unsaved changes"))
        self.assertEqual(metric(at, "Spoken Words").value, str(BASE_WORDS + 3))
        self.assertEqual(self.stored(story_id)["title"], "Chintu ka Safar")  # still unsaved

    def test_unsaved_edit_survives_when_committed_in_the_same_run_as_the_page_switch(self):
        story_id = self.save_story()
        at = self.open_review()
        title_key = key(story_id, "title")
        widget(at, title_key).set_value("Typed in the same run")
        at.sidebar.radio[0].set_value(HISTORY)
        at.run()  # one run: the text box commits AND the page changes
        go(at, REVIEW)
        self.assertEqual(widget(at, title_key).value, "Typed in the same run")
        self.assertTrue(has_message(at.warning, "unsaved changes"))

    def test_drafts_are_independent_for_each_story(self):
        story_a = self.save_story("Story A")
        story_b = self.save_story("Story B")  # newest, so selected first
        at = self.open_review()
        self.assertEqual(at.selectbox[0].value, story_b)

        widget(at, key(story_b, "title")).set_value("B typed").run()
        at.selectbox[0].set_value(story_a).run()
        # A has no draft, so it shows its own saved text and no warning.
        self.assertEqual(widget(at, key(story_a, "title")).value, "Story A")
        self.assertFalse(has_message(at.warning, "unsaved changes"))

        widget(at, key(story_a, "title")).set_value("A typed").run()
        at.selectbox[0].set_value(story_b).run()
        self.assertEqual(widget(at, key(story_b, "title")).value, "B typed")
        self.assertTrue(has_message(at.warning, "unsaved changes"))

        at.selectbox[0].set_value(story_a).run()
        self.assertEqual(widget(at, key(story_a, "title")).value, "A typed")

        drafts = self.drafts(at)
        self.assertEqual(drafts[story_a]["title"], "A typed")
        self.assertEqual(drafts[story_b]["title"], "B typed")
        self.assertEqual(self.stored(story_a)["title"], "Story A")
        self.assertEqual(self.stored(story_b)["title"], "Story B")

    def test_edit_survives_switching_story_in_the_same_run(self):
        story_a = self.save_story("Story A")
        story_b = self.save_story("Story B")
        at = self.open_review()
        at.selectbox[0].set_value(story_a).run()
        widget(at, key(story_a, "moral")).set_value("Typed moral")
        at.selectbox[0].set_value(story_b)
        at.run()  # one run: commit the text AND change the story
        at.selectbox[0].set_value(story_a).run()
        self.assertEqual(widget(at, key(story_a, "moral")).value, "Typed moral")

    def test_saving_one_story_keeps_the_other_stories_draft(self):
        story_a = self.save_story("Story A")
        story_b = self.save_story("Story B")
        at = self.open_review()
        widget(at, key(story_b, "title")).set_value("B draft").run()
        at.selectbox[0].set_value(story_a).run()
        widget(at, key(story_a, "title")).set_value("A saved title").run()
        button(at, "Save").click().run()

        self.assertEqual(self.stored(story_a)["title"], "A saved title")
        self.assertEqual(self.stored(story_b)["title"], "Story B")
        self.assertNotIn(story_a, self.drafts(at))
        self.assertEqual(self.drafts(at)[story_b]["title"], "B draft")
        at.selectbox[0].set_value(story_b).run()
        self.assertEqual(widget(at, key(story_b, "title")).value, "B draft")


# ---------------------------------------------------------------------------
# Saving
# ---------------------------------------------------------------------------
class TestSaving(PageTestCase):
    def test_successful_save_persists_and_clears_the_unsaved_warning(self):
        story_id = self.save_story()
        at = self.open_review()
        narration_key = key(story_id, "s0_narration")
        new_text = widget(at, narration_key).value + " one two three"
        widget(at, narration_key).set_value(new_text)
        widget(at, key(story_id, "title")).set_value("  Naya Title  ")
        at.run()

        self.assertTrue(has_message(at.warning, "unsaved changes"))
        self.assertFalse(button(at, "Save").disabled)
        self.assertTrue(button(at, "Approve").disabled)

        button(at, "Save").click().run()

        # Saved to SQLite, with recalculated counts.
        row = self.stored(story_id)
        self.assertEqual(row["title"], "Naya Title")
        self.assertEqual(row["scenes"][0]["narration"], new_text)
        self.assertEqual(row["spoken_word_count"], BASE_WORDS + 3)
        self.assertEqual(row["status"], "draft")
        # The warning is gone and the editor reloaded from the saved story.
        self.assertTrue(has_message(at.success, "Changes saved"))
        self.assertFalse(has_message(at.warning, "unsaved changes"))
        self.assertTrue(button(at, "Save").disabled)
        self.assertFalse(button(at, "Approve").disabled)
        self.assertEqual(widget(at, key(story_id, "title", version=1)).value, "Naya Title")
        self.assertEqual(metric(at, "Spoken Words").value, str(BASE_WORDS + 3))
        self.assertNotIn(story_id, self.drafts(at))
        # The table shows the new numbers.
        self.assertEqual(at.dataframe[0].value["Words"][0], BASE_WORDS + 3)
        self.assertEqual(at.dataframe[0].value["Title"][0], "Naya Title")

    def test_failed_save_shows_the_error_and_keeps_typed_text(self):
        story_id = self.save_story()
        at = self.open_review()
        for i in range(9):
            widget(at, key(story_id, f"s{i}_narration")).set_value("short")
        widget(at, key(story_id, "title")).set_value("Typed title")
        at.run()
        before = self.stored(story_id)

        button(at, "Save").click().run()

        self.assertTrue(has_message(at.error, "not saved"))
        self.assertTrue(has_message(at.error, "too short"))
        self.assertEqual(self.stored(story_id), before)  # nothing saved
        self.assertEqual(widget(at, key(story_id, "title")).value, "Typed title")
        self.assertEqual(widget(at, key(story_id, "s3_narration")).value, "short")
        self.assertTrue(has_message(at.warning, "unsaved changes"))
        self.assertIn("title", self.drafts(at)[story_id])
        # Still true after leaving the page and coming back.
        go(at, DASHBOARD)
        go(at, REVIEW)
        self.assertEqual(widget(at, key(story_id, "title")).value, "Typed title")
        self.assertEqual(widget(at, key(story_id, "s3_narration")).value, "short")

    def test_failed_save_for_a_blank_dialogue_keeps_text_and_saves_nothing(self):
        story_id = self.save_story()
        at = self.open_review()
        widget(at, key(story_id, "title")).set_value("Typed title")
        widget(at, key(story_id, "s0_d1")).set_value("")
        at.run()
        before = self.stored(story_id)
        button(at, "Save").click().run()
        self.assertTrue(has_message(at.error, "dialogue text cannot be empty"))
        self.assertEqual(self.stored(story_id), before)
        self.assertEqual(widget(at, key(story_id, "title")).value, "Typed title")

    def test_saving_a_rejected_story_keeps_it_rejected(self):
        story_id = self.save_story()
        at = self.open_review()
        button(at, "Reject").click().run()
        self.assertEqual(self.stored(story_id)["status"], "rejected")

        widget(at, key(story_id, "summary")).set_value("New summary").run()
        button(at, "Save").click().run()
        row = self.stored(story_id)
        self.assertEqual(row["summary"], "New summary")
        self.assertEqual(row["status"], "rejected")

    def test_save_after_the_story_was_approved_elsewhere_changes_nothing(self):
        story_id = self.save_story()
        at = self.open_review()
        widget(at, key(story_id, "title")).set_value("Late edit").run()
        db.transition_story_status(story_id, "draft", "approved")  # another tab/session
        before = self.stored(story_id)

        button(at, "Save").click().run()

        # Nothing was saved, and the user is told why (not a silent drop).
        self.assertEqual(self.stored(story_id), before)
        self.assertTrue(has_message(at.warning, "status changed from 'draft' to 'approved'"))
        self.assertTrue(has_message(at.warning, "earlier unsaved edits could not be saved"))
        # The locked story shows its saved text, never the stale typed text.
        locked_title = widget(at, key(story_id, "title", version="0L"))
        self.assertEqual(locked_title.value, "Chintu ka Safar")
        self.assertTrue(locked_title.disabled)
        self.assertIsNone(button(at, "Save"))
        self.assertNotIn(story_id, self.drafts(at))
        # The warnings are shown once, not on every later run.
        at.run()
        self.assertFalse(has_message(at.warning, "status changed"))
        self.assertFalse(has_message(at.warning, "earlier unsaved edits"))

    def test_service_still_refuses_a_stale_save(self):
        """Second line of defence: even a stale call cannot overwrite a locked story."""
        from core import story_review

        story_id = self.save_story()
        edited = copy.deepcopy(self.stored(story_id))
        edited["title"] = "Late edit"
        db.transition_story_status(story_id, "draft", "approved")
        before = self.stored(story_id)
        with self.assertRaises(story_review.StoryReviewError):
            story_review.save_story_edits(story_id, edited)
        self.assertEqual(self.stored(story_id), before)


# ---------------------------------------------------------------------------
# Approval
# ---------------------------------------------------------------------------
class TestApproval(PageTestCase):
    def test_approve_is_disabled_with_unsaved_changes_and_nothing_is_lost(self):
        story_id = self.save_story()
        at = self.open_review()
        widget(at, key(story_id, "moral")).set_value("Unsaved moral").run()

        self.assertTrue(button(at, "Approve").disabled)
        self.assertTrue(has_message(at.caption, "Approval is disabled until your changes are saved"))
        self.assertEqual(self.stored(story_id)["status"], "draft")
        self.assertEqual(widget(at, key(story_id, "moral")).value, "Unsaved moral")
        self.assertEqual(self.drafts(at)[story_id]["moral"], "Unsaved moral")

    def test_approve_valid_story(self):
        story_id = self.save_story()
        at = self.open_review()
        self.assertFalse(button(at, "Approve").disabled)
        button(at, "Approve").click().run()

        self.assertEqual(self.stored(story_id)["status"], "approved")
        self.assertTrue(has_message(at.success, "Story approved"))
        self.assertTrue(has_message(at.success, "Approved: ready for visual production"))

    def test_approved_story_is_read_only_with_no_actions(self):
        story_id = self.save_story()
        at = self.open_review()
        button(at, "Approve").click().run()

        for box in list(at.text_input) + list(at.text_area):
            self.assertTrue(box.disabled, box.key)
        for label in ("Save", "Approve", "Reject", "Reopen"):
            self.assertIsNone(button(at, label), label)
        self.assertEqual(self.stored(story_id)["status"], "approved")
        self.assertEqual(db.get_approved_story(story_id)["status"], "approved")

    def test_edit_save_then_approve(self):
        story_id = self.save_story()
        at = self.open_review()
        widget(at, key(story_id, "s4_narration")).set_value(
            widget(at, key(story_id, "s4_narration")).value + " extra"
        ).run()
        self.assertTrue(button(at, "Approve").disabled)
        button(at, "Save").click().run()
        self.assertFalse(button(at, "Approve").disabled)
        button(at, "Approve").click().run()
        row = self.stored(story_id)
        self.assertEqual(row["status"], "approved")
        self.assertEqual(row["spoken_word_count"], BASE_WORDS + 1)

    def test_invalid_story_cannot_be_approved_even_after_other_edits(self):
        story_id = self.save_legacy_invalid()
        at = self.open_review()
        self.assertTrue(button(at, "Approve").disabled)
        widget(at, key(story_id, "title")).set_value("Edited legacy").run()
        self.assertTrue(button(at, "Approve").disabled)
        self.assertEqual(self.stored(story_id)["status"], "draft")

    def test_drafts_never_enter_the_production_gate(self):
        story_id = self.save_story()
        self.open_review()
        with self.assertRaises(db.StoryNotApprovedError):
            db.get_approved_story(story_id)


# ---------------------------------------------------------------------------
# Reject and reopen
# ---------------------------------------------------------------------------
class TestRejectAndReopen(PageTestCase):
    def test_reject_keeps_unsaved_edits(self):
        story_id = self.save_story()
        at = self.open_review()
        widget(at, key(story_id, "title")).set_value("Typed before reject").run()

        button(at, "Reject").click().run()

        self.assertEqual(self.stored(story_id)["status"], "rejected")
        self.assertEqual(self.stored(story_id)["title"], "Chintu ka Safar")  # not saved
        self.assertTrue(has_message(at.success, "Story rejected"))
        self.assertEqual(widget(at, key(story_id, "title")).value, "Typed before reject")
        self.assertTrue(has_message(at.warning, "unsaved changes"))
        self.assertFalse(button(at, "Save").disabled)
        self.assertIsNotNone(button(at, "Reopen"))
        self.assertIsNone(button(at, "Approve"))
        self.assertIsNone(button(at, "Reject"))
        self.assertEqual(self.drafts(at)[story_id]["title"], "Typed before reject")

    def test_reopen_keeps_unsaved_edits(self):
        story_id = self.save_story()
        at = self.open_review()
        button(at, "Reject").click().run()
        widget(at, key(story_id, "summary")).set_value("Typed while rejected").run()

        button(at, "Reopen").click().run()

        self.assertEqual(self.stored(story_id)["status"], "draft")
        self.assertEqual(widget(at, key(story_id, "summary")).value, "Typed while rejected")
        self.assertTrue(has_message(at.warning, "unsaved changes"))
        self.assertTrue(button(at, "Approve").disabled)  # unsaved edits still block approval
        self.assertIsNotNone(button(at, "Reject"))
        self.assertIsNone(button(at, "Reopen"))

    def test_unsaved_edits_survive_reject_reopen_and_a_page_switch(self):
        story_id = self.save_story()
        at = self.open_review()
        widget(at, key(story_id, "title")).set_value("Long journey").run()
        button(at, "Reject").click().run()
        go(at, HISTORY)
        go(at, REVIEW)
        self.assertEqual(widget(at, key(story_id, "title")).value, "Long journey")
        button(at, "Reopen").click().run()
        go(at, DASHBOARD)
        go(at, REVIEW)
        self.assertEqual(widget(at, key(story_id, "title")).value, "Long journey")
        self.assertEqual(self.stored(story_id)["status"], "draft")
        self.assertEqual(self.stored(story_id)["title"], "Chintu ka Safar")

    def test_rejected_story_banner_and_buttons(self):
        self.save_story()
        at = self.open_review()
        button(at, "Reject").click().run()
        self.assertTrue(has_message(at.warning, "Rejected: you can still edit it"))
        self.assertEqual(
            sorted(b.label for b in at.button), sorted(["💾 Save Changes", "↩️ Reopen as Draft"])
        )
        for box in list(at.text_input) + list(at.text_area):
            self.assertFalse(box.disabled, box.key)  # rejected stories stay editable

    def test_reject_after_the_story_was_approved_elsewhere_changes_nothing(self):
        story_id = self.save_story()
        at = self.open_review()
        db.transition_story_status(story_id, "draft", "approved")  # another tab/session

        button(at, "Reject").click().run()

        self.assertEqual(self.stored(story_id)["status"], "approved")  # not rejected
        self.assertTrue(has_message(at.warning, "status changed from 'draft' to 'approved'"))
        self.assertIsNone(button(at, "Reject"))
        self.assertIsNone(button(at, "Approve"))

    def test_own_status_changes_are_not_reported_as_surprises(self):
        self.save_story()
        at = self.open_review()
        button(at, "Reject").click().run()
        self.assertFalse(has_message(at.warning, "status changed"))
        button(at, "Reopen").click().run()
        self.assertFalse(has_message(at.warning, "status changed"))
        button(at, "Approve").click().run()
        self.assertFalse(has_message(at.warning, "status changed"))
        at.run()
        self.assertFalse(has_message(at.warning, "status changed"))

    def test_service_still_refuses_a_stale_status_change(self):
        """Second line of defence: a stale reject cannot move an approved story."""
        from core import story_review

        story_id = self.save_story()
        db.transition_story_status(story_id, "draft", "approved")
        with self.assertRaises(story_review.StoryReviewError):
            story_review.reject_story(story_id)
        self.assertEqual(self.stored(story_id)["status"], "approved")


# ---------------------------------------------------------------------------
# Existing pages unchanged, and Gemini never triggered
# ---------------------------------------------------------------------------
class TestExistingPagesAndGemini(PageTestCase):
    def test_every_existing_page_still_renders(self):
        self.save_story()
        at = self.open_app()
        for page in ORIGINAL_PAGES + [REVIEW]:
            with self.subTest(page=page):
                go(at, page)
                self.assertEqual(len(at.exception), 0, [e.value for e in at.exception])

    def test_create_episode_page_does_not_generate_on_load_or_navigation(self):
        self.save_story()
        at = self.open_app()
        go(at, CREATE_EPISODE)
        self.assertTrue(has_message(at.info, "Click the button"))
        go(at, REVIEW)
        go(at, CREATE_EPISODE)
        self.assertNotIn("episode_result", at.session_state)
        for gemini_mock in self.gemini_mocks:
            self.assertFalse(gemini_mock.called)

    def test_review_and_navigation_never_trigger_generation(self):
        story_a = self.save_story("Story A")
        story_b = self.save_story("Story B")
        at = self.open_app()
        for page in ORIGINAL_PAGES + [REVIEW] + ORIGINAL_PAGES:
            go(at, page)
        go(at, REVIEW)
        at.selectbox[0].set_value(story_a).run()
        widget(at, key(story_a, "title")).set_value("Edited").run()
        button(at, "Save").click().run()
        button(at, "Reject").click().run()
        button(at, "Reopen").click().run()
        at.selectbox[0].set_value(story_b).run()
        button(at, "Approve").click().run()
        for page in ORIGINAL_PAGES:
            go(at, page)
        # The patched Gemini functions raise if called; tearDown also checks.
        for gemini_mock in self.gemini_mocks:
            self.assertFalse(gemini_mock.called)
        self.assertEqual(self.stored(story_a)["status"], "draft")
        self.assertEqual(self.stored(story_b)["status"], "approved")

    def test_other_stories_are_never_touched_by_review_actions(self):
        story_a = self.save_story("Story A")
        story_b = self.save_story("Story B")
        db.add_character("Chintu", "Explorer", "Red cap", "Brave")
        untouched = copy.deepcopy(self.stored(story_a))
        characters = db.get_all_characters()

        at = self.open_review()  # Story B is selected
        widget(at, key(story_b, "title")).set_value("B edited").run()
        button(at, "Save").click().run()
        button(at, "Reject").click().run()

        self.assertEqual(self.stored(story_a), untouched)
        self.assertEqual(db.get_all_characters(), characters)
        self.assertEqual(self.stored(story_b)["title"], "B edited")


if __name__ == "__main__":
    unittest.main()
