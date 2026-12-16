#!/usr/bin/env python3
"""Build the dark and light profile-card SVGs.

The card is a neofetch-style terminal readout with an ASCII portrait on the
left and profile / GitHub stats on the right.  The daily updater only replaces
the values inside the pre-built SVGs; this script is for regenerating the
design (or the ASCII art) itself.

Usage:
    python scripts/build_svg.py
    python scripts/build_svg.py --print-art
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from card_config import DEFAULTS, STAT_LAYOUT, STATS_FILE  # noqa: E402

ASSETS = ROOT / "assets"
PORTRAIT = ASSETS / "portrait-source.png"

WIDTH, HEIGHT = 985, 530
ART_X, ART_Y = 15, 73
ART_COLS, ART_ROWS = 48, 24
ART_FONT_SIZE = 12
ART_CHAR_WIDTH = 7.2
ART_LINE_HEIGHT = 16
TEXT_X = 380
VALUE_COL = 29

THEMES = {
    "dark": {
        "bg": "#030B07",
        "border": "#10B981",
        "border_opacity": "0.32",
        "key": "#34D399",
        "value": "#F8FAFC",
        "muted": "#94A3B8",
        "ascii": "#34D399",
        "footer": "#64748B",
    },
    "light": {
        "bg": "#F2FBF5",
        "border": "#059669",
        "border_opacity": "0.22",
        "key": "#047857",
        "value": "#064E3B",
        "muted": "#6B7280",
        "ascii": "#047857",
        "footer": "#64748B",
    },
}


def load_art(cols: int = ART_COLS, rows: int = ART_ROWS) -> list[str]:
    """Convert the cartoon avatar into a clean ASCII stencil.

    The source has a blue background, a black hair mass, a cream face, and
    black line work.  The background is removed, then the image is posterized
    into three tones so the portrait reads at small sizes:

        background -> space
        hair/line  -> @
        shadow     -> #
        face       -> -
    """
    image = Image.open(PORTRAIT).convert("RGB")
    pixels = image.load()
    width, height = image.size

    for y in range(height):
        for x in range(width):
            r, g, b = pixels[x, y]
            if b > 90 and b > r + 25 and b > g + 10:
                pixels[x, y] = (255, 255, 255)

    target_ratio = (cols * ART_CHAR_WIDTH) / (rows * ART_LINE_HEIGHT)
    if width / height > target_ratio:
        crop_width = round(height * target_ratio)
        left = (width - crop_width) // 2
        image = image.crop((left, 0, left + crop_width, height))
    else:
        crop_height = round(width / target_ratio)
        top = max(0, (height - crop_height) // 2)
        image = image.crop((0, top, width, top + crop_height))

    image = image.resize((cols, rows), Image.LANCZOS)
    gray = ImageOps.grayscale(image)
    gray = ImageOps.autocontrast(gray, cutoff=1)

    ramp = "@%#*+=-:. "
    levels = len(ramp) - 1
    lines: list[str] = []
    for y in range(rows):
        chars: list[str] = []
        for x in range(cols):
            value = gray.getpixel((x, y))
            if value >= 242:
                tone = 255          # background
            elif value < 70:
                tone = 0            # hair / outlines
            elif value < 150:
                tone = 55           # mid shadows
            else:
                tone = 178          # face
            chars.append(ramp[round(tone / 255 * levels)])
        lines.append("".join(chars).rstrip())
    return lines


def esc(text: str) -> str:
    return html.escape(str(text), quote=False)


def span(cls: str, text: str, element_id: str | None = None) -> str:
    attrs = f' class="{cls}"'
    if element_id:
        attrs += f' id="{element_id}"'
    return f"<tspan{attrs}>{esc(text)}</tspan>"


def kv(label: str, value: str, element_id: str | None = None) -> str:
    """A label/value line whose value starts at a fixed column."""
    dots = "." * max(1, VALUE_COL - len(label) - 5)
    return (
        span("cc", ". ")
        + span("key", f"{label}:")
        + span("cc", " " + dots + " ")
        + span("value", value, element_id)
    )


def dots_for(field_id: str, value: str) -> str:
    prefix, end = STAT_LAYOUT[field_id]
    return "." * max(1, end - prefix - 1 - len(value))


def field(value: str, element_id: str) -> str:
    return (
        span("cc", dots_for(element_id, value), element_id + "_dots")
        + span("cc", " ")
        + span("value", value, element_id)
    )


def stat_repos(stats: dict) -> str:
    return (
        span("cc", ". ")
        + span("key", "Repos:")
        + span("cc", " ")
        + field(str(stats["repos"]), "repo_data")
        + span("cc", " {")
        + span("key", "Contributed:")
        + span("cc", " ")
        + field(str(stats["contributed"]), "contrib_data")
        + span("cc", "} | ")
        + span("key", "Stars:")
        + span("cc", " ")
        + field(str(stats["stars"]), "star_data")
    )


def stat_commits(stats: dict) -> str:
    return (
        span("cc", ". ")
        + span("key", "Commits:")
        + span("cc", " ")
        + field(str(stats["commits"]), "commit_data")
        + span("cc", " | ")
        + span("key", "Followers:")
        + span("cc", " ")
        + field(str(stats["followers"]), "follower_data")
    )


def stat_prs(stats: dict) -> str:
    return (
        span("cc", ". ")
        + span("key", "Total PRs:")
        + span("cc", " ")
        + field(str(stats["prs"]), "pr_data")
        + span("cc", " | ")
        + span("key", "Profile Views:")
        + span("cc", " ")
        + field(f"{stats['views']:,}", "views_data")
    )


def stat_streak(stats: dict) -> str:
    return (
        span("cc", ". ")
        + span("key", "Streak:")
        + span("cc", " ")
        + field(f"{stats['streak']} days", "streak_data")
        + span("cc", " | ")
        + span("key", "Best:")
        + span("cc", " ")
        + field(f"{stats['best_streak']} days", "best_streak")
    )


def line(y: int, content: str) -> str:
    return f'<tspan x="{TEXT_X}" y="{y}">{content}</tspan>'


def art_block(lines: list[str]) -> str:
    tspans = []
    for index, text in enumerate(lines):
        y = ART_Y + index * ART_LINE_HEIGHT
        tspans.append(f'<tspan x="{ART_X}" y="{y}">{esc(text)}</tspan>')
    return "\n".join(tspans)


def build_svg(theme: str, art: list[str], stats: dict) -> str:
    c = THEMES[theme]
    right_lines = [
        line(30, span("key", "durgesh@github") + span("cc", " " + "-" * 42)),
        line(50, kv("OS", "Windows 11, Android, Linux")),
        line(70, kv("Role", "Data Analyst")),
        line(90, kv("Location", "Mumbai, India")),
        line(110, kv("Certification", "Complete ML & Data Science Course")),
        line(130, kv("Status", "Building + Learning + Shipping")),
        line(170, kv("Languages.Programming", "Python, R, SQL")),
        line(190, kv("Languages.Analytics", "Pandas, NumPy, Jupyter")),
        line(210, kv("Languages.ML", "Scikit-Learn, TensorFlow, PyTorch")),
        line(230, kv("Languages.Database", "PostgreSQL, MongoDB, Supabase")),
        line(250, kv("Languages.Infra", "Docker, Git, MLflow, Kubernetes")),
        line(290, span("cc", "- ") + span("key", "Contact") + span("cc", " " + "-" * 48)),
        line(310, kv("Email", "durgeshshukla964@gmail.com")),
        line(330, kv("GitHub", "@beingDurgesh")),
        line(350, kv("Twitter", "@n0twotuthink")),
        line(370, kv("Instagram", "@n0twotuthink")),
        line(410, span("cc", "- ") + span("key", "GitHub Stats") + span("cc", " " + "-" * 43)),
        line(430, stat_repos(stats)),
        line(450, stat_commits(stats)),
        line(470, stat_prs(stats)),
        line(490, stat_streak(stats)),
    ]

    return f'''<?xml version='1.0' encoding='UTF-8'?>
<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}" font-family="ConsolasFallback,Consolas,monospace" font-size="16px" role="img" aria-label="Durgesh Shukla's GitHub profile card">
<title>Durgesh Shukla - GitHub profile card</title>
<desc>ASCII portrait, profile details, and live GitHub statistics for Durgesh Shukla.</desc>
<style>
@font-face {{
  src: local('Consolas'), local('Consolas Bold');
  font-family: 'ConsolasFallback';
  font-display: swap;
  size-adjust: 109%;
}}
.key {{ fill: {c['key']}; }}
.value {{ fill: {c['value']}; }}
.cc {{ fill: {c['muted']}; }}
.ascii {{ fill: {c['ascii']}; }}
text, tspan {{ white-space: pre; }}
</style>
<rect width="{WIDTH}" height="{HEIGHT}" rx="15" fill="{c['bg']}"/>
<rect x="1" y="1" width="{WIDTH - 2}" height="{HEIGHT - 2}" rx="14" fill="none" stroke="{c['border']}" stroke-opacity="{c['border_opacity']}" stroke-width="1.5"/>
<text x="{ART_X}" y="{ART_Y}" class="ascii" font-size="{ART_FONT_SIZE}px" xml:space="preserve">
{art_block(art)}
</text>
<text x="{TEXT_X}" y="30" xml:space="preserve">
{chr(10).join(right_lines)}
</text>
<text x="970" y="515" text-anchor="end" font-size="10" fill="{c['footer']}">updated: <tspan id="updated_data">{esc(stats['updated'])}</tspan></text>
</svg>
'''


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--print-art", action="store_true", help="print the generated ASCII art")
    args = parser.parse_args()

    if not PORTRAIT.exists():
        raise SystemExit(f"Portrait not found: {PORTRAIT}")

    stats = dict(DEFAULTS)
    if STATS_FILE.exists():
        stats.update(json.loads(STATS_FILE.read_text(encoding="utf-8")))

    art = load_art()

    if args.print_art:
        print("ASCII ART")
        print("+" + "-" * ART_COLS + "+")
        for line_text in art:
            print("|" + line_text.ljust(ART_COLS) + "|")
        print("+" + "-" * ART_COLS + "+")

    for theme in ("dark", "light"):
        path = ROOT / f"{theme}_mode.svg"
        path.write_text(build_svg(theme, art, stats), encoding="utf-8")
        print(f"Wrote {path} ({path.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
