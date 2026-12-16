# Profile card setup

`README.md` is a single dark/light `<picture>` around two SVG cards,
`dark_mode.svg` and `light_mode.svg`. GitHub Actions refreshes the numbers every
hour.

## One-time setup

1. Create a fine-grained personal access token:
   - GitHub → Settings → Developer settings → Personal access tokens →
     Fine-grained tokens.
   - Resource owner: your account.
   - Repository access: **All public repositories** (or select the repos you
     want counted).
   - Account permissions: **Followers → Read**.
   - Repository permissions: **Metadata → Read**, **Contents → Read**,
     **Pull requests → Read**.
2. In this repo: **Settings → Secrets and variables → Actions → New repository
   secret**.
   - Name: `ACCESS_TOKEN`
   - Value: the token.
3. Open **Actions → Profile card → Run workflow** once. The job should commit
   `dark_mode.svg`, `light_mode.svg`, and `cache/stats.json`.

## Hourly update

`.github/workflows/update.yml` runs at the **top of every hour (UTC)** and on
demand. It runs `update.py`, commits only when something changed, and tags the
bot commit with `[skip ci]` so it cannot trigger itself.

## Where the numbers come from

| Field | Source |
| --- | --- |
| Repos, contributed repos, stars, followers | GitHub GraphQL |
| Commits | GitHub commit search (`author:beingDurgesh`) |
| Total PRs | GitHub issue search (`author:beingDurgesh type:pr`) |
| Streak / best streak | GitHub contribution calendar |
| Profile views | hits.sh |

The view counter lives at hits.sh. `update.py` reads its JSON API
(`/api/urns/...`), which is read-only, so a refresh never inflates the count.
`README.md` carries an invisible 1x1 image of the hits.sh badge; each profile
view records one hit. The card shows that total plus a fixed offset of 1,176,
carrying over the 1,178 the old komarev badge had reached. Because the card is
static, the number updates on the next hourly run.

## Editing the static rows

The name, OS, role, tools, status, language lists, and
contact rows live in `scripts/build_svg.py` (the `build_svg` function). Change
the text, then run:

```bash
pip install pillow
python scripts/build_svg.py
python update.py --offline
```

`build_svg.py` regenerates the ASCII portrait from
`assets/portrait-source.png` and recalculates every dotted leader.
`update.py --offline` applies the values in `cache/stats.json` and refreshes
the timestamp without calling GitHub.

## Changing the stats layout

`card_config.py` holds `STAT_LAYOUT`, the `(dots start, value end)` columns
shared by the generator and the updater. If you move a stat, change that table
and rerun `build_svg.py`.

## Cleanup from the old banner

These files are no longer used and can be deleted:

- `.github/workflows/snake.yml`
- `assets/dark.svg`, `assets/light.svg`
- `assets/info-card.svg`, `assets/my-asci.svg` (if present)
- `assets/profile-source.png` (replaced by `assets/portrait-source.png`)
- `scripts/generate_banner.py`
- the `output` branch, which only held the snake SVGs

## Troubleshooting

- **`ACCESS_TOKEN is not set`**: add the secret (step 2).
- **401 Unauthorized**: the token expired or was revoked; create a new one.
- **Action is green but a number is frozen**: search the job log for a
  `keeping cached ...` warning. A secondary API failed and the last value was
  kept.
- **Profile views frozen**: hits.sh only counts when the invisible 1x1 image in
  `README.md` is loaded. Check the job log for `keeping cached views` and query
  the hits.sh API directly.
- **A dotted leader collapsed to one dot**: widen the field in `STAT_LAYOUT`
  and rebuild.
