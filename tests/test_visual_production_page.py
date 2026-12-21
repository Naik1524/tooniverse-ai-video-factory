"""
Page tests for the Visual Production page in app/main.py.

These tests drive the real Streamlit app with Streamlit's built-in AppTest.
Run from the project root:
    python -m unittest tests.test_visual_production_page -v

Every test uses a temporary SQLite database (never your real one), and Gemini
and the Production Manager are blocked: the page must never call them.

Note: AppTest does not run a real browser. The dropdowns were also checked in
a real browser (see the milestone report).
"""

import copy
import unittest
from unittest import mock

from streamlit.testing.v1 import AppTest

from core import scene_manager, story_review, visual_style
from database import db
from tests.test_scene_manager import char, make_custom_story
from tests.test_story_review import CHARACTERS, make_valid_story, words
from tests.test_story_review_page import (
    CHARACTERS_PAGE,
    CREATE_EPISODE,
    CREATE_SHORT,
    DASHBOARD,
    HISTORY,
    REVIEW,
    PageTestCase,
    go,
    has_message,
)

VP = "🎨 Visual Production"
STORY_SELECT = "vp_story_select"
GENERATE_TEXT = "Generate image (coming in a later milestone)"

ELIGIBLE = ("approved", "in_production", "rendered", "published")
EXCLUDED = ("draft", "rejected", "failed")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def select(at: AppTest, widget_key: str):
    for element in at.selectbox:
        if element.key == widget_key:
            return element
    raise AssertionError(f"No selector with key {widget_key!r}.")


def has_select(at: AppTest, widget_key: str) -> bool:
    return any(e.key == widget_key for e in at.selectbox)


def scene_key(story_id: int) -> str:
    return f"vp_scene_{story_id}"


def choose_story(at: AppTest, story_id: int) -> AppTest:
    select(at, STORY_SELECT).set_value(story_id).run()
    return at


def choose_scene(at: AppTest, story_id: int, number: int) -> AppTest:
    select(at, scene_key(story_id)).set_value(number).run()
    return at


def metrics(at: AppTest) -> list:
    return [(m.label, m.value) for m in at.metric]


def metric_values(at: AppTest, label: str) -> list:
    return [value for name, value in metrics(at) if name == label]


def table(at: AppTest):
    return at.dataframe[0].value


def all_text(elements) -> str:
    return "\n".join(str(e.value) for e in elements)


def expander_labels(at: AppTest) -> list:
    return [e.label for e in at.expander]


# ---------------------------------------------------------------------------
# Base class
# ---------------------------------------------------------------------------
class VisualPageTestCase(PageTestCase):
    def seed(self, status: str, title: str = None) -> int:
        story_id = self.save_story(title or f"{status.title()} story")
        if status != "draft":
            self.assertTrue(db.update_story_status(story_id, status))
        return story_id

    def seed_story_dict(self, story: dict, status: str = "approved") -> int:
        story_id = db.save_story(story)
        db.update_story_status(story_id, status)
        return story_id

    def open_vp(self) -> AppTest:
        at = go(self.open_app(), VP)
        self.assertEqual(len(at.exception), 0, [e.value for e in at.exception])
        return at

    def rows(self) -> dict:
        db._ensure_initialized()
        with db._connect() as conn:
            return {r["story_id"]: dict(r) for r in conn.execute("SELECT * FROM stories")}

    def story_with_no_character_scene(self) -> dict:
        return make_custom_story(
            [char("Chintu", look="Small boy with a red cap"), char("Meetu", look="Girl with braids")],
            [
                {"location": "Forest", "description": "Tall trees", "narration": "Chintu chal raha tha."},
                {"location": "Quiet Lake", "description": "A misty lake at dawn", "narration": "Subah ho gayi thi."},
                {"location": "Hill", "description": "A grassy hill", "narration": "Hawa.", "dialogues": [("Meetu", "Hello")]},
            ],
        )


