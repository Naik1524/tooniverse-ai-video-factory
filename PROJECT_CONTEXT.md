# TOONIVERSE — PROJECT CONTEXT

## Brand Identity
- Brand: Tooniverse
- Tagline: Your World of Cartoons!
- Business objective: Build an automated AI-powered cartoon content production business.

## Product Overview
Tooniverse is a local MacBook application that automates the creation of original Hinglish cartoon videos.

It will produce:
- Long-form cartoon episodes (4–5 minutes).
- Vertical YouTube Shorts.
- Original stories and characters.
- Consistent character appearances across scenes.

## Core Production Workflow
1. Generate an original story.
2. Convert the story into a structured script.
3. Break the script into individual scenes.
4. Generate character-consistent visuals.
5. Create AI animation clips and image-based motion.
6. Generate voice narration.
7. Add background music and sound effects.
8. Generate subtitles.
9. Assemble and render videos using FFmpeg.
10. Preview and approve the final video.
11. Upload to YouTube through the official YouTube API after approval.

## Technical Environment
- Hardware: Apple Silicon MacBook.
- RAM: 16 GB.
- Storage: 256 GB.
- OS: macOS.
- Python: 3.13.18.
- Frontend: Streamlit.
- Backend: Python.
- Database: SQLite.
- Video processing: FFmpeg.
- Version control: Git.

## Current Development Environment
- Project directory: ~/Tooniverse
- Virtual environment: .venv
- Streamlit installed and verified.
- FFmpeg installed and verified.
- VS Code configured.
- Claude Desktop used as the coding assistant.

## Existing Project Structure
```text
Tooniverse/
├── app/
│   └── main.py
├── core/
├── database/
├── content/
│   ├── nostalgia/
│   ├── toon_originals/
│   ├── scripts/
│   ├── audio/
│   ├── visuals/
│   └── exports/
├── assets/
│   ├── branding/
│   ├── fonts/
│   └── music/
├── logs/
└── .venv/
```

## Development Priorities
1. Build a working local application.
2. Establish a modular architecture.
3. Implement story and script generation.
4. Develop character consistency management.
5. Integrate AI image and animation providers.
6. Implement narration and audio processing.
7. Build automated video rendering.
8. Add YouTube integration and manual publishing approval.

## Important Constraints
- Minimize initial and recurring expenses.
- Prefer free tools and open-source libraries.
- Keep processing local wherever practical.
- Use external AI APIs only when required.
- Never hardcode API keys or passwords.
- Never publish videos without explicit user approval.
- Use original or properly licensed characters, music and visuals.
- Avoid unnecessary complexity and dependencies.

## Development Status
Current milestone: Initial environment setup.

Completed:
- Python 3.13.18 installed.
- Virtual environment created.
- pip installed.
- Streamlit installed.
- FFmpeg installed.
- Initial Streamlit entry file created at app/main.py.
- Claude Project configured.

Pending:
- Finalize project architecture.
- Build the first working dashboard.
- Implement the production workflow incrementally.

## Working Method
Build one milestone at a time. Maintain this document as the project evolves. Keep development lightweight, practical and cost-conscious.