"""
Tooniverse - Scene Breakdown Engine (core/scene_manager.py).

Turns an APPROVED story into one structured production record per scene:
characters present, estimated duration and two image prompts (16:9 landscape
and 9:16 vertical).

What this module does NOT do: it never generates images, never calls Gemini or
any other AI service, never writes to the database and never changes the story.
It only reads the story through db.get_approved_story().

Usage:
    from core import scene_manager
    breakdown = scene_manager.build_scene_breakdown(story_id)
    for scene in breakdown["scenes"]:
        print(scene["scene_number"], scene["landscape_prompt"])

Quick local check (read-only), from the project root:
    python -m core.scene_manager 3
"""

import argparse
import copy
import json
import logging
import re
import sys
from typing import Optional

from core import visual_style
from core.story_agent import WORDS_PER_SECOND
from database import db

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------
class SceneBreakdownError(Exception):
    """Base class for all Scene Breakdown errors. Messages are safe to show."""


class StoryNotApprovedError(SceneBreakdownError):
    """The story is not approved (for example a draft, rejected or failed)."""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _text(value) -> str:
    return "" if value is None else str(value).strip()


def _sentence(text: str) -> str:
    """The text unchanged, plus a full stop if it does not already end with one."""
    return text if text.endswith((".", "!", "?", "।")) else text + "."


def _word_count(text: str) -> int:
    """Same rule as the Story Agent: words are whitespace-separated."""
    return len(text.split())


def _apportion(weights: list[int], total: int) -> list[int]:
    """
    Split `total` whole seconds across scenes in proportion to `weights`.

    Uses the largest-remainder method with integer arithmetic, so the result
    always adds up to exactly `total` and is the same on every run.
    """
    count = len(weights)
    if count == 0:
        return []
    weight_sum = sum(weights)
    if weight_sum <= 0:  # no words at all: share the time equally
        base, extra = divmod(total, count)
        return [base + (1 if i < extra else 0) for i in range(count)]

    shares, remainders = [], []
    for weight in weights:
        whole, remainder = divmod(total * weight, weight_sum)
        shares.append(whole)
        remainders.append(remainder)

    leftover = total - sum(shares)
    # Biggest remainder first; earlier scene wins a tie.
    order = sorted(range(count), key=lambda i: (-remainders[i], i))
    for i in order[:leftover]:
        shares[i] += 1
    return shares


def _find_mentioned_names(text: str, names: list[str]) -> set[str]:
    """
    Return the character names that appear in `text` as WHOLE names.

    - Case-insensitive.
    - A name only matches when it is not glued to other letters or digits, so
      'Chin' does not match inside 'Chintu', and 'Raja' does not match inside
      'Rajasthan'. Punctuation and possessives ('Chintu,' 'Chintu's') are fine.
    - When one name sits inside a longer one ('Raja' inside 'Raja Bhai'), the
      longer name wins and the shorter one is not counted for that text.
    """
    if not text or not names:
        return set()

    candidates = []  # (start, end, name)
    for name in names:
        pattern = re.compile(r"(?<!\w)" + re.escape(name) + r"(?!\w)", re.IGNORECASE)
        for match in pattern.finditer(text):
            candidates.append((match.start(), match.end(), name))

    # Longest first, so a longer name claims its text before a shorter one.
    candidates.sort(key=lambda item: (-(item[1] - item[0]), item[0]))
    taken: list[tuple[int, int]] = []
    found: set[str] = set()
    for start, end, name in candidates:
        if any(start < t_end and t_start < end for t_start, t_end in taken):
            continue
        taken.append((start, end))
        found.add(name)
    return found


def _clean_character_definitions(story: dict) -> list[dict]:
    raw = story.get("characters")
    if not isinstance(raw, list):
        raise SceneBreakdownError("The story has no list of characters.")
    characters = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict) or not _text(item.get("name")):
            raise SceneBreakdownError("A story character has no name.")
        name = _text(item["name"])
        if name.casefold() in seen:
            raise SceneBreakdownError(f"Duplicate character name: '{name}'.")
        seen.add(name.casefold())
        characters.append(
            {
                "name": name,
                "role": _text(item.get("role")),
                "visual_description": _text(item.get("visual_description")),
                "personality": _text(item.get("personality")),
            }
        )
    return characters