# ---------------------------------------------------------------------------
# Navigation
# ---------------------------------------------------------------------------
class TestNavigation(VisualPageTestCase):
    def test_sidebar_has_visual_production_right_after_story_review(self):
        options = list(self.open_app().sidebar.radio[0].options)
        self.assertIn(VP, options)
        self.assertEqual(options.index(VP), options.index(REVIEW) + 1)
        self.assertEqual(
            options,
            [DASHBOARD, CREATE_EPISODE, REVIEW, VP, CREATE_SHORT, CHARACTERS_PAGE, HISTORY],
        )

    def test_the_page_opens_without_errors_even_with_an_empty_database(self):
        at = self.open_vp()
        self.assertEqual(len(at.exception), 0)
        self.assertTrue(at.header)
        self.assertIn("Visual Production", at.header[0].value)

    def test_every_page_still_opens(self):
        self.seed("approved")
        at = self.open_app()
        for page in (DASHBOARD, CREATE_EPISODE, REVIEW, VP, CREATE_SHORT, CHARACTERS_PAGE, HISTORY):
            with self.subTest(page=page):
                go(at, page)
                self.assertEqual(len(at.exception), 0, [e.value for e in at.exception])

    def test_opening_the_page_never_triggers_generation(self):
        self.seed("approved")
        at = self.open_vp()
        go(at, CREATE_EPISODE)
        go(at, VP)
        # PageTestCase.tearDown asserts that no Gemini mock was called.
        self.assertEqual(len(at.exception), 0)


# ---------------------------------------------------------------------------
# Eligible stories
# ---------------------------------------------------------------------------
class TestEligibleStories(VisualPageTestCase):
    def test_all_four_eligible_statuses_are_selectable(self):
        ids = {status: self.seed(status) for status in ELIGIBLE}
        at = self.open_vp()
        self.assertEqual(set(select(at, STORY_SELECT).options and
                             [int(o.split("#")[1].split(" ")[0]) for o in select(at, STORY_SELECT).options]),
                         set(ids.values()))
        for status, story_id in ids.items():
            with self.subTest(status=status):
                choose_story(at, story_id)
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(select(at, STORY_SELECT).value, story_id)
                self.assertEqual(at.subheader[0].value, f"{status.title()} story")
                self.assertIn(status.replace("_", " ").title(), metric_values(at, "Status"))

    def test_draft_rejected_and_failed_stories_are_not_offered(self):
        excluded = [self.seed(status, f"{status} hidden") for status in EXCLUDED]
        approved = self.seed("approved", "Visible one")
        at = self.open_vp()
        options = list(select(at, STORY_SELECT).options)
        self.assertEqual(len(options), 1)
        self.assertTrue(options[0].startswith(f"Story #{approved} "))
        for story_id in excluded:
            self.assertFalse(any(o.startswith(f"Story #{story_id} ") for o in options))

    def test_no_eligible_story_shows_a_message_and_no_selector(self):
        for status in EXCLUDED:
            self.seed(status)
        at = self.open_vp()
        self.assertTrue(has_message(at.info, "No stories are ready for visual production"))
        self.assertEqual(len(at.selectbox), 0)
        self.assertEqual(len(at.dataframe), 0)
        self.assertEqual(len(at.tabs), 0)

    def test_empty_database_shows_the_same_message(self):
        at = self.open_vp()
        self.assertTrue(has_message(at.info, "No stories are ready for visual production"))

    def test_selector_labels_are_stable_and_have_no_title_or_status(self):
        story_id = self.seed("approved", "Secret Title Words")
        at = self.open_vp()
        label = select(at, STORY_SELECT).options[0]
        self.assertTrue(label.startswith(f"Story #{story_id} · created "), label)
        self.assertNotIn("Secret", label)
        self.assertNotIn("approved", label.lower())

    def test_selector_option_text_never_changes_when_a_story_changes(self):
        story_id = self.seed("approved", "Before")
        other = self.seed("approved", "Other")
        at = self.open_vp()
        before = list(select(at, STORY_SELECT).options)
        db.update_story_status(story_id, "rendered")
        at.run()
        self.assertEqual(list(select(at, STORY_SELECT).options), before)
        db.update_story_status(other, "published")
        at.run()
        self.assertEqual(list(select(at, STORY_SELECT).options), before)

    def test_a_story_that_becomes_ineligible_disappears_and_the_page_recovers(self):
        keep = self.seed("approved", "Keep")
        drop = self.seed("approved", "Drop")  # newest, selected first
        at = self.open_vp()
        self.assertEqual(select(at, STORY_SELECT).value, drop)
        db.update_story_status(drop, "failed")
        at.run()
        self.assertEqual(len(at.exception), 0, [e.value for e in at.exception])
        self.assertEqual(select(at, STORY_SELECT).value, keep)
        self.assertEqual(at.subheader[0].value, "Keep")


