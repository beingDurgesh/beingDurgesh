"""Shared constants for the profile card generator and updater.

The generator writes the dotted leaders and the updater recalculates them, so
both must agree on every field's target column.  Keeping the layout here means
the two scripts cannot drift apart.
"""

from datetime import timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "cache"
STATS_FILE = CACHE / "stats.json"
SVGS = (ROOT / "dark_mode.svg", ROOT / "light_mode.svg")
DEFAULT_USER = "beingDurgesh"
IST = timezone(timedelta(hours=5, minutes=30))

# (column where the dots start, column where the value ends)
STAT_LAYOUT = {
    "repo_data": (9, 15),
    "contrib_data": (30, 36),
    "star_data": (47, 61),
    "commit_data": (11, 32),
    "follower_data": (46, 56),
    "pr_data": (13, 32),
    "views_data": (50, 62),
    "streak_data": (11, 32),
    "best_streak": (41, 56),
}

DEFAULTS = {
    "updated": "2026-12-16 12:22 IST",
    "created_at": "2022-10-15T13:13:24Z",
    "repos": 20,
    "contributed": 9,
    "stars": 9,
    "commits": 175,
    "followers": 12,
    "prs": 28,
    "views": 1177,
    "streak": 8,
    "best_streak": 8,
    "contributions": 165,
}
