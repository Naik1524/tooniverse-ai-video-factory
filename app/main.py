"""
Tooniverse - Your World of Cartoons!
Milestone 1: Local Dashboard (UI only, no AI integrations yet).

Run with:
    streamlit run app/main.py
"""

import streamlit as st
import sys
from pathlib import Path

# Streamlit runs from app/, so add the project root to find the database package.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from database import db
from core.production_manager import ProductionError, produce_story

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
APP_NAME = "Tooniverse"
APP_TAGLINE = "Your World of Cartoons!"
APP_VERSION = "0.1.0 (Milestone 1)"

PAGES = [
    "🏠 Dashboard",
    "🎬 Create Cartoon Episode",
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


PAGE_HANDLERS = {
    "🏠 Dashboard": page_dashboard,
    "🎬 Create Cartoon Episode": page_create_episode,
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