# ---------------------------------------------------------------------------
# Story selection and the summary
# ---------------------------------------------------------------------------
class TestStorySelectionAndSummary(VisualPageTestCase):
    def test_newest_story_is_selected_first(self):
        first = self.seed("approved", "First")
        second = self.seed("approved", "Second")
        at = self.open_vp()
        self.assertEqual(select(at, STORY_SELECT).value, second)
        self.assertEqual(at.subheader[0].value, "Second")
        self.assertNotEqual(first, second)

    def test_switching_between_three_stories_always_responds(self):
        ids = [self.seed("approved", title) for title in ("Alpha", "Beta", "Gamma")]
        titles = {ids[0]: "Alpha", ids[1]: "Beta", ids[2]: "Gamma"}
        at = self.open_vp()
        for story_id in (ids[0], ids[1], ids[2], ids[1], ids[0], ids[2], ids[0]):
            with self.subTest(story=story_id):
                choose_story(at, story_id)
                self.assertEqual(select(at, STORY_SELECT).value, story_id)
                self.assertEqual(at.subheader[0].value, titles[story_id])
                self.assertEqual(at.caption[0].value, f"Story #{story_id}")

    def test_summary_shows_the_real_title_scenes_duration_and_words(self):
        story = make_valid_story("Chintu aur Jadui Aam")
        story_id = self.seed_story_dict(story, "approved")
        at = self.open_vp()
        self.assertEqual(at.subheader[0].value, "Chintu aur Jadui Aam")
        self.assertEqual(metric_values(at, "Scenes"), ["9"])
        minutes, seconds = divmod(story["estimated_duration_seconds"], 60)
        self.assertEqual(metric_values(at, "Est. Duration"), [f"{minutes}m {seconds:02d}s"])
        self.assertEqual(metric_values(at, "Spoken Words")[0], str(story["spoken_word_count"]))
        self.assertEqual(metric_values(at, "Status"), ["Approved"])
        self.assertNotIn("Chintu aur", select(at, STORY_SELECT).options[0])
        self.assertIn(str(story_id), at.caption[0].value)

    def test_the_selected_story_is_remembered_after_leaving_the_page(self):
        a = self.seed("approved", "A story")
        self.seed("approved", "B story")
        at = self.open_vp()
        choose_story(at, a)
        go(at, DASHBOARD)
        go(at, VP)
        self.assertEqual(select(at, STORY_SELECT).value, a)
        self.assertEqual(at.subheader[0].value, "A story")

    def test_the_default_story_is_remembered_even_if_a_newer_story_appears(self):
        first = self.seed("approved", "First shown")
        at = self.open_vp()
        self.assertEqual(select(at, STORY_SELECT).value, first)
        go(at, DASHBOARD)
        newer = self.seed("approved", "Newer story")  # becomes the newest eligible story
        go(at, VP)
        self.assertEqual(select(at, STORY_SELECT).value, first)
        self.assertEqual(at.subheader[0].value, "First shown")
        self.assertIn(newer, [int(o.split("#")[1].split(" ")[0]) for o in select(at, STORY_SELECT).options])

    def test_a_story_with_a_broken_breakdown_shows_an_error_not_a_crash(self):
        self.seed("approved", "Fine story")
        with mock.patch.object(
            scene_manager, "build_scene_breakdown",
            side_effect=scene_manager.SceneBreakdownError("The story has no scenes."),
        ):
            at = self.open_vp()
        self.assertEqual(len(at.exception), 0)
        self.assertTrue(has_message(at.error, "The story has no scenes."))
        self.assertEqual(len(at.tabs), 0)

    def test_a_story_that_is_no_longer_approved_shows_a_warning(self):
        self.seed("approved", "Fine story")
        with mock.patch.object(
            scene_manager, "build_scene_breakdown",
            side_effect=scene_manager.StoryNotApprovedError("Story 1 is 'draft'."),
        ):
            at = self.open_vp()
        self.assertEqual(len(at.exception), 0)
        self.assertTrue(has_message(at.warning, "can no longer enter production"))

    def test_a_tiny_legacy_story_does_not_crash_the_page(self):
        story_id = self.save_legacy_invalid()
        db.update_story_status(story_id, "approved")
        at = self.open_vp()
        self.assertEqual(len(at.exception), 0, [e.value for e in at.exception])
        self.assertEqual(metric_values(at, "Scenes"), ["1"])


