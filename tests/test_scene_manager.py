"""
Tests for core/scene_manager.py and core/visual_style.py.

Run from the project root:
    python -m unittest tests.test_scene_manager -v

Every test uses a temporary SQLite database (never your real one) and Gemini is
blocked, so no AI call and no image generation can happen.
"""

import contextlib
import copy
import io
import json
import unittest
from unittest import mock

from core import scene_manager, story_agent, visual_style
from database import db
from tests.test_story_review import CHARACTERS, ReviewTestCase, make_valid_story, words

APPROVED = "approved"


def make_custom_story(characters, scene_texts, pad_to_words=620):
    """
    Build a story dict (not saved) with the given characters and scenes.

    scene_texts: list of dicts with optional keys location, description,
    narration, dialogues ([(speaker, line), ...]). Filler words are added to the
    last scene's narration so the story has about `pad_to_words` spoken words.
    The dict is NOT run through the Story Agent validator, so tests can also
    build shapes that a real story would never have.
    """
    scenes = []
    for number, spec in enumerate(scene_texts, start=1):
        scenes.append(
            {
                "scene_number": number,
                "location": spec.get("location", f"Place {number}"),
                "description": spec.get("description", f"Plain view {number}"),
                "narration": spec.get("narration", "Ek chhota sa narration."),
                "dialogues": [{"character": c, "line": l} for c, l in spec.get("dialogues", [])],
            }
        )
    spoken = sum(
        len(s["narration"].split()) + sum(len(d["line"].split()) for d in s["dialogues"])
        for s in scenes
    )
    if spoken < pad_to_words:
        scenes[-1]["narration"] += " " + words(pad_to_words - spoken, "pad")
    story = {
        "title": "Custom",
        "topic": "t",
        "genre": "Adventure",
        "moral": "m",
        "summary": "s",
        "characters": characters,
        "scenes": scenes,
    }
    total = story_agent._count_spoken_words(scenes)
    story["spoken_word_count"] = total
    story["estimated_duration_seconds"] = round(total / story_agent.WORDS_PER_SECOND)
    return story


def char(name, look=None, role="Hero", personality="Cheerful"):
    return {
        "name": name,
        "role": role,
        "visual_description": look or f"{name} looks: unique outfit for {name}",
        "personality": personality,
    }


