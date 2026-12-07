# 🐕 Contribution Doggo

[![Generate Contribution Doggo](https://github.com/SamSurve/contribution-doggo/actions/workflows/generate-doggo.yml/badge.svg)](https://github.com/SamSurve/contribution-doggo/actions/workflows/generate-doggo.yml)

A premium animated pixel-art corgi companion that physically lives inside your GitHub contribution calendar.

![Contribution Doggo](https://raw.githubusercontent.com/SamSurve/contribution-doggo/output/contribution-doggo.gif)

## Features

- 🐾 **Lives in the Grid**: The corgi trots directly across the 53×7 contribution squares, with paws aligned to the calendar rows.
- 🏆 **Top-5 Exploration**: Doggo visits only your five highest-contribution days (ranked by total daily contributions, ties go to the more recent day), highest first, while the whole 53×7 calendar stays visible and accurate.
- 🔍 **Expressive Visits**: Each visit is run → sniff → paw-touch → pawprint stamp → happy tail wag, with deterministic per-day variations so no two visits look identical.
- 🐾 **Pawprints**: Leaves warm cream pawprints on the five visited squares and shows real progress (`EXPLORING · 3 / 5`) in the footer.
- 🎨 **Original Pixel Art**: Bespoke 32×22 corgi character with multi-frame running, idle breathing, head tilt, paw touch, and tail wag animations.
- ⚡ **Dynamic & Future-Proof**: Automatically regenerates every six hours via GitHub Actions. New commits appear on the next scheduled regeneration.
- 💜 **Purple Galaxy Theme**: Five exact contribution levels — Deep Space `#242033`, Dark Violet `#45336B`, Galaxy Purple `#6848A6`, Nebula Purple `#9671D9`, Starlight Lavender `#C9A7FF` — with warm amber/cream accents for the corgi, month headers, weekday labels, and a live status ticker.

## How It Works

1. Reads the public GitHub contribution calendar HTML, which is the visual source of truth for dates, positions, counts, levels, totals and the best day. The GraphQL API supplies commit-specific daily counts only (used to detect new commits) and never overwrites the public calendar data.
2. Ranks active days by total contribution count and selects the top five as exploration targets.
3. Plans an exploratory path with a full state machine (`IDLE` → `RUN` → `LOOK_AROUND` → `APPROACH` → `SNIFF` → `PAW_TOUCH` → `STAMP` → `CELEBRATE` → `LOOP`).
4. Renders an optimized animated GIF (~30–35 s for five visits, shared exact palette, seamless loop).
5. GitHub Actions runs every six hours and publishes the latest GIF to the `output` branch.

## Known Limitations

- **GraphQL 100-Repository Coverage**: GitHub's GraphQL `commitContributionsByRepository` API query scans up to 100 repositories containing commit contributions over the past year (`maxRepositories: 100`), with full pagination across their commit connections. For users whose commits span more than 100 repositories within a single year, commit tracking aggregates the top 100 repositories returned by GitHub's GraphQL API.
- **Unauthenticated Local Development**: Without a GitHub personal access token (`DOGGO_TOKEN`), local runs use public HTML scraping (`fetch_contributions_web`). In this unauthenticated fallback, full contribution squares are rendered for the visual calendar, but commit-specific tracking is marked unavailable (`commit_count = None`) to prevent false commit alerts, and snapshot baseline advancement is safely skipped.

## Local Development

```bash
# Install dependencies
pip install -r requirements.txt

# Run tests
pytest tests

# Generate Doggo animation
python doggo.py
```

Output is saved to `dist/contribution-doggo.gif`.
## Previewing locally

`python scripts/preview_doggo.py --out-dir preview` renders a preview GIF, a contact sheet and a verification
report from the live public calendar. It refuses to write inside `dist/` or `data/`, never touches snapshots,
and never publishes anything.