# ---------------------------------------------------------------------------
# Character detection
# ---------------------------------------------------------------------------
def detect_characters(scene: dict, characters: list[dict]) -> dict:
    """
    Find which of the story's defined characters are in one scene.

    Sources: dialogue speakers, and names written in the scene description or
    narration. Only characters defined in the story can be returned; nothing is
    invented. Characters are listed in the order the story defines them.

    Returns:
        {"present": [{"name", "role", "visual_description", "personality",
                      "sources": [...]}, ...],
         "speakers": [names in order of first line],
         "warnings": [text, ...]}
    """
    by_key = {c["name"].casefold(): c for c in characters}
    names = [c["name"] for c in characters]
    sources: dict[str, list[str]] = {}
    speakers: list[str] = []
    warnings: list[str] = []

    dialogues = scene.get("dialogues")
    for line in dialogues if isinstance(dialogues, list) else []:
        if not isinstance(line, dict):
            continue
        speaker = _text(line.get("character"))
        defined = by_key.get(speaker.casefold())
        if defined is None:
            if speaker:
                warnings.append(f"Unknown speaker '{speaker}' was ignored.")
            continue
        if defined["name"] not in speakers:
            speakers.append(defined["name"])
        sources.setdefault(defined["name"], [])
        if "speaker" not in sources[defined["name"]]:
            sources[defined["name"]].append("speaker")

    for field, label in (("description", "description"), ("narration", "narration")):
        for name in _find_mentioned_names(_text(scene.get(field)), names):
            sources.setdefault(name, [])
            if label not in sources[name]:
                sources[name].append(label)

    present = [
        {**c, "sources": sources[c["name"]]} for c in characters if c["name"] in sources
    ]
    return {"present": present, "speakers": speakers, "warnings": warnings}


# ---------------------------------------------------------------------------
# Image prompts
# ---------------------------------------------------------------------------
def build_image_prompt(scene: dict, present: list[dict], speakers: list[str], aspect_key: str) -> str:
    """
    Build one image prompt for a scene in the given format ('landscape' or
    'vertical').

    The global style, rules and framing come from core/visual_style.py. The
    scene's own text and each present character's FULL visual description are
    added unchanged. Narration and dialogue words are not put in image prompts.
    """
    fmt = visual_style.get_aspect_format(aspect_key)
    lines = [
        visual_style.GLOBAL_STYLE,
        f"Format: {fmt.orientation} frame, {fmt.ratio} ({fmt.width}x{fmt.height}).",
    ]
    location = _text(scene.get("location"))
    if location:
        lines.append(f"Location: {location}.")
    lines.append(f"Scene description: {_text(scene.get('description'))}")

    if present:
        lines.append(visual_style.CHARACTER_CONSISTENCY_RULE)
        for character in present:
            pose = (
                visual_style.SPEAKING_POSE
                if character["name"] in speakers
                else visual_style.LISTENING_POSE
            )
            heading = character["name"]
            if character["role"]:
                heading += f" ({character['role']})"
            entry = f"- {heading}: {_sentence(character['visual_description'])}"
            if character["personality"]:
                entry += (
                    f" Personality, shown through expression and posture: "
                    f"{_sentence(character['personality'])}"
                )
            entry += f" Pose and expression: {pose}."
            lines.append(entry)
        lines.append(fmt.placement)
    else:
        lines.append(visual_style.NO_CHARACTERS_RULE)

    lines.append(fmt.composition)
    lines.append(visual_style.ORIGINALITY_RULES)
    lines.append(visual_style.AUDIENCE_RULES)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Breakdown
# ---------------------------------------------------------------------------
def breakdown_story(story: dict) -> dict:
    """
    Build the scene breakdown from an already loaded story dictionary.

    This function does not touch the database or the network and does not
    modify `story`. Use build_scene_breakdown(story_id) to include the
    approval check.
    """
    if not isinstance(story, dict):
        raise SceneBreakdownError("The story data is not in the expected format.")
    raw_scenes = story.get("scenes")
    if not isinstance(raw_scenes, list) or not raw_scenes:
        raise SceneBreakdownError("The story has no scenes.")
    for position, item in enumerate(raw_scenes, start=1):
        if not isinstance(item, dict):
            raise SceneBreakdownError(f"Scene {position} is not in the expected format.")

    story = copy.deepcopy(story)  # we never change the caller's story
    characters = _clean_character_definitions(story)
    warnings: list[str] = []

    records = []
    word_counts = []
    for position, scene in enumerate(story["scenes"], start=1):
        number = scene.get("scene_number", position)
        dialogues = []
        for line in scene.get("dialogues") if isinstance(scene.get("dialogues"), list) else []:
            if isinstance(line, dict):
                dialogues.append(
                    {"character": _text(line.get("character")), "line": _text(line.get("line"))}
                )
        narration = _text(scene.get("narration"))
        words = _word_count(narration) + sum(_word_count(d["line"]) for d in dialogues)
        word_counts.append(words)

        found = detect_characters(scene, characters)
        for message in found["warnings"]:
            warnings.append(f"Scene {number}: {message}")
        if not found["present"]:
            warnings.append(f"Scene {number}: no character was identified (environment-only image).")

        records.append(
            {
                "scene_number": number,
                "location": _text(scene.get("location")),
                "description": _text(scene.get("description")),
                "narration": narration,
                "dialogues": dialogues,
                "speakers": found["speakers"],
                "characters_present": found["present"],
                "has_characters": bool(found["present"]),
                "spoken_word_count": words,
                "estimated_duration_seconds": 0,  # filled in below
                "landscape_prompt": build_image_prompt(
                    scene, found["present"], found["speakers"], visual_style.LANDSCAPE.key
                ),
                "vertical_prompt": build_image_prompt(
                    scene, found["present"], found["speakers"], visual_style.VERTICAL.key
                ),
            }
        )

    # --- duration: same rule as the Story Agent, spread across the scenes ----
    total_words = sum(word_counts)
    word_based_total = round(total_words / WORDS_PER_SECOND)
    stored = story.get("estimated_duration_seconds")
    if isinstance(stored, int) and not isinstance(stored, bool) and stored >= 0:
        total_seconds = stored
        if abs(stored - word_based_total) > 1:
            warnings.append(
                f"The story's stored duration ({stored}s) differs from the "
                f"word-based estimate ({word_based_total}s). The stored value was used."
            )
    else:
        total_seconds = word_based_total
    for record, seconds in zip(records, _apportion(word_counts, total_seconds)):
        record["estimated_duration_seconds"] = seconds

    return {
        "story_id": story.get("story_id"),
        "title": _text(story.get("title")),
        "status": story.get("status"),
        "scene_count": len(records),
        "total_spoken_words": total_words,
        "total_duration_seconds": total_seconds,
        "characters": characters,
        "scenes": records,
        "warnings": warnings,
    }