# ---------------------------------------------------------------------------
# Approval gate and loading
# ---------------------------------------------------------------------------
class TestApprovalGate(ReviewTestCase):
    def approved_id(self, title="Chintu ka Safar"):
        story_id = self.save_valid(title)
        db.update_story_status(story_id, APPROVED)
        return story_id

    def test_approved_story_gives_a_breakdown(self):
        story_id = self.approved_id()
        result = scene_manager.build_scene_breakdown(story_id)
        self.assertEqual(result["story_id"], story_id)
        self.assertEqual(result["status"], APPROVED)
        self.assertEqual(result["scene_count"], 9)
        self.assertEqual(len(result["scenes"]), 9)

    def test_draft_story_is_refused(self):
        story_id = self.save_valid()
        with self.assertRaises(scene_manager.StoryNotApprovedError) as ctx:
            scene_manager.build_scene_breakdown(story_id)
        self.assertIn("draft", str(ctx.exception))
        self.assertIsInstance(ctx.exception.__cause__, db.StoryNotApprovedError)

    def test_rejected_and_failed_stories_are_refused(self):
        for status in ("rejected", "failed"):
            with self.subTest(status=status):
                story_id = self.save_valid()
                db.update_story_status(story_id, status)
                with self.assertRaises(scene_manager.StoryNotApprovedError):
                    scene_manager.build_scene_breakdown(story_id)

    def test_later_production_statuses_are_allowed(self):
        for status in ("in_production", "rendered", "published"):
            with self.subTest(status=status):
                story_id = self.save_valid()
                db.update_story_status(story_id, status)
                self.assertEqual(
                    scene_manager.build_scene_breakdown(story_id)["status"], status
                )

    def test_not_approved_error_is_a_scene_breakdown_error(self):
        self.assertTrue(
            issubclass(scene_manager.StoryNotApprovedError, scene_manager.SceneBreakdownError)
        )

    def test_missing_story(self):
        with self.assertRaises(scene_manager.SceneBreakdownError) as ctx:
            scene_manager.build_scene_breakdown(999)
        self.assertIn("does not exist", str(ctx.exception))

    def test_invalid_story_ids(self):
        for bad in (0, -1, None, "1", 1.5, True, [1]):
            with self.subTest(bad=bad):
                with self.assertRaises(scene_manager.SceneBreakdownError):
                    scene_manager.build_scene_breakdown(bad)

    def test_uses_the_existing_approval_gate(self):
        story_id = self.approved_id()
        with mock.patch.object(db, "get_approved_story", wraps=db.get_approved_story) as gate, \
                mock.patch.object(db, "get_story_by_id", wraps=db.get_story_by_id) as plain:
            scene_manager.build_scene_breakdown(story_id)
        gate.assert_called_once_with(story_id)
        # get_approved_story itself calls get_story_by_id once; nothing else may.
        self.assertEqual(plain.call_count, 1)

    def test_database_errors_become_scene_breakdown_errors(self):
        with mock.patch.object(db, "get_approved_story", side_effect=db.DatabaseError("boom")):
            with self.assertRaises(scene_manager.SceneBreakdownError) as ctx:
                scene_manager.build_scene_breakdown(1)
        self.assertIn("boom", str(ctx.exception))
        with mock.patch.object(db, "get_approved_story", side_effect=RuntimeError("odd")):
            with self.assertRaises(scene_manager.SceneBreakdownError):
                scene_manager.build_scene_breakdown(1)

    def test_legacy_story_without_real_scenes_is_reported_cleanly(self):
        story_id = self.save_legacy_invalid()
        db.update_story_status(story_id, APPROVED)
        # One tiny scene and a bare character: it still breaks down without crashing.
        result = scene_manager.build_scene_breakdown(story_id)
        self.assertEqual(result["scene_count"], 1)

    def test_nothing_is_written_to_the_database(self):
        story_id = self.approved_id()
        before = self.raw_row(story_id)
        scene_manager.build_scene_breakdown(story_id)
        scene_manager.build_scene_breakdown(story_id)
        self.assertEqual(self.raw_row(story_id), before)

    def test_results_are_independent_copies(self):
        story_id = self.approved_id()
        first = scene_manager.build_scene_breakdown(story_id)
        first["scenes"][0]["narration"] = "CHANGED"
        first["scenes"][0]["dialogues"].clear()
        second = scene_manager.build_scene_breakdown(story_id)
        self.assertNotEqual(second["scenes"][0]["narration"], "CHANGED")
        self.assertTrue(second["scenes"][0]["dialogues"])

    def test_same_input_gives_the_same_output(self):
        story_id = self.approved_id()
        self.assertEqual(
            scene_manager.build_scene_breakdown(story_id),
            scene_manager.build_scene_breakdown(story_id),
        )


# ---------------------------------------------------------------------------
# Scene records keep the original content
# ---------------------------------------------------------------------------
class TestSceneRecords(ReviewTestCase):
    def setUp(self):
        super().setUp()
        self.story = make_valid_story()
        self.result = scene_manager.breakdown_story(self.story)

    def test_every_record_has_all_fields(self):
        expected = {
            "scene_number", "location", "description", "narration", "dialogues",
            "speakers", "characters_present", "has_characters", "spoken_word_count",
            "estimated_duration_seconds", "landscape_prompt", "vertical_prompt",
        }
        for record in self.result["scenes"]:
            self.assertEqual(set(record), expected)

    def test_original_content_is_copied_unchanged(self):
        for original, record in zip(self.story["scenes"], self.result["scenes"]):
            self.assertEqual(record["scene_number"], original["scene_number"])
            self.assertEqual(record["location"], original["location"])
            self.assertEqual(record["description"], original["description"])
            self.assertEqual(record["narration"], original["narration"])
            self.assertEqual(record["dialogues"], original["dialogues"])

    def test_scene_numbers_are_in_order(self):
        self.assertEqual([r["scene_number"] for r in self.result["scenes"]], list(range(1, 10)))

    def test_the_story_is_not_modified(self):
        story = copy.deepcopy(self.story)
        snapshot = copy.deepcopy(story)
        scene_manager.breakdown_story(story)
        self.assertEqual(story, snapshot)

    def test_story_level_fields(self):
        self.assertEqual(self.result["title"], self.story["title"])
        self.assertEqual(self.result["total_spoken_words"], self.story["spoken_word_count"])
        self.assertEqual([c["name"] for c in self.result["characters"]], [c["name"] for c in CHARACTERS])

    def test_bad_story_shapes_are_reported(self):
        good = make_valid_story()
        cases = {
            "not a dict": "text",
            "no scenes": {**good, "scenes": []},
            "scenes not a list": {**good, "scenes": "x"},
            "scene not a dict": {**good, "scenes": ["x"]},
            "characters not a list": {**good, "characters": "x"},
            "character without name": {**good, "characters": [{"role": "r"}]},
            "duplicate character": {**good, "characters": [char("A"), char("a")]},
        }
        for label, bad in cases.items():
            with self.subTest(label):
                with self.assertRaises(scene_manager.SceneBreakdownError):
                    scene_manager.breakdown_story(bad)