# ---------------------------------------------------------------------------
# Scene table
# ---------------------------------------------------------------------------
class TestSceneTable(VisualPageTestCase):
    def test_table_has_one_row_per_scene_with_all_columns(self):
        story = make_valid_story()
        self.seed_story_dict(story)
        at = self.open_vp()
        df = table(at)
        self.assertEqual(list(df.columns), ["Scene", "Location", "Duration", "Characters", "Prompts", "Image"])
        self.assertEqual(len(df), 9)
        self.assertEqual(list(df["Scene"]), list(range(1, 10)))
        self.assertEqual(list(df["Location"]), [f"Location {n}" for n in range(1, 10)])
        durations = [int(d.rstrip("s")) for d in df["Duration"]]
        self.assertEqual(sum(durations), story["estimated_duration_seconds"])
        self.assertEqual(set(df["Characters"]), {"Chintu, Meetu, Bholu"})
        self.assertEqual(set(df["Prompts"]), {"Ready"})
        self.assertEqual(set(df["Image"]), {"Not generated"})

    def test_scene_status_is_clear_for_a_scene_without_characters(self):
        self.seed_story_dict(self.story_with_no_character_scene())
        df = table(self.open_vp())
        self.assertEqual(list(df["Characters"]), ["Chintu", "-", "Meetu"])
        self.assertEqual(
            list(df["Prompts"]), ["Ready", "Ready (no character identified)", "Ready"]
        )

    def test_table_changes_when_the_story_changes(self):
        a = self.seed_story_dict(make_valid_story("Nine"))
        b = self.seed_story_dict(self.story_with_no_character_scene())
        at = self.open_vp()
        self.assertEqual(len(table(at)), 3)  # newest story (b)
        choose_story(at, a)
        self.assertEqual(len(table(at)), 9)
        choose_story(at, b)
        self.assertEqual(len(table(at)), 3)


