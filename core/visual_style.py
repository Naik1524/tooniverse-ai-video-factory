"""
Tooniverse - central visual style configuration (core/visual_style.py).

This is the ONE place where the look of every Tooniverse image is defined.
Image prompts are built from these constants (see core/scene_manager.py), so
changing the style here changes every future prompt. Do not copy these
sentences into other files.

There is no code here that calls an AI service or generates images.
"""

from dataclasses import dataclass

# ---------------------------------------------------------------------------
# Global look
# ---------------------------------------------------------------------------
STYLE_NAME = "Tooniverse 3D"

GLOBAL_STYLE = (
    "Original, colourful, high-quality 3D animated cartoon style. "
    "Expressive characters with consistent facial features, proportions, "
    "colours and clothing. Cinematic lighting, rich detail, a warm and "
    "inviting colour palette, detailed child-friendly environments, soft "
    "depth of field and a polished 3D render."
)

# Rules that apply to every image.
ORIGINALITY_RULES = (
    "Entirely original design: do not imitate any specific animation studio, "
    "film, TV show or existing character. No logos, watermarks or readable text."
)

AUDIENCE_RULES = (
    "Child-friendly and safe for young audiences: nothing scary, violent or "
    "inappropriate."
)

# Used when a scene has no identified character.
NO_CHARACTERS_RULE = (
    "Characters: none. Show only the environment and do not add any people, "
    "animals or other characters."
)

CHARACTER_CONSISTENCY_RULE = (
    "Characters in this scene (draw each one exactly as described, with the "
    "same face, proportions, colours and clothing in every image):"
)

# Short, fixed pose/expression wording (no AI is used to choose it).
SPEAKING_POSE = (
    "speaking, mouth open mid-sentence, with animated, expressive gestures"
)
LISTENING_POSE = "present in the scene, attentively reacting to what is happening"


# ---------------------------------------------------------------------------
# Output formats
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class AspectFormat:
    """How an image is framed for one output format."""

    key: str  # "landscape" or "vertical"
    ratio: str  # e.g. "16:9"
    width: int
    height: int
    orientation: str  # words used in the prompt
    composition: str  # how to frame the picture
    placement: str  # how to arrange the characters


LANDSCAPE = AspectFormat(
    key="landscape",
    ratio="16:9",
    width=1920,
    height=1080,
    orientation="wide landscape",
    composition=(
        "Wide cinematic 16:9 shot. Show the full environment with clear depth "
        "from foreground to background, using the width of the frame for "
        "scenery and storytelling details."
    ),
    placement=(
        "Arrange the characters side by side across the width of the frame "
        "with space between them, all fully visible and clearly interacting "
        "with each other or the action."
    ),
)

VERTICAL = AspectFormat(
    key="vertical",
    ratio="9:16",
    width=1080,
    height=1920,
    orientation="tall vertical (portrait)",
    composition=(
        "Tall 9:16 portrait composition for phone screens. Build the "
        "environment as vertical layers (ground, middle, sky) and keep the "
        "main subject and key action in the middle of the frame, leaving the "
        "top and bottom edges free of important detail."
    ),
    placement=(
        "Stack the characters in depth, close together and centred: nearer "
        "characters in the lower foreground, others behind and slightly "
        "higher, all fully visible from head to toe."
    ),
)

ASPECT_FORMATS = {LANDSCAPE.key: LANDSCAPE, VERTICAL.key: VERTICAL}


def get_aspect_format(key: str) -> AspectFormat:
    """Return the AspectFormat for 'landscape' or 'vertical'."""
    try:
        return ASPECT_FORMATS[key]
    except KeyError:
        raise ValueError(
            f"Unknown format '{key}'. Use one of: {', '.join(ASPECT_FORMATS)}."
        ) from None