# ---------------------------------------------------------------------------
# Character detection
# ---------------------------------------------------------------------------
class TestCharacterDetection(unittest.TestCase):
    def names(self, scene, characters):
        found = scene_manager.detect_characters(scene, characters)
        return [c["name"] for c in found["present"]]

    def test_dialogue_speakers_are_detected(self):
        scene = {"dialogues": [{"character": "Meetu", "line": "Hi"}, {"character": "Chintu", "line": "Hello"}]}
        found = scene_manager.detect_characters(scene, [char("Chintu"), char("Meetu"), char("Bholu")])
        # Listed in the order the story defines its characters.
        self.assertEqual([c["name"] for c in found["present"]], ["Chintu", "Meetu"])
        # Speakers are listed in order of their first line.
        self.assertEqual(found["speakers"], ["Meetu", "Chintu"])
        self.assertEqual(found["present"][0]["sources"], ["speaker"])

    def test_names_in_the_description_and_narration_are_detected(self):
        characters = [char("Chintu"), char("Meetu"), char("Bholu")]
        scene = {"description": "Chintu climbs a tree.", "narration": "Neeche Bholu so raha tha."}
        found = scene_manager.detect_characters(scene, characters)
        by_name = {c["name"]: c["sources"] for c in found["present"]}
        self.assertEqual(by_name, {"Chintu": ["description"], "Bholu": ["narration"]})

    def test_a_character_found_in_several_places_appears_once(self):
        scene = {
            "description": "Chintu smiles",
            "narration": "Chintu hansa",
            "dialogues": [{"character": "Chintu", "line": "Ha ha"}],
        }
        found = scene_manager.detect_characters(scene, [char("Chintu"), char("Meetu")])
        self.assertEqual(len(found["present"]), 1)
        self.assertEqual(found["present"][0]["sources"], ["speaker", "description", "narration"])

    def test_partial_names_do_not_match(self):
        characters = [char("Chin"), char("Raja"), char("Tu")]
        scene = {
            "description": "Chintu goes to Rajasthan with Rajat and Tulsi.",
            "narration": "Outstanding! Raja-ji nahi, Rajas.",
        }
        self.assertEqual(self.names(scene, characters), ["Raja"])  # only 'Raja-ji' (hyphen ends the word)

    def test_partial_names_do_not_match_when_nothing_else_is_there(self):
        scene = {"description": "Chintu and Rajasthan and Tulsi", "narration": ""}
        self.assertEqual(self.names(scene, [char("Chin"), char("Raja"), char("Tu")]), [])

    def test_whole_names_next_to_punctuation_match(self):
        scene = {"description": "Meetu, Chintu's friend (Bholu) waves. 'Meetu!'"}
        self.assertEqual(
            self.names(scene, [char("Chintu"), char("Meetu"), char("Bholu")]),
            ["Chintu", "Meetu", "Bholu"],
        )

    def test_matching_ignores_capital_letters(self):
        scene = {"description": "CHINTU and meetu sit together"}
        self.assertEqual(self.names(scene, [char("Chintu"), char("Meetu")]), ["Chintu", "Meetu"])

    def test_the_speaker_name_is_matched_ignoring_capitals_and_spaces(self):
        scene = {"dialogues": [{"character": "  chintu ", "line": "Hi"}]}
        found = scene_manager.detect_characters(scene, [char("Chintu")])
        self.assertEqual([c["name"] for c in found["present"]], ["Chintu"])
        self.assertEqual(found["speakers"], ["Chintu"])

    def test_a_longer_name_wins_over_a_name_inside_it(self):
        characters = [char("Raja"), char("Raja Bhai")]
        self.assertEqual(self.names({"description": "Raja Bhai arrives"}, characters), ["Raja Bhai"])
        # Both are found when both really appear.
        self.assertEqual(
            self.names({"description": "Raja stands near Raja Bhai"}, characters),
            ["Raja", "Raja Bhai"],
        )

    def test_names_with_special_characters_are_matched_literally(self):
        characters = [char("Dr. Neel (Jr)"), char("A+B")]
        scene = {"description": "Dr. Neel (Jr) met A+B today. Dr Neel Jr not matched."}
        self.assertEqual(self.names(scene, characters), ["Dr. Neel (Jr)", "A+B"])

    def test_hindi_script_names_are_matched(self):
        scene = {"narration": "चिंटू ने मीतू को देखा।"}
        self.assertEqual(self.names(scene, [char("चिंटू"), char("मीतू"), char("भोलू")]), ["चिंटू", "मीतू"])
        self.assertEqual(self.names({"narration": "चिंटूकी"}, [char("चिंटू")]), [])

    def test_unknown_names_are_never_invented(self):
        characters = [char("Chintu"), char("Meetu")]
        scene = {
            "description": "Golu the crow watches Chintu",
            "dialogues": [{"character": "Golu", "line": "Kaw kaw"}],
        }
        found = scene_manager.detect_characters(scene, characters)
        self.assertEqual([c["name"] for c in found["present"]], ["Chintu"])
        self.assertEqual(found["speakers"], [])
        self.assertTrue(any("Golu" in w for w in found["warnings"]))

    def test_the_location_is_not_used_for_detection(self):
        scene = {"location": "Chintu's house", "description": "A quiet room", "narration": "Shaanti."}
        self.assertEqual(self.names(scene, [char("Chintu")]), [])

    def test_character_details_are_complete(self):
        c = char("Chintu", look="Small boy, red cap", role="Explorer", personality="Brave")
        found = scene_manager.detect_characters({"description": "Chintu"}, [c])
        self.assertEqual(
            {k: found["present"][0][k] for k in ("name", "role", "visual_description", "personality")},
            {"name": "Chintu", "role": "Explorer", "visual_description": "Small boy, red cap", "personality": "Brave"},
        )

    def test_malformed_dialogue_entries_are_skipped(self):
        scene = {"dialogues": ["text", None, {"character": "Chintu", "line": "Hi"}, {"line": "No speaker"}]}
        found = scene_manager.detect_characters(scene, [char("Chintu")])
        self.assertEqual([c["name"] for c in found["present"]], ["Chintu"])


