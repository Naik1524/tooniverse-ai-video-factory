
#!/usr/bin/env python3
"""Read-only diagnostic for Tooniverse Story Review."""

import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

DB = Path("database") / "tooniverse.db"

if not DB.exists():
    sys.exit(f"Cannot find {DB}. Run from the project root.")

conn = sqlite3.connect(
    f"file:{DB.resolve()}?mode=ro",
    uri=True
)
conn.row_factory = sqlite3.Row

try:
    rows = conn.execute(
        "SELECT * FROM stories ORDER BY created_at DESC, story_id DESC"
    ).fetchall()

    print(f"Stories in database: {len(rows)}\n")

    seen_titles = {}

    for r in rows:
        sid = r["story_id"]
        print(f"--- Story #{sid} ---")
        print(f"  title        : {r['title']!r}")
        print(f"  status       : {r['status']}")
        print(f"  created_at   : {r['created_at']!r}")
        print(f"  updated_at   : {r['updated_at']!r}")
        print(
            f"  words / secs : "
            f"{r['spoken_word_count']} / "
            f"{r['estimated_duration_seconds']}"
        )

        try:
            label_time = datetime.fromisoformat(
                r["created_at"]
            ).astimezone().strftime("%d %b %Y, %H:%M")
        except (TypeError, ValueError) as exc:
            label_time = f"UNPARSEABLE ({exc})"

        print(
            f"  dropdown text: "
            f"'Story #{sid} · created {label_time}'"
        )

        try:
            data = json.loads(r["story_json"])
            scenes = data.get("scenes")
            valid = isinstance(scenes, list)

            n_scenes = len(scenes) if valid else "n/a"

            n_dialogues = (
                sum(
                    len(s.get("dialogues", []))
                    for s in scenes
                    if isinstance(s, dict)
                )
                if valid else "n/a"
            )

            narr = (
                " ".join(
                    s.get("narration", "")
                    for s in scenes
                    if isinstance(s, dict)
                )
                if valid else ""
            )

            print(
                f"  story_json   : parses OK; "
                f"scenes={n_scenes}, "
                f"dialogue lines={n_dialogues}, "
                f"characters={len(data.get('characters') or [])}"
            )
            print(
                f"  content hash : "
                f"{hash(narr) & 0xFFFFFF:06x}"
            )
            print(f"  json title   : {data.get('title')!r}")

        except (json.JSONDecodeError, AttributeError, TypeError) as exc:
            print(f"  story_json   : INVALID ({exc})")

        seen_titles.setdefault(r["title"], []).append(sid)
        print()

    duplicates = {
        title: ids
        for title, ids in seen_titles.items()
        if len(ids) > 1
    }

    if duplicates:
        print("Duplicate story titles:", duplicates)

finally:
    conn.close()
