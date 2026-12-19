# Tooniverse – AI Video Factory

Tooniverse is a locally running AI-powered cartoon story and video production platform designed to automate the creation of original animated storytelling content.

The goal is to build an end-to-end production system that generates engaging Hinglish cartoon stories, maintains consistent characters, creates visual scenes, produces narration and subtitles, and renders videos for platforms such as YouTube.

## Project Vision

Build an AI-powered video production factory that reduces manual effort in creating original cartoon episodes and vertical short-form videos.

The application is designed to run locally on a MacBook, with human approval before publishing content.

## Technology Stack

- **Programming Language:** Python
- **Frontend:** Streamlit
- **Backend:** Python
- **Database:** SQLite
- **AI Story Generation:** Google Gemini API
- **Video Processing:** FFmpeg
- **Version Control:** Git and GitHub

## Current Development

**Status: Active Development**

### Implemented Features

- Local Streamlit application structure.
- SQLite database integration.
- Gemini AI provider integration.
- AI-powered story generation.
- Story persistence and retrieval.
- Cartoon character management foundation.
- Story review and approval workflow.
- Story status management.
- Story validation and word-count checks.
- Unit tests for story review and approval.
- Prevention of unnecessary story regeneration during navigation.

### Planned Features

- Consistent cartoon character generation.
- AI image generation and animation clips.
- Automated scene planning.
- AI narration and voice generation.
- Subtitle generation and synchronization.
- Automated video rendering using FFmpeg.
- Long-form cartoon episodes (4–5 minutes).
- Vertical YouTube Shorts generation.
- Human approval before publishing.
- YouTube Data API integration.

## Project Structure

```text
Tooniverse/
├── app/
├── core/
├── database/
├── integrations/
├── tests/
├── assets/
├── content/
├── PROJECT_CONTEXT.md
├── TECHNICAL_ARCHITECTURE.md
├── README.md
└── .gitignore
```

## Development Philosophy

- Local-first application architecture.
- Prefer free and low-cost tools.
- Modular and maintainable Python code.
- Automated workflows wherever possible.
- Human approval before external publishing.
- Secure handling of API keys and credentials.

## Security

API keys and environment variables are stored locally and excluded from version control.

Local databases, virtual environments, logs and temporary files are also excluded from Git.

---

Built with the vision of making AI-powered cartoon video production simpler and more automated.