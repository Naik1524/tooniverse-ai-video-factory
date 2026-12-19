"""
Tooniverse - Story Agent (core/story_agent.py).

Picks an original, kid-friendly cartoon story idea and writes a complete
4-5 minute Hinglish story as structured data (a Python dictionary).

API usage: at most 2 Gemini calls per story.
  Call 1: write the story (exactly 9 scenes, about 70 spoken words per scene).
  Call 2 (only if needed):
    - Story too short or too long -> the SAME story is sent back to Gemini
      to be expanded (or trimmed). Characters, plot and scene structure
      must stay the same, and this is checked in code.
    - Broken JSON or invalid structure -> one fresh attempt, telling
      Gemini what was wrong.

Quick test (from the project root, venv active):
    python -m core.story_agent
"""

import json
import logging
import random
import re
from typing import Optional

from integrations.ai_providers.gemini_provider import GeminiError, generate_text

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
MAX_API_CALLS = 2  # first generation + one follow-up (expansion or retry)

MIN_CHARACTERS = 2
MAX_CHARACTERS = 4

REQUIRED_SCENES = 9  # exactly 9 scenes

WORDS_PER_SCENE = 70
MIN_SPOKEN_WORDS = 500  # narration + dialogue only
MAX_SPOKEN_WORDS = 700
TARGET_WORDS_LOW = 625  # what we ask Gemini to aim for (LLMs usually undershoot)
TARGET_WORDS_HIGH = 645

MIN_DURATION_SECONDS = 210  # 3.5 minutes
MAX_DURATION_SECONDS = 310
WORDS_PER_SECOND = 2.3  # approx. speaking pace for Hinglish narration

SETTINGS = [
    "a magical mango forest",
    "a small village near a river",
    "a floating island in the sky",
    "a busy toy market",
    "an underwater coral city",
    "a snowy mountain school",
    "a friendly robot workshop",
    "a colourful hot-air-balloon festival",
]

MORAL_THEMES = [
    "honesty",
    "sharing with others",
    "teamwork",
    "kindness to animals",
    "never giving up",
    "respecting elders",
    "protecting nature",
    "bravery with kindness",
]

GENRES = ["Adventure", "Comedy", "Fantasy", "Mystery", "Moral Story"]

REQUIRED_KEYS = (
    "title",
    "topic",
    "genre",
    "moral",
    "summary",
    "characters",
    "scenes",
)

CHARACTER_FIELDS = ("name", "role", "visual_description", "personality")

# Story fields that must not change during expansion.
PRESERVED_FIELDS = ("title", "topic", "genre", "moral", "summary")

# Scene fields that must not change during expansion.
PRESERVED_SCENE_FIELDS = ("scene_number", "location", "description")

JSON_STRUCTURE = """{
  "title": "Story title in Hinglish",
  "topic": "One-line topic",
  "genre": "Genre",
  "moral": "The moral of the story in one simple Hinglish sentence",
  "summary": "2-3 line summary in Hinglish",
  "characters": [
    {
      "name": "Original character name",
      "role": "Short role, e.g. Curious little explorer",
      "visual_description": "Detailed fixed appearance for image generation",
      "personality": "A few personality traits"
    }
  ],
  "scenes": [
    {
      "scene_number": 1,
      "location": "Where the scene happens",
      "description": "Detailed visual description of what we see",
      "narration": "Narrator's Hinglish voice-over for this scene",
      "dialogues": [
        {"character": "Character name", "line": "Hinglish dialogue line"}
      ]
    }
  ]
}"""


class StoryAgentError(Exception):
    """Raised when a story cannot be generated."""