# ---------------------------------------------------------------------------
# Scene selection
# ---------------------------------------------------------------------------
class TestSceneSelection(VisualPageTestCase):
    def setUp(self):
        super().setUp()
        self.a = self.seed_story_dict(make_valid_story("Story A"))
        self.b = self.seed_story_dict(make_valid_story("Story B"))
        self.at = self.open_vp()  # story B selected

    def code_text(self, at=None):
        return all_text((at or self.at).code)

    def test_first_scene_is_selected_by_default(self):
        self.assertEqual(select(self.at, scene_key(self.b)).value, 1)
        self.assertIn("Scene 1", all_text(self.at.markdown))
        self.assertIn("Location: Location 1.", self.code_text())

    def test_scene_selector_labels_are_stable(self):
        options = list(select(self.at, scene_key(self.b)).options)
        self.assertEqual(options, [f"Scene {n} · Location {n}" for n in range(1, 10)])

    def test_switching_scenes_updates_every_part_of_the_detail(self):
        for number in (5, 2, 9, 1, 7):
            with self.subTest(scene=number):
                choose_scene(self.at, self.b, number)
                self.assertEqual(len(self.at.exception), 0)
                self.assertEqual(select(self.at, scene_key(self.b)).value, number)
                self.assertIn(f"#### Scene {number}", all_text(self.at.markdown))
                self.assertIn(f"Location: Location {number}", [c.value for c in self.at.caption])
                for prompt in (c.value for c in self.at.code):
                    self.assertIn(f"Location: Location {number}.", prompt)
                    self.assertIn(f"Visual description for scene {number}", prompt)
                self.assertIn(f"s{number}nw0", all_text(self.at.markdown))  # narration

    def test_scene_detail_metrics_match_the_breakdown(self):
        choose_scene(self.at, self.b, 4)
        record = scene_manager.build_scene_breakdown(self.b)["scenes"][3]
        self.assertEqual(metric_values(self.at, "Duration"), [f"{record['estimated_duration_seconds']}s"])
        self.assertEqual(metric_values(self.at, "Prompts"), ["Ready"])
        self.assertEqual(metric_values(self.at, "Image"), ["Not generated"])
        self.assertEqual(metric_values(self.at, "Spoken Words")[1], str(record["spoken_word_count"]))

    def test_each_story_remembers_its_own_scene(self):
        choose_scene(self.at, self.b, 6)
        choose_story(self.at, self.a)
        self.assertEqual(select(self.at, scene_key(self.a)).value, 1)  # A never changed
        choose_scene(self.at, self.a, 3)
        choose_story(self.at, self.b)
        self.assertEqual(select(self.at, scene_key(self.b)).value, 6)
        choose_story(self.at, self.a)
        self.assertEqual(select(self.at, scene_key(self.a)).value, 3)

    def test_the_scene_is_remembered_after_leaving_the_page(self):
        choose_scene(self.at, self.b, 8)
        go(self.at, DASHBOARD)
        go(self.at, VP)
        self.assertEqual(select(self.at, scene_key(self.b)).value, 8)
        self.assertIn("#### Scene 8", all_text(self.at.markdown))

    def test_narration_and_dialogue_are_shown_for_the_selected_scene(self):
        choose_scene(self.at, self.b, 2)
        text = all_text(self.at.markdown)
        self.assertIn("s2nw0", text)
        self.assertIn("**Chintu:** s2d0w0", text)
        self.assertIn("🗣️ Narration and dialogue", expander_labels(self.at))

    def test_original_scene_description_is_shown(self):
        choose_scene(self.at, self.b, 3)
        self.assertIn("Visual description for scene 3", all_text(self.at.markdown))

    def test_selecting_scenes_in_a_three_story_setup_stays_independent(self):
        c = self.seed_story_dict(make_valid_story("Story C"))
        at = self.open_vp()
        choose_scene(at, c, 4)
        choose_story(at, self.a)
        choose_scene(at, self.a, 7)
        choose_story(at, self.b)
        self.assertEqual(select(at, scene_key(self.b)).value, 1)
        choose_story(at, c)
        self.assertEqual(select(at, scene_key(c)).value, 4)
        choose_story(at, self.a)
        self.assertEqual(select(at, scene_key(self.a)).value, 7)


