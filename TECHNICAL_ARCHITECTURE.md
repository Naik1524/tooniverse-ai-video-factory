# TOONIVERSE — TECHNICAL ARCHITECTURE

## 1. Architecture Overview

Tooniverse will be a modular, locally running AI video production application.

The application will use Python as its core backend, Streamlit as its interface, SQLite for local data storage and FFmpeg for media processing.

The architecture must support adding new AI providers and production features without rewriting existing modules.

## 2. Technology Stack

| Component | Technology | Responsibility |
|---|---|---|
| Frontend | Streamlit | Local application interface |
| Backend | Python 3.13 | Business logic and automation |
| Database | SQLite | Store projects, characters and production history |
| Video Engine | FFmpeg | Audio/video processing and rendering |
| AI Integration | External APIs | Story, image, animation and voice generation |
| Authentication | OAuth 2.0 | Secure YouTube access |
| Publishing | YouTube Data API | Upload approved videos |
| Configuration | Environment variables | API credentials and settings |
| Logging | Python logging | Errors and production activity |

## 3. Proposed Folder Architecture

```text
Tooniverse/
│
├── app/
│   ├── main.py
│   ├── pages/
│   └── components/
│
├── core/
│   ├── story_engine.py
│   ├── script_engine.py
│   ├── character_manager.py
│   ├── scene_manager.py
│   ├── image_engine.py
│   ├── animation_engine.py
│   ├── voice_engine.py
│   ├── subtitle_engine.py
│   ├── audio_engine.py
│   └── video_renderer.py
│
├── database/
│   ├── db.py
│   └── models.py
│
├── integrations/
│   ├── ai_providers/
│   └── youtube/
│
├── content/
│   ├── nostalgia/
│   ├── toon_originals/
│   ├── scripts/
│   ├── audio/
│   ├── visuals/
│   └── exports/
│
├── assets/
│   ├── branding/
│   ├── fonts/
│   └── music/
│
├── config/
│
├── logs/
│
├── .env
├── .env.example
├── .gitignore
├── requirements.txt
├── PROJECT_CONTEXT.md
└── TECHNICAL_ARCHITECTURE.md
```

This is the target architecture, not a requirement to create every file immediately. Implement modules incrementally.

## 4. Main Production Pipeline

### Stage 1: Story Generation
- Generate original Hinglish stories.
- Support different genres and audiences.
- Generate titles, descriptions and scripts.
- Save generated stories for future editing.

### Stage 2: Character Management
- Maintain original character profiles.
- Store character descriptions and visual references.
- Reuse approved character references across scenes.
- Maintain visual consistency.

### Stage 3: Scene Generation
- Break scripts into scenes.
- Generate image and animation prompts.
- Define scene duration and narration.

### Stage 4: Visual Generation
- Support external AI image-generation APIs.
- Support external AI video-generation APIs.
- Allow static images with motion effects when video generation is unavailable.
- Maintain provider-independent integration modules.

### Stage 5: Audio Production
- Generate narration using AI text-to-speech.
- Add background music and sound effects.
- Synchronize audio with scenes.

### Stage 6: Subtitles
- Generate subtitles from narration.
- Support subtitle timing and formatting.
- Export SRT files.

### Stage 7: Video Rendering
- Use FFmpeg to combine scenes, narration, music and subtitles.
- Support 16:9 long-form episodes.
- Support 9:16 vertical Shorts.
- Save final videos locally.

### Stage 8: Review and Publishing
- Display video previews.
- Allow manual approval.
- Upload only approved videos through the official YouTube API.
- Store publishing status and video URLs.

## 5. Database Design

Use SQLite initially.

Proposed tables:

- projects
- stories
- characters
- scenes
- generation_jobs
- media_assets
- videos
- publishing_history
- application_settings

Use unique IDs, timestamps and relationships wherever appropriate.

Avoid storing large video and image files directly inside SQLite. Store files on disk and their paths and metadata in the database.

## 6. AI Provider Architecture

AI providers must be replaceable.

Create a common interface for:
- Story generation.
- Image generation.
- Video generation.
- Text-to-speech.

Provider-specific implementations must remain separate.

Do not permanently tie the application to one AI provider.

Before integrating a provider, evaluate:
- API availability.
- Free-tier limits.
- Pricing.
- Commercial usage rights.
- Output quality.
- Rate limits.

## 7. Hardware and Performance

Target hardware:
- Apple Silicon MacBook.
- 16 GB RAM.
- 256 GB storage.

Performance requirements:
- Avoid unnecessarily large local AI models.
- Prefer API-based generation.
- Process videos in manageable stages.
- Clean up temporary files when safe.
- Provide production progress indicators.
- Avoid running multiple heavy rendering tasks simultaneously.

## 8. Security

- Store secrets in `.env`.
- Exclude `.env` from Git.
- Maintain `.env.example` without real credentials.
- Use OAuth 2.0 for YouTube.
- Never expose API credentials in application logs or UI.

## 9. Development Strategy

Implement the system incrementally:

1. Local application dashboard.
2. Project and character management.
3. Story and script generation.
4. Scene breakdown.
5. AI image generation.
6. AI animation integration.
7. Narration and subtitles.
8. FFmpeg rendering.
9. Video preview and approval.
10. YouTube publishing.

Do not implement all modules at once.

## 10. Architecture Rules

- Keep modules independent and reusable.
- Separate UI from business logic.
- Use clear function names and documentation.
- Handle API failures and retries safely.
- Avoid duplicate generation jobs.
- Maintain logs for debugging.
- Test each module independently.
- Keep the application usable even when an external AI provider is unavailable.

The architecture should remain lightweight, affordable, modular and suitable for long-term expansion.