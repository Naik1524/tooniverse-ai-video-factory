"""
Tooniverse - Your World of Cartoons!
Milestone 1: Local Dashboard (UI only, no AI integrations yet).

Run with:
    streamlit run app/main.py
"""

import streamlit as st
import sys
from pathlib import Path
import copy
from datetime import datetime

# Streamlit runs from app/, so add the project root to find the database package.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from database import db
from core.production_manager import ProductionError, produce_story
from core import story_agent, story_review
from core import scene_manager, visual_production

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
APP_NAME = "Tooniverse"
APP_TAGLINE = "Your World of Cartoons!"
APP_VERSION = "0.1.0 (Milestone 1)"

PAGES = [
    "🏠 Dashboard",
    "🎬 Create Cartoon Episode",
    "✅ Story Review",
    "🎨 Visual Production",
    "📱 Create YouTube Short",
    "🧸 Manage Characters",
    "📜 Production History",
]

# Placeholder values - will be replaced with real database queries later.
PLACEHOLDER_STATS = {
    "Episodes Created": 0,
    "Shorts Created": 0,
    "Characters": 0,
    "Videos Published": 0,
}

PIPELINE_STAGES = [
    "Story",
    "Script",
    "Scenes",
    "Visuals",
    "Voice",
    "Music & SFX",
    "Subtitles",
    "Render",
    "Approve",
    "Publish",
]