# ---------------------------------------------------------------------------
# Prompt tabs
# ---------------------------------------------------------------------------
class TestPromptTabs(VisualPageTestCase):
    def setUp(self):
        super().setUp()
        self.story_id = self.seed_story_dict(make_valid_story("Tabs story"))
        self.at = self.open_vp()
        self.breakdown = scene_manager.build_scene_breakdown(self.story_id)

    def test_there_are_two_tabs_with_clear_names(self):
        self.assertEqual([t.label for t in self.at.tabs], ["Landscape 16:9", "Vertical 9:16"])

    def test_each_tab_shows_its_own_prompt_exactly_as_the_engine_builds_it(self):
        scene = self.breakdown["scenes"][0]
        prompts = [c.value for c in self.at.code]
        self.assertEqual(prompts, [scene["landscape_prompt"], scene["vertical_prompt"]])
        self.assertEqual(self.at.tabs[0].code[0].value, scene["landscape_prompt"])
        self.assertEqual(self.at.tabs[1].code[0].value, scene["vertical_prompt"])

    def test_the_prompts_are_for_different_formats(self):
        landscape, vertical = (c.value for c in self.at.code)
        self.assertIn("16:9", landscape)
        self.assertNotIn("9:16", landscape)
        self.assertIn("9:16", vertical)
        self.assertNotIn("16:9", vertical)
        self.assertIn(visual_style.LANDSCAPE.composition, landscape)
        self.assertIn(visual_style.VERTICAL.composition, vertical)
        self.assertNotEqual(landscape, vertical)

    def test_the_prompts_contain_the_central_style_and_full_character_descriptions(self):
        for prompt in (c.value for c in self.at.code):
            self.assertIn(visual_style.GLOBAL_STYLE, prompt)
            for character in CHARACTERS:
                self.assertIn(character["visual_description"], prompt)

    def test_prompts_follow_the_selected_scene_in_both_tabs(self):
        choose_scene(self.at, self.story_id, 6)
        scene = self.breakdown["scenes"][5]
        self.assertEqual(self.at.tabs[0].code[0].value, scene["landscape_prompt"])
        self.assertEqual(self.at.tabs[1].code[0].value, scene["vertical_prompt"])

    def test_each_tab_explains_its_use(self):
        captions = [c.value for c in self.at.caption]
        self.assertIn("For long-form episodes (1920x1080).", captions)
        self.assertIn("For YouTube Shorts (1080x1920).", captions)


# ---------------------------------------------------------------------------
# Characters and warnings
# ---------------------------------------------------------------------------
class TestCharactersAndWarnings(VisualPageTestCase):
    def setUp(self):
        super().setUp()
        self.story_id = self.seed_story_dict(self.story_with_no_character_scene())
        self.at = self.open_vp()

    def test_a_scene_with_characters_lists_them_with_details(self):
        labels = expander_labels(self.at)
        self.assertIn("🧸 Chintu - Hero", labels)
        text = all_text(self.at.markdown)
        self.assertIn("**Visual description:** Small boy with a red cap", text)
        self.assertIn("**Personality:** Cheerful", text)
        self.assertIn("Detected from: narration", [c.value for c in self.at.caption])
        self.assertFalse(has_message(self.at.info, "No character was identified"))

    def test_speakers_are_reported_as_such(self):
        choose_scene(self.at, self.story_id, 3)
        self.assertIn("🧸 Meetu - Hero", expander_labels(self.at))
        self.assertIn("Detected from: speaker", [c.value for c in self.at.caption])

    def test_a_scene_without_characters_says_so_and_warns(self):
        choose_scene(self.at, self.story_id, 2)
        self.assertTrue(has_message(self.at.info, "No character was identified in this scene"))
        self.assertTrue(has_message(self.at.warning, "Scene 2: no character was identified"))
        self.assertFalse(any(label.startswith("🧸") for label in expander_labels(self.at)))
        for prompt in (c.value for c in self.at.code):
            self.assertIn(visual_style.NO_CHARACTERS_RULE, prompt)
            self.assertNotIn("Small boy with a red cap", prompt)

    def test_the_story_warnings_are_listed_with_a_count(self):
        self.assertIn("⚠️ Warnings (1)", expander_labels(self.at))
        self.assertIn("Scene 2: no character was identified", all_text(self.at.markdown))

    def test_scenes_with_characters_show_no_scene_warning(self):
        self.assertEqual(len(self.at.warning), 0)  # scene 1 has no warning
        choose_scene(self.at, self.story_id, 3)
        self.assertEqual(len(self.at.warning), 0)

    def test_a_clean_story_has_no_warnings_section(self):
        clean = self.seed_story_dict(make_valid_story("Clean story"))
        self.at.run()  # reload the story list so the new story is offered
        choose_story(self.at, clean)
        self.assertFalse(any("Warnings" in label for label in expander_labels(self.at)))

    def test_unknown_speakers_are_never_invented(self):
        story = self.story_with_no_character_scene()
        story["scenes"][0]["dialogues"] = [{"character": "Golu", "line": "Kaw kaw"}]
        golu = self.seed_story_dict(story)
        self.at.run()  # reload the story list so the new story is offered
        choose_story(self.at, golu)
        self.assertFalse(any("Golu" in label for label in expander_labels(self.at)))
        self.assertIn("Unknown speaker 'Golu'", all_text(self.at.markdown) + all_text(self.at.warning))