class TestScenesWithAndWithoutCharacters(unittest.TestCase):
    def setUp(self):
        self.characters = [char("Chintu"), char("Meetu")]

    def breakdown(self, scene_texts):
        return scene_manager.breakdown_story(make_custom_story(self.characters, scene_texts))

    def test_narration_only_scene_with_a_mention(self):
        result = self.breakdown([{"narration": "Chintu akela jungle mein chal raha tha."}])
        scene = result["scenes"][0]
        self.assertEqual(scene["dialogues"], [])
        self.assertEqual(scene["speakers"], [])
        self.assertEqual([c["name"] for c in scene["characters_present"]], ["Chintu"])
        self.assertTrue(scene["has_characters"])

    def test_narration_only_scene_without_any_name(self):
        result = self.breakdown([{"narration": "Subah ho gayi thi."}])
        scene = result["scenes"][0]
        self.assertEqual(scene["characters_present"], [])
        self.assertFalse(scene["has_characters"])
        self.assertEqual(scene["speakers"], [])

    def test_scene_without_characters_warns_and_has_an_environment_only_prompt(self):
        result = self.breakdown([{"description": "A quiet misty lake at dawn"}, {"narration": "Chintu aaya."}])
        self.assertTrue(any("Scene 1" in w and "no character" in w for w in result["warnings"]))
        self.assertFalse(any("Scene 2" in w and "no character" in w for w in result["warnings"]))
        for key in ("landscape_prompt", "vertical_prompt"):
            prompt = result["scenes"][0][key]
            self.assertIn(visual_style.NO_CHARACTERS_RULE, prompt)
            self.assertNotIn(visual_style.CHARACTER_CONSISTENCY_RULE, prompt)
            self.assertNotIn("Chintu", prompt)
            self.assertIn("A quiet misty lake at dawn", prompt)

    def test_scene_without_characters_still_gets_a_duration(self):
        result = self.breakdown([{"narration": "Subah ho gayi thi."}, {"narration": "Chintu aaya."}])
        self.assertGreater(result["scenes"][0]["estimated_duration_seconds"], 0)

    def test_unknown_speaker_creates_a_warning_with_the_scene_number(self):
        result = self.breakdown([
            {"narration": "x"},
            {"dialogues": [("Golu", "Kaw")]},
        ])
        self.assertTrue(any(w.startswith("Scene 2:") and "Golu" in w for w in result["warnings"]))
        self.assertEqual(result["scenes"][1]["characters_present"], [])
        # The line itself is kept in the record, unchanged.
        self.assertEqual(result["scenes"][1]["dialogues"], [{"character": "Golu", "line": "Kaw"}])