class StoryLengthError(ValueError):
    """
    Raised when a story is valid in every other way but its spoken length is
    outside the allowed range. Carries the cleaned story so it can be fixed
    by expansion instead of being thrown away.
    """

    def __init__(self, message: str, story: dict, spoken_words: int, too_short: bool):
        super().__init__(message)
        self.story = story
        self.spoken_words = spoken_words
        self.too_short = too_short


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------
def _build_prompt(
    setting: str,
    moral_theme: str,
    genre: str,
    topic: Optional[str],
    previous_problem: Optional[str] = None,
) -> str:
    if topic:
        topic_instruction = f'Use this story topic: "{topic}".'
    else:
        topic_instruction = (
            "Invent a fresh, original story topic yourself, inspired by the "
            "setting, genre and moral theme below."
        )

    retry_note = ""
    if previous_problem:
        retry_note = (
            "\nIMPORTANT: Your previous answer was rejected for this reason: "
            f"{previous_problem}\nFix this problem in your new answer.\n"
        )

    return f"""
You are the lead story writer for "Tooniverse", a Hinglish cartoon channel for kids aged 4-10.

{topic_instruction}
{retry_note}
Inspiration:
- Setting: {setting}
- Genre: {genre}
- Moral theme: {moral_theme}

Rules:
- Everything must be 100% ORIGINAL. Do not use or imitate any existing cartoon, movie, book or game characters, names, catchphrases or franchises.
- Content must be safe and kid-friendly: no violence, scary horror, romance, politics or bad language.
- Language: Hinglish (Hindi written in the English/Roman alphabet, mixed naturally with simple English words). Example style: "Chintu ne socha, aaj jungle mein kuch naya dhoondhte hain!"
- Write EXACTLY {REQUIRED_SCENES} scenes, numbered 1 to {REQUIRED_SCENES}.
- Each scene must have about {WORDS_PER_SCENE} spoken words (its narration plus its dialogue lines together). Narration alone should be about 40 words and dialogue about 30 words per scene.
- The total of spoken words across all scenes (narration + dialogue only, NOT the visual descriptions) must be between {TARGET_WORDS_LOW} and {TARGET_WORDS_HIGH}. Count carefully and do not write less than {TARGET_WORDS_LOW}.
- Create 2 to 4 main characters, each with a UNIQUE name. For every character, fill in ALL of: name, role, visual_description, personality. Give each a detailed, fixed visual description (colours, clothes, face, size, special features) so an image generator can draw them consistently in every scene.
- Each scene needs a vivid visual description, narration, and 2 to 4 short dialogue lines.
- Every dialogue "character" must exactly match one name in the "characters" list. Do not add speakers who are not in that list.
- The story needs a clear beginning, a problem, a fun middle and a happy ending that shows the moral.

Return ONLY a valid JSON object. No markdown, no code fences, no text before or after it.
Use exactly this structure:

{JSON_STRUCTURE}
""".strip()

def _build_revision_prompt(error: StoryLengthError) -> str:
    """Ask Gemini to expand (or trim) an existing story without changing it otherwise."""
    story = error.story
    scene_count = len(story["scenes"])
    draft = {key: story[key] for key in REVISION_KEYS} if False else {key: story[key] for key in REQUIRED_KEYS}
    draft_json = json.dumps(draft, indent=2, ensure_ascii=False)

    revision_low = 635
    revision_high = 645
    revision_target = 640

    if error.too_short:
        action = (
            f"The story is TOO SHORT: it has only {error.spoken_words} spoken words. "
            f"EXPAND it to a final total of {revision_low}-{revision_high} spoken words, "
            f"aiming for about {revision_target}. Do this by adding more narration and "
            "more dialogue lines inside the existing scenes: more feelings, funny moments, "
            "small actions and detail."
        )
    else:
        action = (
            f"The story is TOO LONG: it has {error.spoken_words} spoken words. "
            f"TRIM it to a final total of {revision_low}-{revision_high} spoken words, "
            f"aiming for about {revision_target}. Do this by tightening narration and "
            "dialogue inside the existing scenes. Do NOT over-trim."
        )

    return f"""
Below is a Hinglish kids' cartoon story in JSON for the channel "Tooniverse".

{action}

WORD COUNT RULES (very important):
- The final story must have between {revision_low} and {revision_high} spoken words in total, aiming for about {revision_target}.
- Do NOT go below {revision_low} words and do NOT go above {revision_high} words.
- Spoken words are ONLY the narration plus all dialogue lines, added across all {scene_count} scenes. Visual descriptions are not counted.
- Before returning the JSON, count the narration and dialogue words carefully, scene by scene, and add them up. If the total is outside {revision_low}-{revision_high}, adjust the narration and dialogue and count again until it is inside the range.

Keep EVERYTHING else exactly the same:
- Same title, topic, genre, moral and summary.
- Same characters: identical names, roles, visual descriptions and personalities.
- Same plot and exactly {scene_count} scenes in the same order, with the same scene numbers, locations and visual descriptions.
- Do not add or remove characters or scenes. Do not add speakers who are not in the character list.
- Keep the language Hinglish and the content kid-friendly and original.

Return ONLY the complete updated story as a valid JSON object with the same structure
(no markdown, no code fences, no text before or after it):

{JSON_STRUCTURE}

Story to revise:
{draft_json}
""".strip()

# ---------------------------------------------------------------------------
# JSON parsing and validation
# ---------------------------------------------------------------------------
def _extract_json(raw_text: str) -> dict:
    """Parse JSON from Gemini's reply, tolerating code fences and extra text."""
    text = raw_text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise ValueError("No JSON object found in the response.")
        data = json.loads(text[start : end + 1])  # may raise JSONDecodeError

    if not isinstance(data, dict):
        raise ValueError("The response JSON is not an object.")
    return data


def _text(value) -> str:
    return str(value).strip() if value is not None else ""