def build_scene_breakdown(story_id: int) -> dict:
    """
    Load an approved story and return its scene breakdown.

    Raises:
        SceneBreakdownError: invalid id, story not found, database problem or
            a story that cannot be broken down.
        StoryNotApprovedError (a SceneBreakdownError): the story is a draft,
            rejected, failed or otherwise not allowed into production.
    """
    if not isinstance(story_id, int) or isinstance(story_id, bool) or story_id < 1:
        raise SceneBreakdownError("The story ID must be a positive whole number.")

    try:
        story = db.get_approved_story(story_id)
    except db.StoryNotApprovedError as exc:
        raise StoryNotApprovedError(str(exc)) from exc
    except db.DatabaseError as exc:
        logger.error("Could not load story %s for scene breakdown: %s", story_id, exc)
        raise SceneBreakdownError(f"Could not load the story: {exc}") from exc
    except Exception as exc:
        logger.error("Unexpected error loading story %s: %s", story_id, exc)
        raise SceneBreakdownError(f"Unexpected error while loading the story: {exc}") from exc
    if story is None:
        raise SceneBreakdownError(f"Story {story_id} does not exist.")

    breakdown = breakdown_story(story)
    logger.info(
        "Scene breakdown for story %s: %s scenes, %ss, %s warning(s)",
        story_id,
        breakdown["scene_count"],
        breakdown["total_duration_seconds"],
        len(breakdown["warnings"]),
    )
    return breakdown


# ---------------------------------------------------------------------------
# Command line check (read-only)
# ---------------------------------------------------------------------------
def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m core.scene_manager",
        description="Show the scene breakdown of an approved story (read-only).",
    )
    parser.add_argument("story_id", type=int, help="ID of an approved story")
    parser.add_argument("--scene", type=int, help="print the full prompts of this scene number")
    parser.add_argument("--json", action="store_true", help="print the whole breakdown as JSON")
    args = parser.parse_args(argv)

    try:
        breakdown = build_scene_breakdown(args.story_id)
    except SceneBreakdownError as exc:
        print(f"Cannot break down story {args.story_id}: {exc}")
        return 1

    if args.json:
        print(json.dumps(breakdown, ensure_ascii=False, indent=2))
        return 0

    if args.scene is not None:
        matches = [s for s in breakdown["scenes"] if s["scene_number"] == args.scene]
        if not matches:
            print(f"Story {args.story_id} has no scene {args.scene}.")
            return 1
        scene = matches[0]
        print(f"=== Scene {scene['scene_number']}: {scene['location']} ===")
        print(f"Duration: {scene['estimated_duration_seconds']}s")
        print(f"\n--- LANDSCAPE 16:9 PROMPT ---\n{scene['landscape_prompt']}")
        print(f"\n--- VERTICAL 9:16 PROMPT ---\n{scene['vertical_prompt']}")
        return 0

    print(f"Story {breakdown['story_id']}: {breakdown['title']} ({breakdown['status']})")
    print(
        f"{breakdown['scene_count']} scenes, {breakdown['total_spoken_words']} spoken words, "
        f"{breakdown['total_duration_seconds']}s total\n"
    )
    for scene in breakdown["scenes"]:
        names = ", ".join(c["name"] for c in scene["characters_present"]) or "(none)"
        print(
            f"Scene {scene['scene_number']:>2} | {scene['estimated_duration_seconds']:>3}s | "
            f"{scene['spoken_word_count']:>3} words | {scene['location']} | characters: {names}"
        )
    if breakdown["warnings"]:
        print("\nWarnings:")
        for message in breakdown["warnings"]:
            print(f" - {message}")
    print("\nUse --scene N to see the image prompts, or --json for everything.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