# ---------------------------------------------------------------------------
# Image preview placeholders and the disabled button
# ---------------------------------------------------------------------------
class TestPlaceholdersAndButton(VisualPageTestCase):
    def setUp(self):
        super().setUp()
        self.story_id = self.seed_story_dict(make_valid_story("Preview story"))
        self.at = self.open_vp()

    def placeholders(self):
        return [m.value for m in self.at.markdown if "Image preview" in str(m.value)]

    def test_both_preview_areas_are_present_with_the_right_shape(self):
        landscape, vertical = self.placeholders()
        self.assertIn("Image preview (16:9)", landscape)
        self.assertIn("aspect-ratio:16 / 9", landscape)
        self.assertIn("Image preview (9:16)", vertical)
        self.assertIn("aspect-ratio:9 / 16", vertical)
        for html in (landscape, vertical):
            self.assertIn("No image has been generated yet.", html)

    def test_no_real_image_is_shown(self):
        self.assertEqual(len(self.at.get("imgs")), 0)
        for html in self.placeholders():
            self.assertNotIn("<img", html)

    def test_the_generate_button_is_disabled_in_both_tabs(self):
        buttons = [b for b in self.at.button if GENERATE_TEXT in b.label]
        self.assertEqual(len(buttons), 2)
        for b in buttons:
            self.assertTrue(b.disabled)

    def test_there_is_no_enabled_button_on_the_page(self):
        self.assertEqual([b.label for b in self.at.button if not b.disabled], [])

    def test_the_page_says_nothing_is_saved_and_no_images_are_made(self):
        self.assertIn(
            "No images are generated in this version. Nothing on this page is saved.",
            [c.value for c in self.at.caption],
        )

    def test_the_placeholders_remain_when_scene_or_story_changes(self):
        choose_scene(self.at, self.story_id, 5)
        self.assertEqual(len(self.placeholders()), 2)
        other = self.seed_story_dict(make_valid_story("Other"))
        self.at.run()  # reload the story list so the new story is offered
        choose_story(self.at, other)
        self.assertEqual(len(self.placeholders()), 2)