# ---------------------------------------------------------------------------
# Image prompts
# ---------------------------------------------------------------------------
class TestImagePrompts(unittest.TestCase):
    def setUp(self):
        self.chintu = char("Chintu", look="Small boy with a red cap, a green scarf and brown shorts", role="Explorer", personality="Brave and funny")
        self.meetu = char("Meetu", look="Girl with two braids and a yellow raincoat", role="Clever friend", personality="Smart and kind")
        self.bholu = char("Bholu", look="Round brown bear with a blue backpack", role="Sleepy bear", personality="Gentle")
        story = make_custom_story(
            [self.chintu, self.meetu, self.bholu],
            [
                {
                    "location": "Mango forest",
                    "description": "Sunlit mango trees with Chintu pointing at a high branch",
                    "narration": "Narration words should not be in the picture prompt.",
                    "dialogues": [("Meetu", "Dialogue words should not be in the picture prompt.")],
                },
                {"description": "An empty meadow", "narration": "Hawa chal rahi thi."},
            ],
        )
        self.scene = scene_manager.breakdown_story(story)["scenes"][0]

    def test_both_prompts_exist_and_are_different(self):
        self.assertTrue(self.scene["landscape_prompt"])
        self.assertTrue(self.scene["vertical_prompt"])
        self.assertNotEqual(self.scene["landscape_prompt"], self.scene["vertical_prompt"])

    def test_aspect_ratios_and_sizes_are_stated(self):
        landscape, vertical = self.scene["landscape_prompt"], self.scene["vertical_prompt"]
        self.assertIn("16:9", landscape)
        self.assertIn("1920x1080", landscape)
        self.assertNotIn("9:16", landscape)
        self.assertIn("9:16", vertical)
        self.assertIn("1080x1920", vertical)
        self.assertNotIn("16:9", vertical)

    def test_each_prompt_uses_its_own_composition_and_placement(self):
        landscape, vertical = self.scene["landscape_prompt"], self.scene["vertical_prompt"]
        L, V = visual_style.LANDSCAPE, visual_style.VERTICAL
        self.assertIn(L.composition, landscape)
        self.assertIn(L.placement, landscape)
        self.assertNotIn(V.composition, landscape)
        self.assertNotIn(V.placement, landscape)
        self.assertIn(V.composition, vertical)
        self.assertIn(V.placement, vertical)
        self.assertNotIn(L.composition, vertical)
        self.assertNotIn(L.placement, vertical)

    def test_the_global_style_appears_exactly_once_in_each_prompt(self):
        for key in ("landscape_prompt", "vertical_prompt"):
            prompt = self.scene[key]
            self.assertEqual(prompt.count(visual_style.GLOBAL_STYLE), 1)
            self.assertEqual(prompt.count(visual_style.ORIGINALITY_RULES), 1)
            self.assertEqual(prompt.count(visual_style.AUDIENCE_RULES), 1)

    def test_changing_the_central_style_changes_every_prompt(self):
        story = make_custom_story([self.chintu, self.meetu], [{"narration": "Chintu"}])
        with mock.patch.object(visual_style, "GLOBAL_STYLE", "TEST STYLE LINE ONLY"):
            scene = scene_manager.breakdown_story(story)["scenes"][0]
        self.assertIn("TEST STYLE LINE ONLY", scene["landscape_prompt"])
        self.assertIn("TEST STYLE LINE ONLY", scene["vertical_prompt"])
        self.assertNotIn(visual_style.GLOBAL_STYLE, scene["landscape_prompt"])

    def test_the_style_text_is_not_written_into_scene_manager(self):
        import inspect
        source = inspect.getsource(scene_manager)
        for phrase in ("3D", "cinematic", "Cinematic lighting", "colourful"):
            self.assertNotIn(phrase, source, phrase)
        self.assertIn("3D", visual_style.GLOBAL_STYLE)

    def test_style_covers_the_required_look(self):
        style = visual_style.GLOBAL_STYLE.lower()
        for phrase in ("3d", "colourful", "expressive", "consistent", "cinematic lighting", "child-friendly"):
            self.assertIn(phrase, style)
        self.assertIn("do not imitate", visual_style.ORIGINALITY_RULES.lower())

    def test_full_visual_descriptions_of_present_characters_are_included(self):
        for key in ("landscape_prompt", "vertical_prompt"):
            prompt = self.scene[key]
            self.assertIn(self.chintu["visual_description"], prompt)  # mentioned in the description
            self.assertIn(self.meetu["visual_description"], prompt)  # a speaker

    def test_absent_characters_are_not_in_the_prompt(self):
        for key in ("landscape_prompt", "vertical_prompt"):
            self.assertNotIn(self.bholu["visual_description"], self.scene[key])
            self.assertNotIn("Bholu", self.scene[key])

    def test_roles_and_personalities_are_included_for_expression(self):
        prompt = self.scene["landscape_prompt"]
        self.assertIn("Chintu (Explorer)", prompt)
        self.assertIn("Brave and funny", prompt)
        self.assertIn("Smart and kind", prompt)

    def test_speaker_and_listener_poses_differ(self):
        prompt = self.scene["landscape_prompt"]
        meetu_line = next(l for l in prompt.splitlines() if l.startswith("- Meetu"))
        chintu_line = next(l for l in prompt.splitlines() if l.startswith("- Chintu"))
        self.assertIn(visual_style.SPEAKING_POSE, meetu_line)
        self.assertIn(visual_style.LISTENING_POSE, chintu_line)

    def test_location_and_scene_description_are_included(self):
        for key in ("landscape_prompt", "vertical_prompt"):
            self.assertIn("Location: Mango forest.", self.scene[key])
            self.assertIn("Sunlit mango trees with Chintu pointing at a high branch", self.scene[key])

    def test_narration_and_dialogue_text_are_not_in_image_prompts(self):
        for key in ("landscape_prompt", "vertical_prompt"):
            self.assertNotIn("Narration words", self.scene[key])
            self.assertNotIn("Dialogue words", self.scene[key])

    def test_descriptions_get_a_full_stop_but_are_never_changed(self):
        # 'look' has no final full stop: it is kept word for word and one is added.
        self.assertIn(self.meetu["visual_description"] + ". Personality", self.scene["landscape_prompt"])
        with_stop = char("Dotty", look="Girl in blue.")
        story = make_custom_story([with_stop, char("Other")], [{"narration": "Dotty"}])
        prompt = scene_manager.breakdown_story(story)["scenes"][0]["landscape_prompt"]
        self.assertIn("Girl in blue. Personality", prompt)
        self.assertNotIn("Girl in blue.. ", prompt)

    def test_prompts_are_built_per_character_count(self):
        one = make_custom_story([self.chintu, self.meetu], [{"narration": "Chintu"}])
        scene = scene_manager.breakdown_story(one)["scenes"][0]
        self.assertEqual(scene["landscape_prompt"].count("\n- "), 1)

    def test_unknown_format_is_rejected(self):
        with self.assertRaises(ValueError):
            visual_style.get_aspect_format("square")
        with self.assertRaises(ValueError):
            scene_manager.build_image_prompt({}, [], [], "square")

    def test_a_scene_with_no_location_still_makes_a_prompt(self):
        story = make_custom_story([self.chintu, self.meetu], [{"location": "", "narration": "Chintu"}])
        prompt = scene_manager.breakdown_story(story)["scenes"][0]["landscape_prompt"]
        self.assertNotIn("Location:", prompt)