# ---------------------------------------------------------------------------
# Styling
# ---------------------------------------------------------------------------
def apply_theme() -> None:
    """Inject custom dark-theme CSS."""
    st.markdown(
        """
        <style>
            .stApp {
                background: linear-gradient(160deg, #0b0f1a 0%, #111827 100%);
                color: #e5e7eb;
            }
            [data-testid="stSidebar"] {
                background-color: #0f1524;
                border-right: 1px solid #1f2937;
            }
            [data-testid="stHeader"] { background: transparent; }

            .brand-title {
                font-size: 2.6rem;
                font-weight: 800;
                margin: 0;
                background: linear-gradient(90deg, #fbbf24, #f472b6, #60a5fa);
                -webkit-background-clip: text;
                -webkit-text-fill-color: transparent;
            }
            .brand-tagline {
                color: #9ca3af;
                font-size: 1.05rem;
                margin-top: 0;
                margin-bottom: 1.2rem;
            }
            .sidebar-brand {
                font-size: 1.6rem;
                font-weight: 800;
                color: #fbbf24;
                margin-bottom: 0;
            }
            .sidebar-tagline {
                color: #9ca3af;
                font-size: 0.85rem;
                margin-bottom: 1rem;
            }
            .stat-card {
                background: #161d2f;
                border: 1px solid #263046;
                border-radius: 14px;
                padding: 1.1rem 1.2rem;
                text-align: center;
            }
            .stat-value {
                font-size: 2.1rem;
                font-weight: 700;
                color: #fbbf24;
                line-height: 1.1;
            }
            .stat-label {
                color: #9ca3af;
                font-size: 0.9rem;
                margin-top: 0.3rem;
            }
            .stage-chip {
                display: inline-block;
                background: #1b2440;
                border: 1px solid #2b3858;
                color: #cbd5e1;
                border-radius: 999px;
                padding: 0.25rem 0.8rem;
                margin: 0.2rem 0.25rem 0.2rem 0;
                font-size: 0.85rem;
            }
            .info-box {
                background: #161d2f;
                border-left: 4px solid #60a5fa;
                border-radius: 8px;
                padding: 0.8rem 1rem;
                color: #cbd5e1;
                margin-bottom: 1rem;
            }
        </style>
        """,
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------------------
# Reusable components
# ---------------------------------------------------------------------------
def render_brand_header() -> None:
    st.markdown(f'<p class="brand-title">🎨 {APP_NAME}</p>', unsafe_allow_html=True)
    st.markdown(f'<p class="brand-tagline">{APP_TAGLINE}</p>', unsafe_allow_html=True)


def render_page_header(title: str, description: str) -> None:
    st.header(title)
    st.markdown(f'<div class="info-box">{description}</div>', unsafe_allow_html=True)


def render_stat_card(label: str, value: int) -> None:
    st.markdown(
        f"""
        <div class="stat-card">
            <div class="stat-value">{value}</div>
            <div class="stat-label">{label}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_stats() -> None:
    columns = st.columns(len(PLACEHOLDER_STATS))
    for column, (label, value) in zip(columns, PLACEHOLDER_STATS.items()):
        with column:
            render_stat_card(label, value)
    st.caption("Placeholder values - real statistics will appear once production starts.")


def render_pipeline() -> None:
    chips = "".join(
        f'<span class="stage-chip">{index}. {stage}</span>'
        for index, stage in enumerate(PIPELINE_STAGES, start=1)
    )
    st.markdown(chips, unsafe_allow_html=True)


def render_sidebar() -> str:
    """Draw the sidebar and return the selected page name."""
    with st.sidebar:
        st.markdown(f'<p class="sidebar-brand">🎨 {APP_NAME}</p>', unsafe_allow_html=True)
        st.markdown(f'<p class="sidebar-tagline">{APP_TAGLINE}</p>', unsafe_allow_html=True)
        st.divider()
        selected = st.radio("Navigation", PAGES, label_visibility="collapsed")
        st.divider()
        st.caption(f"Version {APP_VERSION}")
        st.caption("Status: Local mode - no AI providers connected")
    return selected


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
def page_dashboard() -> None:
    render_brand_header()
    st.subheader("Production Overview")
    render_stats()
    st.write("")
    st.subheader("Production Pipeline")
    render_pipeline()
    st.write("")
    st.subheader("Getting Started")
    st.markdown(
        """
        1. Use **Manage Characters** to define your original characters.
        2. Use **Create Cartoon Episode** to plan a 4-5 minute episode.
        3. Use **Create YouTube Short** to plan a vertical Short.
        4. Review everything in **Production History**.
        """
    )
    st.info("Nothing is ever published to YouTube without your explicit approval.")


def page_create_episode() -> None:
    render_page_header(
        "🎬 Create Cartoon Episode",
        "Generate an original Hinglish cartoon story of about 4-5 minutes. "
        "The story is saved automatically as a draft.",
    )

    # The result lives in session state so it survives reruns.
    # Generation only happens when the button is clicked.
    if st.button("✨ Generate Original Episode", type="primary"):
        st.session_state.pop("episode_error", None)
        try:
            with st.spinner("Writing your story... this can take up to a minute."):
                st.session_state["episode_result"] = produce_story()
        except ProductionError as exc:
            st.session_state.pop("episode_result", None)
            st.session_state["episode_error"] = str(exc)
        except Exception as exc:  # last-resort safety net so the page never crashes
            st.session_state.pop("episode_result", None)
            st.session_state["episode_error"] = f"Unexpected error: {exc}"

    error = st.session_state.get("episode_error")
    if error:
        st.error(f"Could not create the episode. {error}")

    story = st.session_state.get("episode_result")
    if not story:
        if not error:
            st.info("Click the button to generate your first original episode.")
        return

    st.success("Episode generated and saved as a draft.")
    st.subheader(story["title"])
    st.caption(f"Topic: {story['topic']}  |  Genre: {story['genre']}")

    minutes, seconds = divmod(story["estimated_duration_seconds"], 60)
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Story ID", story["story_id"])
    col2.metric("Spoken Words", story["spoken_word_count"])
    col3.metric("Est. Duration", f"{minutes}m {seconds:02d}s")
    col4.metric("Status", story["status"].replace("_", " ").title())

    st.markdown(f"**Moral:** {story['moral']}")
    st.markdown(f"**Summary:** {story['summary']}")

    st.markdown("#### Characters")
    for character in story["characters"]:
        with st.expander(f"🧸 {character['name']} - {character['role']}"):
            st.markdown(f"**Visual description:** {character['visual_description']}")
            st.markdown(f"**Personality:** {character['personality']}")

    st.markdown(f"#### Scenes ({len(story['scenes'])})")
    for scene in story["scenes"]:
        label = f"Scene {scene['scene_number']}"
        if scene["location"]:
            label += f" - {scene['location']}"
        with st.expander(f"🎞️ {label}"):
            st.markdown(f"**Visual:** {scene['description']}")
            st.markdown(f"**Narration:** {scene['narration']}")
            if scene["dialogues"]:
                st.markdown("**Dialogues:**")
                for dialogue in scene["dialogues"]:
                    st.markdown(f"- **{dialogue['character']}:** {dialogue['line']}")


def page_create_short() -> None:
    render_page_header(
        "📱 Create YouTube Short",
        "Plan a vertical (9:16) Short, up to 60 seconds long.",
    )
    with st.form("short_form"):
        st.text_input("Short title", placeholder="e.g. Chintu ki Funny Galti")
        st.text_area(
            "Short idea",
            placeholder="Describe the quick story or joke...",
            height=110,
        )
        col1, col2 = st.columns(2)
        with col1:
            st.selectbox("Style", ["Funny", "Moral", "Cliffhanger", "Fun Fact"])
        with col2:
            st.slider("Target length (seconds)", 15, 60, 30, 5)
        st.multiselect("Characters", [], placeholder="No characters created yet")
        submitted = st.form_submit_button("Generate Short")
    if submitted:
        st.warning("Generation is not available yet. AI integrations arrive in a later milestone.")

def page_manage_characters() -> None:
    render_page_header(
        "🧸 Manage Characters",
        "Create and manage original characters so they look consistent in every scene.",
    )

    max_name_length = 50

    # Show a message left by the previous action (survives st.rerun()).
    flash = st.session_state.pop("char_flash", None)
    if flash:
        kind, message = flash
        if kind == "success":
            st.success(message)
        else:
            st.error(message)

    try:
        characters = db.get_all_characters()
    except db.DatabaseError as exc:
        st.error(f"Could not load characters: {exc}")
        characters = []

    tab_list, tab_new = st.tabs(["Character Library", "Add New Character"])

    # ---------------------------- View / Edit / Delete ----------------------------
    with tab_list:
        st.caption(f"Total characters: {len(characters)}")
        if not characters:
            st.info("No characters yet. Add your first character in the next tab.")

        for character in characters:
            cid = character["character_id"]
            title = f"{character['name']} — {character['role'] or 'No role set'}"

            with st.expander(title):
                with st.form(f"edit_form_{cid}"):
                    name = st.text_input(
                        "Character name", value=character["name"], key=f"edit_name_{cid}"
                    )
                    role = st.text_input(
                        "Role", value=character["role"], key=f"edit_role_{cid}"
                    )
                    visual = st.text_area(
                        "Visual description",
                        value=character["visual_description"],
                        height=110,
                        key=f"edit_visual_{cid}",
                    )
                    personality = st.text_area(
                        "Personality",
                        value=character["personality"],
                        height=80,
                        key=f"edit_personality_{cid}",
                    )
                    save_clicked = st.form_submit_button("Save Changes")

                if save_clicked:
                    clean_name = name.strip()
                    if not clean_name:
                        st.error("Character name cannot be empty.")
                    elif len(clean_name) > max_name_length:
                        st.error(f"Character name must be {max_name_length} characters or fewer.")
                    else:
                        try:
                            updated = db.update_character(
                                cid, clean_name, role, visual, personality
                            )
                        except db.DatabaseError as exc:
                            st.error(f"Could not update character: {exc}")
                        else:
                            if updated:
                                st.session_state["char_flash"] = (
                                    "success",
                                    f"Character '{clean_name}' updated successfully.",
                                )
                                st.rerun()
                            else:
                                st.error("This character no longer exists.")

                st.caption(
                    f"Created: {character['created_at']}  |  Updated: {character['updated_at']}"
                )
                st.divider()

                confirm = st.checkbox(
                    "Yes, I want to delete this character", key=f"confirm_delete_{cid}"
                )
                if st.button("🗑️ Delete Character", key=f"delete_{cid}", disabled=not confirm):
                    try:
                        deleted = db.delete_character(cid)
                    except db.DatabaseError as exc:
                        st.error(f"Could not delete character: {exc}")
                    else:
                        if deleted:
                            st.session_state["char_flash"] = (
                                "success",
                                f"Character '{character['name']}' deleted.",
                            )
                            st.rerun()
                        else:
                            st.error("This character no longer exists.")

    # --------------------------------- Add new ---------------------------------
    with tab_new:
        # The version number changes after each successful save, which gives the
        # form fresh empty fields. Fields stay filled if validation fails.
        version = st.session_state.get("char_form_version", 0)

        with st.form(f"add_form_{version}"):
            name = st.text_input(
                "Character name *", placeholder="e.g. Chintu", key=f"add_name_{version}"
            )
            role = st.text_input(
                "Role",
                placeholder="e.g. Curious little explorer",
                key=f"add_role_{version}",
            )
            visual = st.text_area(
                "Visual description",
                placeholder="Colors, clothes, face, size, special features...",
                height=110,
                key=f"add_visual_{version}",
            )
            personality = st.text_area(
                "Personality",
                placeholder="Brave, funny, loves mangoes...",
                height=80,
                key=f"add_personality_{version}",
            )
            add_clicked = st.form_submit_button("Save Character")

        if add_clicked:
            clean_name = name.strip()
            if not clean_name:
                st.error("Character name cannot be empty.")
            elif len(clean_name) > max_name_length:
                st.error(f"Character name must be {max_name_length} characters or fewer.")
            else:
                try:
                    db.add_character(clean_name, role, visual, personality)
                except db.DatabaseError as exc:
                    st.error(f"Could not save character: {exc}")
                else:
                    st.session_state["char_form_version"] = version + 1
                    st.session_state["char_flash"] = (
                        "success",
                        f"Character '{clean_name}' saved successfully.",
                    )
                    st.rerun()



def page_production_history() -> None:
    render_page_header(
        "📜 Production History",
        "Track every episode and Short, its status and its publishing details.",
    )
    st.dataframe(
        {
            "Title": [],
            "Type": [],
            "Status": [],
            "Created": [],
            "YouTube URL": [],
        },
        hide_index=True,
    )
    st.info("No productions yet. Created episodes and Shorts will be listed here.")


# ---------------------------------------------------------------------------
# Story Review page
# ---------------------------------------------------------------------------
# Session-state keys used only by the Story Review page.
_REVIEW_DRAFTS = "review_drafts"  # {story_id: {field: typed text}} - unsaved edits
_REVIEW_VERSIONS = "review_versions"  # {story_id: int} - bumped after a save/approve
_REVIEW_SELECTED = "review_selected_id"  # the story chosen in the selector
_REVIEW_SELECT_KEY = "review_story_select"  # widget key of the selector
_REVIEW_SEEN = "review_seen_status"  # {story_id: status last shown on screen}
_REVIEW_FLASH = "review_flash"  # one-time success message


def _review_text(value) -> str:
    return "" if value is None else str(value)


def _review_scenes(story: dict) -> list:
    scenes = story.get("scenes")
    return scenes if isinstance(scenes, list) else []


def _review_dialogues(scene: dict) -> list:
    dialogues = scene.get("dialogues")
    return dialogues if isinstance(dialogues, list) else []


def _review_saved_values(story: dict) -> dict:
    """Flatten the editable text of a story into {field name: text}."""
    values = {
        "title": _review_text(story.get("title")),
        "moral": _review_text(story.get("moral")),
        "summary": _review_text(story.get("summary")),
    }
    for i, scene in enumerate(_review_scenes(story)):
        if not isinstance(scene, dict):
            continue
        values[f"s{i}_description"] = _review_text(scene.get("description"))
        values[f"s{i}_narration"] = _review_text(scene.get("narration"))
        for j, line in enumerate(_review_dialogues(scene)):
            if isinstance(line, dict):
                values[f"s{i}_d{j}"] = _review_text(line.get("line"))
    return values


def _review_apply_values(story: dict, values: dict) -> dict:
    """Return a copy of the story with the typed text put back in place."""
    edited = copy.deepcopy(story)
    edited["title"] = values["title"]
    edited["moral"] = values["moral"]
    edited["summary"] = values["summary"]
    for i, scene in enumerate(_review_scenes(edited)):
        if not isinstance(scene, dict):
            continue
        scene["description"] = values[f"s{i}_description"]
        scene["narration"] = values[f"s{i}_narration"]
        for j, line in enumerate(_review_dialogues(scene)):
            if isinstance(line, dict):
                line["line"] = values[f"s{i}_d{j}"]
    return edited


def _review_key(story_id: int, version_tag, field: str) -> str:
    return f"rv_{story_id}_{version_tag}_{field}"


def _review_remember(story_id: int, field: str, widget_key: str) -> None:
    """
    on_change callback: copy the typed text into the draft store.

    Streamlit deletes the value of a widget that is not drawn in a run (for
    example when another page is open). Callbacks run before the page script,
    so the text is safe in the draft store even if the page is switched in
    the same moment the text box is committed.
    """
    drafts = st.session_state.setdefault(_REVIEW_DRAFTS, {})
    drafts.setdefault(story_id, {})[field] = st.session_state[widget_key]


def _review_remember_selection() -> None:
    """on_change callback for the story selector."""
    st.session_state[_REVIEW_SELECTED] = st.session_state[_REVIEW_SELECT_KEY]


def _review_do(story_id: int, action, success_message: str, reset_editor: bool) -> None:
    """
    Run one review action.

    On success: show the message after a rerun. If reset_editor is True the
    story's draft is cleared and its widget version is bumped, so the editor
    reloads from SQLite. On failure: show the error and keep everything typed.
    """
    try:
        result = action()
    except story_review.StoryReviewError as exc:
        st.error(str(exc))
        return
    if isinstance(result, dict) and result.get("status"):
        # Our own change, so it must not be reported as a surprise next time.
        st.session_state.setdefault(_REVIEW_SEEN, {})[story_id] = result["status"]
    if reset_editor:
        st.session_state.setdefault(_REVIEW_DRAFTS, {}).pop(story_id, None)
        versions = st.session_state.setdefault(_REVIEW_VERSIONS, {})
        versions[story_id] = versions.get(story_id, 0) + 1
    st.session_state[_REVIEW_FLASH] = success_message
    st.rerun()


def _format_duration(seconds) -> str:
    minutes, secs = divmod(int(seconds or 0), 60)
    return f"{minutes}m {secs:02d}s"


def _format_created(timestamp) -> str:
    """Stored UTC time shown in the computer's local time."""
    try:
        return datetime.fromisoformat(timestamp).astimezone().strftime("%d %b %Y, %H:%M")
    except (TypeError, ValueError):
        return _review_text(timestamp)


def page_story_review() -> None:
    render_page_header(
        "✅ Story Review",
        "Review, edit, approve or reject saved stories. "
        "Only approved stories can move on to visual production.",
    )

    flash = st.session_state.pop(_REVIEW_FLASH, None)
    if flash:
        st.success(flash)

    # ------------------------------ Story list ------------------------------
    try:
        stories = story_review.list_stories()
    except story_review.StoryReviewError as exc:
        st.error(str(exc))
        return
    if not stories:
        st.info("No saved stories yet. Generate one on the Create Cartoon Episode page.")
        return

    st.dataframe(
        [
            {
                "ID": item["story_id"],
                "Title": item["title"],
                "Status": item["status"].replace("_", " ").title(),
                "Words": item["spoken_word_count"],
                "Duration": _format_duration(item["estimated_duration_seconds"]),
                "Created": _format_created(item["created_at"]),
            }
            for item in stories
        ],
        hide_index=True,
    )

    ids = [item["story_id"] for item in stories]
    # The option text never changes when a story is edited, approved or rejected.
    # (If it did, the browser would treat the selector as a new widget and jump
    # back to the first story.) Titles and statuses are in the table above.
    labels = {
        item["story_id"]: f"Story #{item['story_id']} · created {_format_created(item['created_at'])}"
        for item in stories
    }
    # The selector has a fixed key and no index argument, so its identity never
    # changes. Its value is filled from the remembered choice when it is missing.
    remembered = st.session_state.get(_REVIEW_SELECTED)
    if st.session_state.get(_REVIEW_SELECT_KEY) not in ids:
        st.session_state[_REVIEW_SELECT_KEY] = remembered if remembered in ids else ids[0]
    story_id = st.selectbox(
        "Select a story",
        ids,
        format_func=lambda value: labels[value],
        key=_REVIEW_SELECT_KEY,
        on_change=_review_remember_selection,
    )
    st.session_state[_REVIEW_SELECTED] = story_id

    try:
        saved = story_review.load_story(story_id)
    except story_review.StoryReviewError as exc:
        st.error(str(exc))
        return

    status = saved["status"]
    editable = story_review.is_editable(saved)

    # Tell the user if the status changed behind their back (another tab, say).
    seen = st.session_state.setdefault(_REVIEW_SEEN, {})
    previous_status = seen.get(story_id)
    if previous_status is not None and previous_status != status:
        st.warning(
            f"This story's status changed from '{previous_status}' to '{status}' "
            "since you last looked at it (for example in another browser tab)."
        )
    seen[story_id] = status

    # ------------- Editor state: draft store + versioned widget keys -------------
    version = st.session_state.get(_REVIEW_VERSIONS, {}).get(story_id, 0)
    draft = st.session_state.get(_REVIEW_DRAFTS, {}).get(story_id, {})
    if draft and not editable:
        # Never show unsaved text inside a locked story, and never drop it silently.
        st.warning(
            f"Your earlier unsaved edits could not be saved because this story is now "
            f"'{status}'. They are not shown."
        )
        st.session_state[_REVIEW_DRAFTS].pop(story_id, None)
        draft = {}
    # Locked stories use their own widget keys, so they always show the saved text.
    version_tag = f"{version}" if editable else f"{version}L"
    saved_values = _review_saved_values(saved)

    # Fill any widget that has no value yet: unsaved draft first, else saved text.
    for field, text in saved_values.items():
        key = _review_key(story_id, version_tag, field)
        if key not in st.session_state:
            st.session_state[key] = draft.get(field, text)

    # What is typed right now (read before the widgets below are drawn).
    typed = {
        field: st.session_state[_review_key(story_id, version_tag, field)]
        for field in saved_values
    }
    edited = _review_apply_values(saved, typed)
    unsaved = story_review.has_unsaved_changes(saved, edited)

    def _widget(field: str) -> dict:
        key = _review_key(story_id, version_tag, field)
        return {
            "key": key,
            "disabled": not editable,
            "on_change": _review_remember,
            "args": (story_id, field, key),
        }

    # ------------------------------ Status banner ------------------------------
    if status == "draft":
        st.info("Draft: you can edit, approve or reject this story.")
    elif status == "rejected":
        st.warning("Rejected: you can still edit it. Reopen it as a draft to approve it.")
    elif status == "approved":
        st.success("Approved: ready for visual production. The content is locked.")
    else:
        st.info(f"Status '{status.replace('_', ' ')}': the content is locked.")

    # ------------------------------ Live counts ------------------------------
    counts = story_review.preview_counts(edited)
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Story ID", saved["story_id"])
    if counts is None:
        col2.metric("Spoken Words", "-")
        col3.metric("Est. Duration", "-")
    else:
        words, seconds = counts
        change = words - int(saved.get("spoken_word_count") or 0)
        col2.metric("Spoken Words", words, delta=change if change else None)
        col3.metric("Est. Duration", _format_duration(seconds))
    col4.metric("Status", status.replace("_", " ").title())
    st.caption(
        f"Allowed: {story_agent.MIN_SPOKEN_WORDS}-{story_agent.MAX_SPOKEN_WORDS} spoken words "
        "(narration + dialogue). Visual descriptions are not counted. "
        "Counts update when you click outside a text box."
    )

    # ------------------------------ Validation messages ------------------------------
    saved_problem = story_review.get_validation_problem(saved)
    if editable:
        problem = story_review.get_edit_problem(saved, edited)
        if unsaved:
            st.warning("You have unsaved changes. Save them before approving the story.")
        if problem:
            st.warning(f"Validation problem: {problem}")
        elif unsaved:
            st.success("The edited text passes all validation checks and can be saved.")
        else:
            st.success("The saved story passes all validation checks.")

    # ------------------------------ Actions ------------------------------
    prefix = f"rv_{story_id}_{version}"
    if status == "draft":
        save_col, approve_col, reject_col = st.columns(3)
        save_clicked = save_col.button(
            "💾 Save Changes", type="primary", disabled=not unsaved, key=f"{prefix}_save"
        )
        approve_blocked = unsaved or saved_problem is not None
        approve_clicked = approve_col.button(
            "✅ Approve Story", disabled=approve_blocked, key=f"{prefix}_approve"
        )
        reject_clicked = reject_col.button("❌ Reject Story", key=f"{prefix}_reject")

        if unsaved:
            st.caption("Approval is disabled until your changes are saved.")
        elif saved_problem:
            st.caption(f"Approval is disabled: {saved_problem}")

        if save_clicked:
            _review_do(
                story_id,
                lambda: story_review.save_story_edits(story_id, edited),
                "Changes saved. The word count and duration were recalculated.",
                reset_editor=True,
            )
        if approve_clicked:
            _review_do(
                story_id,
                lambda: story_review.approve_story(story_id, edited),
                "Story approved.",
                reset_editor=True,
            )
        if reject_clicked:
            # Unsaved text is kept: the draft store and widget keys are not reset.
            _review_do(
                story_id,
                lambda: story_review.reject_story(story_id),
                "Story rejected.",
                reset_editor=False,
            )
    elif status == "rejected":
        save_col, reopen_col = st.columns(2)
        save_clicked = save_col.button(
            "💾 Save Changes", type="primary", disabled=not unsaved, key=f"{prefix}_save"
        )
        reopen_clicked = reopen_col.button("↩️ Reopen as Draft", key=f"{prefix}_reopen")

        if save_clicked:
            _review_do(
                story_id,
                lambda: story_review.save_story_edits(story_id, edited),
                "Changes saved. The word count and duration were recalculated.",
                reset_editor=True,
            )
        if reopen_clicked:
            # Unsaved text is kept: the draft store and widget keys are not reset.
            _review_do(
                story_id,
                lambda: story_review.reopen_story(story_id),
                "Story reopened as a draft.",
                reset_editor=False,
            )

    # ------------------------------ Editor ------------------------------
    st.markdown("#### Story")
    st.text_input("Title", **_widget("title"))
    st.text_area("Moral", height=80, **_widget("moral"))
    st.text_area("Summary", height=100, **_widget("summary"))
    st.caption(
        f"Topic: {_review_text(saved.get('topic'))}  |  Genre: {_review_text(saved.get('genre'))}"
        "  (locked)"
    )

    st.markdown("#### Characters (locked)")
    for c, character in enumerate(saved.get("characters") or []):
        if not isinstance(character, dict):
            continue
        name = _review_text(character.get("name"))
        role = _review_text(character.get("role"))
        # A fixed key keeps an expander open or closed as you left it, even when
        # messages appear or disappear above it.
        with st.expander(
            f"🧸 {name} - {role}" if role else f"🧸 {name}", key=f"rv_{story_id}_char{c}"
        ):
            st.markdown(f"**Visual description:** {_review_text(character.get('visual_description'))}")
            st.markdown(f"**Personality:** {_review_text(character.get('personality'))}")

    scenes = _review_scenes(saved)
    st.markdown(f"#### Scenes ({len(scenes)})")
    for i, scene in enumerate(scenes):
        if not isinstance(scene, dict):
            continue
        # The label never changes while you type, so the expander stays open.
        label = f"Scene {scene.get('scene_number', i + 1)}"
        if scene.get("location"):
            label += f" - {scene['location']}"
        with st.expander(f"🎞️ {label}", expanded=(i == 0), key=f"rv_{story_id}_scene{i}"):
            st.text_area("Visual description", height=100, **_widget(f"s{i}_description"))
            st.text_area("Narration", height=110, **_widget(f"s{i}_narration"))
            for j, line in enumerate(_review_dialogues(scene)):
                if isinstance(line, dict):
                    speaker = _review_text(line.get("character")) or "Speaker"
                    st.text_input(f"{speaker} says", **_widget(f"s{i}_d{j}"))


# ---------------------------------------------------------------------------
# Visual Production page (read-only: no images are generated here)
# ---------------------------------------------------------------------------
# Session-state keys used only by the Visual Production page.
_VP_STORY_KEY = "vp_story_select"  # widget key of the story selector
_VP_STORY_ID = "vp_story_id"  # the story chosen in the selector
_VP_SCENES = "vp_scene_numbers"  # {story_id: scene number chosen for that story}
_VP_TABS_KEY = "vp_prompt_tabs"

_VP_GENERATE_TEXT = "🖼️ Generate image (coming in a later milestone)"


def _vp_remember_story() -> None:
    """on_change callback for the story selector."""
    st.session_state[_VP_STORY_ID] = st.session_state[_VP_STORY_KEY]


def _vp_remember_scene(story_id: int, widget_key: str) -> None:
    """on_change callback for the scene selector (one remembered scene per story)."""
    st.session_state.setdefault(_VP_SCENES, {})[story_id] = st.session_state[widget_key]


def _vp_placeholder(aspect_css: str, ratio_text: str, max_width: str) -> None:
    """A dashed box where the generated image will appear later. Pure HTML, no image."""
    st.markdown(
        f'<div style="aspect-ratio:{aspect_css}; max-width:{max_width}; width:100%; '
        "border:2px dashed rgba(150,150,150,0.7); border-radius:12px; display:flex; "
        "flex-direction:column; align-items:center; justify-content:center; "
        'text-align:center; padding:12px; margin:8px 0;">'
        "<div style=\"font-size:2rem;\">🖼️</div>"
        f"<div><b>Image preview ({ratio_text})</b></div>"
        "<div style=\"opacity:0.75;\">No image has been generated yet.</div>"
        "</div>",
        unsafe_allow_html=True,
    )


def page_visual_production() -> None:
    render_page_header(
        "🎨 Visual Production",
        "Review the scene breakdown and image prompts of stories that are ready for "
        "visual production. This page only shows information: it does not generate images.",
    )

    # ------------------------------ Eligible stories ------------------------------
    try:
        stories = visual_production.list_eligible_stories()
    except visual_production.VisualProductionError as exc:
        st.error(str(exc))
        return
    if not stories:
        st.info(
            "No stories are ready for visual production yet. Approve a story on the "
            "Story Review page first."
        )
        return

    ids = [item["story_id"] for item in stories]
    # The option text never changes (no title or status), so the selector keeps its
    # identity in the browser. The title is shown below the selector instead.
    labels = {
        item["story_id"]: f"Story #{item['story_id']} · created {_format_created(item['created_at'])}"
        for item in stories
    }
    remembered = st.session_state.get(_VP_STORY_ID)
    if st.session_state.get(_VP_STORY_KEY) not in ids:
        st.session_state[_VP_STORY_KEY] = remembered if remembered in ids else ids[0]
    story_id = st.selectbox(
        "Select a story",
        ids,
        format_func=lambda value: labels[value],
        key=_VP_STORY_KEY,
        on_change=_vp_remember_story,
    )
    st.session_state[_VP_STORY_ID] = story_id

    # ------------------------------ Scene breakdown ------------------------------
    try:
        breakdown = scene_manager.build_scene_breakdown(story_id)
    except scene_manager.StoryNotApprovedError as exc:
        st.warning(f"This story can no longer enter production. {exc}")
        return
    except scene_manager.SceneBreakdownError as exc:
        st.error(f"Could not break this story into scenes. {exc}")
        return

    st.subheader(breakdown["title"])
    st.caption(f"Story #{story_id}")
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Scenes", breakdown["scene_count"])
    col2.metric("Est. Duration", _format_duration(breakdown["total_duration_seconds"]))
    col3.metric("Spoken Words", breakdown["total_spoken_words"])
    col4.metric("Status", str(breakdown["status"]).replace("_", " ").title())

    warnings = breakdown["warnings"]
    if warnings:
        with st.expander(f"⚠️ Warnings ({len(warnings)})", key=f"vp_{story_id}_warnings"):
            for message in warnings:
                st.markdown(f"- {message}")

    st.markdown("#### Scenes")
    st.dataframe(visual_production.scene_table_rows(breakdown), hide_index=True)

    # ------------------------------ Scene selection ------------------------------
    scenes = breakdown["scenes"]
    numbers = [scene["scene_number"] for scene in scenes]
    scene_labels = {
        scene["scene_number"]: (
            f"Scene {scene['scene_number']} · {scene['location']}"
            if scene["location"]
            else f"Scene {scene['scene_number']}"
        )
        for scene in scenes
    }
    scene_key = f"vp_scene_{story_id}"
    remembered_scene = st.session_state.get(_VP_SCENES, {}).get(story_id)
    if st.session_state.get(scene_key) not in numbers:
        st.session_state[scene_key] = remembered_scene if remembered_scene in numbers else numbers[0]
    scene_number = st.selectbox(
        "Select a scene",
        numbers,
        format_func=lambda value: scene_labels[value],
        key=scene_key,
        on_change=_vp_remember_scene,
        args=(story_id, scene_key),
    )
    st.session_state.setdefault(_VP_SCENES, {})[story_id] = scene_number
    scene = next(item for item in scenes if item["scene_number"] == scene_number)

    # ------------------------------ Scene details ------------------------------
    status = visual_production.scene_status(scene)
    st.markdown(f"#### Scene {scene['scene_number']}")
    if scene["location"]:
        st.caption(f"Location: {scene['location']}")
    d1, d2, d3, d4 = st.columns(4)
    d1.metric("Duration", f"{scene['estimated_duration_seconds']}s")
    d2.metric("Spoken Words", scene["spoken_word_count"])
    d3.metric("Prompts", status["prompts"])
    d4.metric("Image", status["image"])

    scene_warnings = [m for m in warnings if m.startswith(f"Scene {scene['scene_number']}:")]
    for message in scene_warnings:
        st.warning(message)

    st.markdown("**Original scene description**")
    st.write(scene["description"])
    with st.expander("🗣️ Narration and dialogue", key=f"vp_{story_id}_{scene_number}_speech"):
        st.markdown(f"**Narration:** {scene['narration']}")
        for line in scene["dialogues"]:
            st.markdown(f"- **{line['character']}:** {line['line']}")
        if not scene["dialogues"]:
            st.caption("This scene has narration only.")

    st.markdown("**Characters in this scene**")
    if not scene["characters_present"]:
        st.info(
            "No character was identified in this scene. The image prompts describe the "
            "environment only."
        )
    for index, character in enumerate(scene["characters_present"]):
        title = f"🧸 {character['name']}"
        if character["role"]:
            title += f" - {character['role']}"
        with st.expander(title, key=f"vp_{story_id}_{scene_number}_char{index}"):
            st.markdown(f"**Visual description:** {character['visual_description']}")
            st.markdown(f"**Personality:** {character['personality']}")
            st.caption("Detected from: " + ", ".join(character["sources"]))

    # ------------------------------ Prompts and previews ------------------------------
    st.markdown("#### Image prompts")
    tab_landscape, tab_vertical = st.tabs(
        ["Landscape 16:9", "Vertical 9:16"], key=_VP_TABS_KEY
    )
    with tab_landscape:
        st.caption("For long-form episodes (1920x1080).")
        st.code(scene["landscape_prompt"], language=None, wrap_lines=True)
        _vp_placeholder("16 / 9", "16:9", "720px")
        st.button(
            _VP_GENERATE_TEXT,
            disabled=True,
            key=f"vp_{story_id}_{scene_number}_generate_landscape",
        )
    with tab_vertical:
        st.caption("For YouTube Shorts (1080x1920).")
        st.code(scene["vertical_prompt"], language=None, wrap_lines=True)
        _vp_placeholder("9 / 16", "9:16", "300px")
        st.button(
            _VP_GENERATE_TEXT,
            disabled=True,
            key=f"vp_{story_id}_{scene_number}_generate_vertical",
        )
    st.caption("No images are generated in this version. Nothing on this page is saved.")


PAGE_HANDLERS = {
    "🏠 Dashboard": page_dashboard,
    "🎬 Create Cartoon Episode": page_create_episode,
    "✅ Story Review": page_story_review,
    "🎨 Visual Production": page_visual_production,
    "📱 Create YouTube Short": page_create_short,
    "🧸 Manage Characters": page_manage_characters,
    "📜 Production History": page_production_history,
}


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def main() -> None:
    st.set_page_config(
        page_title=f"{APP_NAME} - {APP_TAGLINE}",
        page_icon="🎨",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    apply_theme()
    selected_page = render_sidebar()
    PAGE_HANDLERS[selected_page]()


main()