def _clean_characters(raw_characters) -> tuple[list[dict], dict[str, str]]:
    """
    Validate characters.

    Returns the cleaned list and a lookup of lowercase name -> exact name.
    """
    if not isinstance(raw_characters, list):
        raise ValueError("'characters' must be a list.")
    if not MIN_CHARACTERS <= len(raw_characters) <= MAX_CHARACTERS:
        raise ValueError(
            f"The story needs {MIN_CHARACTERS} to {MAX_CHARACTERS} characters "
            f"but has {len(raw_characters)}."
        )

    characters: list[dict] = []
    name_lookup: dict[str, str] = {}

    for position, item in enumerate(raw_characters, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Character {position} must be an object.")

        cleaned = {field: _text(item.get(field)) for field in CHARACTER_FIELDS}
        for field, value in cleaned.items():
            if not value:
                raise ValueError(f"Character {position} is missing '{field}'.")

        key = cleaned["name"].lower()
        if key in name_lookup:
            raise ValueError(f"Duplicate character name: '{cleaned['name']}'.")

        name_lookup[key] = cleaned["name"]
        characters.append(cleaned)

    return characters, name_lookup


def _clean_scenes(raw_scenes, name_lookup: dict[str, str]) -> list[dict]:
    """Validate scenes and normalise dialogue speakers to exact character names."""
    if not isinstance(raw_scenes, list):
        raise ValueError("'scenes' must be a list.")
    if len(raw_scenes) != REQUIRED_SCENES:
        raise ValueError(
            f"The story needs exactly {REQUIRED_SCENES} scenes "
            f"but has {len(raw_scenes)}."
        )

    scenes: list[dict] = []
    for index, item in enumerate(raw_scenes, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Scene {index} must be an object.")

        description = _text(item.get("description"))
        narration = _text(item.get("narration"))
        if not description or not narration:
            raise ValueError(f"Scene {index} needs a description and narration.")

        raw_dialogues = item.get("dialogues") or []
        if not isinstance(raw_dialogues, list):
            raise ValueError(f"Scene {index}: 'dialogues' must be a list.")

        dialogues = []
        for line in raw_dialogues:
            if not isinstance(line, dict):
                raise ValueError(f"Scene {index} has an invalid dialogue entry.")
            speaker, spoken = _text(line.get("character")), _text(line.get("line"))
            if not spoken:
                continue  # ignore empty dialogue lines
            exact_name = name_lookup.get(speaker.lower())
            if exact_name is None:
                raise ValueError(
                    f"Scene {index} has a dialogue from unknown speaker "
                    f"'{speaker or '(blank)'}'."
                )
            dialogues.append({"character": exact_name, "line": spoken})

        scenes.append(
            {
                "scene_number": index,  # renumber so order is always 1..N
                "location": _text(item.get("location")),
                "description": description,
                "narration": narration,
                "dialogues": dialogues,
            }
        )

    return scenes


def _count_spoken_words(scenes: list[dict]) -> int:
    """Count narration + dialogue words only (visual descriptions are excluded)."""
    total = 0
    for scene in scenes:
        total += len(scene["narration"].split())
        total += sum(len(d["line"].split()) for d in scene["dialogues"])
    return total


def _validate_and_clean(data: dict) -> dict:
    """
    Check the structure and return a cleaned copy.

    Raises:
        StoryLengthError: story is valid but too short/long (carries the story).
        ValueError: any other validation problem.
    """
    missing = [key for key in REQUIRED_KEYS if key not in data]
    if missing:
        raise ValueError(f"Missing required fields: {', '.join(missing)}")

    title = _text(data["title"])
    moral = _text(data["moral"])
    if not title or not moral:
        raise ValueError("Title and moral cannot be empty.")

    characters, name_lookup = _clean_characters(data["characters"])
    scenes = _clean_scenes(data["scenes"], name_lookup)

    spoken_words = _count_spoken_words(scenes)
    duration = round(spoken_words / WORDS_PER_SECOND)

    story = {
        "title": title,
        "topic": _text(data["topic"]),
        "genre": _text(data["genre"]),
        "moral": moral,
        "summary": _text(data["summary"]),
        "characters": characters,
        "scenes": scenes,
        "spoken_word_count": spoken_words,
        "estimated_duration_seconds": duration,
    }

    if spoken_words < MIN_SPOKEN_WORDS:
        raise StoryLengthError(
            f"The story is too short ({spoken_words} spoken words). "
            f"It must have {MIN_SPOKEN_WORDS}-{MAX_SPOKEN_WORDS} spoken words.",
            story,
            spoken_words,
            too_short=True,
        )
    if spoken_words > MAX_SPOKEN_WORDS:
        raise StoryLengthError(
            f"The story is too long ({spoken_words} spoken words). "
            f"It must have {MIN_SPOKEN_WORDS}-{MAX_SPOKEN_WORDS} spoken words.",
            story,
            spoken_words,
            too_short=False,
        )

    # Existing duration rule (always satisfied by the word range above,
    # kept as a safety net if the constants are changed later).
    if not MIN_DURATION_SECONDS <= duration <= MAX_DURATION_SECONDS:
        raise StoryLengthError(
            f"The estimated duration is {duration} seconds. It must be "
            f"{MIN_DURATION_SECONDS}-{MAX_DURATION_SECONDS} seconds.",
            story,
            spoken_words,
            too_short=duration < MIN_DURATION_SECONDS,
        )

    return story


def _parse_story(raw_text: str) -> dict:
    return _validate_and_clean(_extract_json(raw_text))


def _apply_preserved_parts(original: dict, revised: dict) -> dict:
    """
    Make sure an expanded story kept the original characters, plot and scene
    structure. Locks the unchanged parts back to the original values:
      - title, topic, genre, moral, summary
      - characters
      - for every scene: scene_number, location and description
    The revised narration and dialogues are kept, so expansion still works.

    Raises:
        ValueError: if the characters or the number of scenes changed.
    """
    original_names = [c["name"] for c in original["characters"]]
    revised_names = [c["name"] for c in revised["characters"]]
    if original_names != revised_names:
        raise ValueError("The expanded story changed the characters.")
    if len(original["scenes"]) != len(revised["scenes"]):
        raise ValueError("The expanded story changed the number of scenes.")

    result = dict(revised)
    result["characters"] = original["characters"]
    for field in PRESERVED_FIELDS:
        result[field] = original[field]

    merged_scenes = []
    for original_scene, revised_scene in zip(original["scenes"], revised["scenes"]):
        scene = dict(revised_scene)  # keeps revised narration and dialogues
        for field in PRESERVED_SCENE_FIELDS:
            scene[field] = original_scene[field]
        merged_scenes.append(scene)
    result["scenes"] = merged_scenes

    return result


# ---------------------------------------------------------------------------
# Gemini call wrapper
# ---------------------------------------------------------------------------
def _call_gemini(prompt: str, call_number: int) -> str:
    logger.info("Gemini call %s of %s", call_number, MAX_API_CALLS)
    try:
        return generate_text(prompt)
    except GeminiError as exc:
        # API/key/network problems will not be fixed by retrying right away.
        logger.error("Gemini error while generating story: %s", exc)
        raise StoryAgentError(f"Gemini could not generate the story: {exc}") from exc


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def generate_story(topic: Optional[str] = None) -> dict:
    """
    Generate an original Hinglish cartoon story.

    Args:
        topic: Optional story topic. If omitted, the agent picks one itself.

    Returns:
        A dictionary with: title, topic, genre, moral, summary,
        characters, scenes, spoken_word_count, estimated_duration_seconds.

    Raises:
        StoryAgentError: if Gemini fails or never returns a valid story.
    """
    topic = (topic or "").strip() or None
    setting = random.choice(SETTINGS)
    moral_theme = random.choice(MORAL_THEMES)
    genre = random.choice(GENRES)

    # ---- Call 1: write the story -------------------------------------------
    first_prompt = _build_prompt(setting, moral_theme, genre, topic)
    raw_text = _call_gemini(first_prompt, call_number=1)

    length_error: Optional[StoryLengthError] = None
    try:
        story = _parse_story(raw_text)
    except StoryLengthError as exc:
        length_error = exc
        problem = str(exc)
        logger.warning("Story needs revision: %s", problem)
        follow_up_prompt = _build_revision_prompt(exc)
    except ValueError as exc:  # includes json.JSONDecodeError
        problem = str(exc)
        logger.warning("Story rejected: %s", problem)
        follow_up_prompt = _build_prompt(setting, moral_theme, genre, topic, problem)
    else:
        logger.info(
            "Story ready: %s (%s spoken words, about %s seconds)",
            story["title"],
            story["spoken_word_count"],
            story["estimated_duration_seconds"],
        )
        return story

    # ---- Call 2: expand/trim the same story, or retry after a bad response --
    raw_text = _call_gemini(follow_up_prompt, call_number=2)

    try:
        story = _parse_story(raw_text)
        if length_error is not None:
            story = _apply_preserved_parts(length_error.story, story)
    except ValueError as exc:
        logger.error("Story rejected after follow-up call: %s", exc)
        raise StoryAgentError(
            f"Gemini did not return a valid story after {MAX_API_CALLS} calls "
            f"(first problem: {problem}; last problem: {exc}). Please try again."
        ) from exc

    logger.info(
        "Story ready: %s (%s spoken words, about %s seconds)",
        story["title"],
        story["spoken_word_count"],
        story["estimated_duration_seconds"],
    )
    return story


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        result = generate_story()
    except StoryAgentError as error:
        print(f"Story generation failed: {error}")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))