# ---------------------------------------------------------------------------
# Duration
# ---------------------------------------------------------------------------
class TestDuration(ReviewTestCase):
    def test_word_counts_follow_the_story_agent_rule(self):
        story = make_valid_story()
        result = scene_manager.breakdown_story(story)
        for original, record in zip(story["scenes"], result["scenes"]):
            expected = len(original["narration"].split()) + sum(
                len(d["line"].split()) for d in original["dialogues"]
            )
            self.assertEqual(record["spoken_word_count"], expected)
        self.assertEqual(sum(r["spoken_word_count"] for r in result["scenes"]), story["spoken_word_count"])

    def test_scene_durations_add_up_to_the_story_estimate(self):
        story = make_valid_story()
        result = scene_manager.breakdown_story(story)
        self.assertEqual(sum(r["estimated_duration_seconds"] for r in result["scenes"]), story["estimated_duration_seconds"])
        self.assertEqual(result["total_duration_seconds"], story["estimated_duration_seconds"])

    def test_the_project_duration_rule_is_used(self):
        story = make_valid_story()
        self.assertEqual(story["estimated_duration_seconds"], round(630 / story_agent.WORDS_PER_SECOND))
        self.assertEqual(scene_manager.WORDS_PER_SECOND, story_agent.WORDS_PER_SECOND)

    def test_uneven_scenes_get_proportional_whole_second_durations(self):
        story = make_custom_story(
            [char("A"), char("B")],
            [
                {"narration": words(10, "a")},
                {"narration": words(100, "b")},
                {"narration": words(200, "c")},
                {"narration": words(310, "d")},
            ],
            pad_to_words=0,
        )
        result = scene_manager.breakdown_story(story)
        seconds = [r["estimated_duration_seconds"] for r in result["scenes"]]
        self.assertTrue(all(isinstance(s, int) for s in seconds))
        self.assertEqual(sum(seconds), story["estimated_duration_seconds"])
        self.assertEqual(seconds, sorted(seconds))  # more words, more time
        for record in result["scenes"]:
            ideal = record["spoken_word_count"] / story_agent.WORDS_PER_SECOND
            self.assertLess(abs(record["estimated_duration_seconds"] - ideal), 1.01)

    def test_dialogue_words_count_towards_the_scene_duration(self):
        story = make_custom_story(
            [char("A"), char("B")],
            [
                {"narration": words(10, "n"), "dialogues": [("A", words(90, "d"))]},
                {"narration": words(10, "m")},
            ],
            pad_to_words=0,
        )
        first, second = scene_manager.breakdown_story(story)["scenes"]
        self.assertEqual(first["spoken_word_count"], 100)
        self.assertEqual(second["spoken_word_count"], 10)
        self.assertGreater(first["estimated_duration_seconds"], second["estimated_duration_seconds"])

    def test_visual_descriptions_are_not_counted(self):
        story = make_custom_story(
            [char("A"), char("B")],
            [{"narration": words(20, "n"), "description": words(500, "v")}],
            pad_to_words=0,
        )
        self.assertEqual(scene_manager.breakdown_story(story)["scenes"][0]["spoken_word_count"], 20)

    def test_many_random_looking_stories_always_add_up(self):
        for seed in range(40):
            counts = [(seed * 7 + i * 13) % 90 + 5 for i in range(9)]
            story = make_custom_story(
                [char("A"), char("B")],
                [{"narration": words(c, f"w{i}x")} for i, c in enumerate(counts)],
                pad_to_words=0,
            )
            with self.subTest(seed=seed):
                result = scene_manager.breakdown_story(story)
                self.assertEqual(
                    sum(r["estimated_duration_seconds"] for r in result["scenes"]),
                    story["estimated_duration_seconds"],
                )

    def test_a_wrong_stored_estimate_is_kept_and_reported(self):
        story = make_valid_story()
        story["estimated_duration_seconds"] = 300  # words say 274
        result = scene_manager.breakdown_story(story)
        self.assertEqual(result["total_duration_seconds"], 300)
        self.assertEqual(sum(r["estimated_duration_seconds"] for r in result["scenes"]), 300)
        self.assertTrue(any("300" in w and "274" in w for w in result["warnings"]))

    def test_a_missing_stored_estimate_is_calculated_from_the_words(self):
        for bad in (None, "x", -5, True, 12.5):
            with self.subTest(bad=bad):
                story = make_valid_story()
                story["estimated_duration_seconds"] = bad
                result = scene_manager.breakdown_story(story)
                self.assertEqual(result["total_duration_seconds"], 274)
                self.assertEqual(sum(r["estimated_duration_seconds"] for r in result["scenes"]), 274)

    def test_the_stored_duration_after_a_review_edit_matches(self):
        from core import story_review

        story_id = self.save_valid()
        edited = self.edited_copy(story_id)
        edited["scenes"][0]["narration"] += " " + words(23, "extra")
        story_review.save_story_edits(story_id, edited)
        story_review.approve_story(story_id, story_review.load_story(story_id))
        result = scene_manager.build_scene_breakdown(story_id)
        saved = story_review.load_story(story_id)
        self.assertEqual(result["total_duration_seconds"], saved["estimated_duration_seconds"])
        self.assertEqual(result["total_spoken_words"], saved["spoken_word_count"])
        self.assertEqual(sum(r["estimated_duration_seconds"] for r in result["scenes"]), saved["estimated_duration_seconds"])