# ---------------------------------------------------------------------------
# Read-only, no AI
# ---------------------------------------------------------------------------
class TestReadOnlyAndNoAi(VisualPageTestCase):
    WRITE_FUNCTIONS = (
        "save_story", "update_story_status", "update_story_content",
        "transition_story_status", "add_character", "update_character", "delete_character",
    )

    def test_a_full_session_writes_nothing_to_the_database(self):
        ids = [self.seed(status, f"S {status}") for status in (*ELIGIBLE, *EXCLUDED)]
        before = copy.deepcopy(self.rows())
        patchers = [
            mock.patch.object(db, name, side_effect=AssertionError(f"db.{name} must not be called"))
            for name in self.WRITE_FUNCTIONS
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

        at = self.open_vp()
        for story_id in [i for i in ids if self.rows()[i]["status"] in ELIGIBLE]:
            choose_story(at, story_id)
            for number in (1, 5, 9):
                choose_scene(at, story_id, number)
        go(at, DASHBOARD)
        go(at, VP)
        self.assertEqual(len(at.exception), 0, [e.value for e in at.exception])
        self.assertEqual(self.rows(), before)

    def test_no_ai_network_or_image_work_happens(self):
        self.seed("approved")
        # Outgoing connections and name lookups are blocked (not socket.socket
        # itself, which Streamlit's test runner needs for its own event loop).
        with mock.patch("socket.create_connection", side_effect=AssertionError("network not expected")), \
                mock.patch("socket.getaddrinfo", side_effect=AssertionError("network not expected")):
            at = self.open_vp()
            choose_scene(at, select(at, STORY_SELECT).value, 3)
        self.assertEqual(len(at.exception), 0, [e.value for e in at.exception])
        # PageTestCase.tearDown also asserts that no Gemini mock was called.


# ---------------------------------------------------------------------------
# Story Review is unchanged
# ---------------------------------------------------------------------------
class TestStoryReviewUnchanged(VisualPageTestCase):
    def test_story_review_still_lists_every_story_including_drafts(self):
        for status in (*ELIGIBLE, *EXCLUDED):
            self.seed(status, f"R {status}")
        at = go(self.open_vp(), REVIEW)
        self.assertEqual(len(at.exception), 0)
        self.assertEqual(len(at.selectbox[0].options), len(ELIGIBLE) + len(EXCLUDED))
        self.assertEqual(len(at.dataframe[0].value), len(ELIGIBLE) + len(EXCLUDED))

    def test_story_review_editing_works_after_visiting_visual_production(self):
        story_id = self.seed("draft", "Editable")
        self.seed("approved", "Done")
        at = self.open_vp()
        go(at, REVIEW)
        at.selectbox[0].set_value(story_id).run()
        title = next(t for t in at.text_input if t.key == f"rv_{story_id}_0_title")
        title.set_value("Edited in review").run()
        self.assertTrue(has_message(at.warning, "You have unsaved changes"))
        self.assertEqual(db.get_story_by_id(story_id)["title"], "Editable")  # not saved yet

    def test_approving_in_story_review_makes_the_story_appear_here(self):
        story_id = self.seed("draft", "Waiting")
        at = self.open_vp()
        self.assertTrue(has_message(at.info, "No stories are ready"))
        story_review.approve_story(story_id, story_review.load_story(story_id))
        go(at, REVIEW)
        go(at, VP)
        self.assertEqual(select(at, STORY_SELECT).value, story_id)
        self.assertEqual(at.subheader[0].value, "Waiting")
        self.assertEqual(metric_values(at, "Status"), ["Approved"])

    def test_approved_stories_stay_locked_in_story_review(self):
        story_id = self.seed("draft", "To lock")
        story_review.approve_story(story_id, story_review.load_story(story_id))
        at = go(go(self.open_app(), VP), REVIEW)
        self.assertTrue(has_message(at.success, "Approved: ready for visual production. The content is locked."))
        title = next(t for t in at.text_input if t.key.endswith("_title"))
        self.assertTrue(title.disabled)

    def test_the_review_page_keeps_its_own_widget_keys(self):
        self.seed("draft", "Review keys")
        at = self.open_vp()
        keys = {w.key for w in list(at.selectbox) + list(at.button)}
        self.assertFalse(any(k.startswith("rv_") or k.startswith("review_") for k in keys if k))
        review = go(at, REVIEW)
        self.assertIn("review_story_select", {w.key for w in review.selectbox})


if __name__ == "__main__":
    unittest.main()