class TestApportion(unittest.TestCase):
    def test_always_adds_up_to_the_total(self):
        for weights, total in [([1, 1, 1], 2), ([1, 1, 1], 100), ([5], 7), ([3, 0, 9], 13), ([7, 7, 7, 7], 10), ([1, 2, 3, 4, 5], 0)]:
            with self.subTest(weights=weights, total=total):
                self.assertEqual(sum(scene_manager._apportion(weights, total)), total)

    def test_ties_favour_the_earlier_scene(self):
        self.assertEqual(scene_manager._apportion([1, 1, 1], 2), [1, 1, 0])

    def test_no_words_shares_time_equally(self):
        self.assertEqual(scene_manager._apportion([0, 0, 0], 7), [3, 2, 2])

    def test_empty_list(self):
        self.assertEqual(scene_manager._apportion([], 10), [])

    def test_exact_proportions(self):
        self.assertEqual(scene_manager._apportion([10, 20, 30], 60), [10, 20, 30])


# ---------------------------------------------------------------------------
# Command line check
# ---------------------------------------------------------------------------
class TestCommandLine(ReviewTestCase):
    def run_main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = scene_manager.main([str(a) for a in argv])
        return code, out.getvalue()

    def test_summary_for_an_approved_story(self):
        story_id = self.save_valid()
        db.update_story_status(story_id, APPROVED)
        code, text = self.run_main(story_id)
        self.assertEqual(code, 0)
        self.assertIn("9 scenes", text)
        self.assertIn("Scene  1", text)
        self.assertIn("Chintu", text)

    def test_one_scene_prompts(self):
        story_id = self.save_valid()
        db.update_story_status(story_id, APPROVED)
        code, text = self.run_main(story_id, "--scene", 2)
        self.assertEqual(code, 0)
        self.assertIn("LANDSCAPE 16:9 PROMPT", text)
        self.assertIn("VERTICAL 9:16 PROMPT", text)
        code, _ = self.run_main(story_id, "--scene", 42)
        self.assertEqual(code, 1)

    def test_json_output_is_valid(self):
        story_id = self.save_valid()
        db.update_story_status(story_id, APPROVED)
        code, text = self.run_main(story_id, "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(text)["scene_count"], 9)

    def test_draft_story_gives_a_clear_message_and_exit_code_1(self):
        story_id = self.save_valid()
        code, text = self.run_main(story_id)
        self.assertEqual(code, 1)
        self.assertIn("cannot enter production", text)

    def test_the_command_line_never_changes_the_story(self):
        story_id = self.save_valid()
        db.update_story_status(story_id, APPROVED)
        before = self.raw_row(story_id)
        self.run_main(story_id)
        self.run_main(story_id, "--json")
        self.assertEqual(self.raw_row(story_id), before)


# ---------------------------------------------------------------------------
# Safety: no AI, no images
# ---------------------------------------------------------------------------
class TestNoAiAndNoImages(ReviewTestCase):
    def test_no_gemini_call_and_no_network_or_file_writes(self):
        story_id = self.save_valid()
        db.update_story_status(story_id, APPROVED)
        with mock.patch("builtins.open", side_effect=AssertionError("file access not expected")):
            with mock.patch("socket.socket", side_effect=AssertionError("network not expected")):
                scene_manager.build_scene_breakdown(story_id)
        # ReviewTestCase.tearDown also asserts that Gemini was never called.

    def test_module_has_no_image_or_provider_imports(self):
        import inspect
        for module in (scene_manager, visual_style):
            source = inspect.getsource(module)
            for forbidden in ("gemini_provider", "generate_text", "requests", "urllib", "PIL", "subprocess"):
                self.assertNotIn(forbidden, source.replace("core.story_agent", ""), forbidden)


if __name__ == "__main__":
    unittest.main()
