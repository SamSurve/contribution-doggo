# Contribution Doggo — Architecture & Design

## Overview

Contribution Doggo is an autonomous, pixel-art animated companion that physically lives inside a GitHub contribution calendar. Designed for `@SamSurve`, it brings GitHub profiles to life with game-quality pixel animation, dynamic target selection, and interactive grid navigation.

## Architecture

```
e:\DOGGO/
├── .github/workflows/
│   └── generate-doggo.yml   # Scheduled daily regeneration & publishing
├── src/
│   ├── __init__.py
│   ├── corgi.py             # Bespoke pixel-art corgi sprite generator (32x22 RGBA)
│   ├── fetcher.py           # GitHub GraphQL + Web fallback contribution fetcher
│   ├── planner.py           # Multi-target selection, coordinate mapping & state machine
│   └── renderer.py          # 53x7 dark-mode grid renderer & optimized GIF generator
├── tests/
│   ├── test_corgi.py        # Sprite dimension, content, and flip tests
│   ├── test_fetcher.py      # Future contribution simulation & fallback tests
│   └── test_planner.py      # Grid boundary, state transitions & loop continuity tests
├── doggo.py                 # Main CLI pipeline
└── requirements.txt         # Pillow, requests, pytest
```

## Features

- **Pixel-Art Corgi**: Original 32x22 sprite with warm orange coat, white chest ruff, perky fox ears, button nose, and blue collar with gold tag.
- **Natural Animation States**:
  - `idle`: Calm breathing and alert posture
  - `run`: 4-frame galloping trotting cycle with leg alternation and body bob
  - `look_around`: Ears perked, looking at viewer
  - `sniff`: Body crouch, head dipping towards active contribution square, floating scent sparkles
  - `paw_touch`: Front paw reaching out and tapping the square
  - `happy`: Excited tail wag and celebration
- **Grid Alignment**: Paws are aligned directly to contribution rows, nose touches target squares.
- **Pawprint Stamping**: Visited active squares are permanently stamped with glowing pixel-art pawprints.
- **Dynamic Exploration**: Visited targets are dynamically selected across different dates and weekday rows.
- **GitHub Dark Mode Aesthetic**: Authentic colors (`#0d1117`, `#11161e`, `#30363d`), distinct empty squares, month and weekday labels, and real-time status ticker with glowing LED indicator.
- **Future-Proof**: Supports rolling calendar dates, year transitions, and new contributions automatically.

## Security

Authentication uses the `DOGGO_TOKEN` Actions secret for GraphQL queries. Tokens and secrets are never committed or exposed.

## Known Limitations

- **GraphQL 100-Repository Coverage**: The GraphQL query scans up to 100 repositories containing commit contributions over the past year (`maxRepositories: 100`) and paginates their commit connections. For users with commits across more than 100 distinct repositories in a single year, commit tracking aggregates the top 100 repositories returned by GitHub's GraphQL API.
- **Unauthenticated Local Development**: Without a GitHub personal access token (`DOGGO_TOKEN`), local runs use public HTML scraping (`fetch_contributions_web`). In this fallback, contribution squares are rendered for the visual calendar, but commit-specific tracking is marked unavailable (`commit_count = None`) and snapshot baseline advancement is safely skipped.

## v2 Visual Redesign (branch `claude/visual-redesign`)
- **Sprites** (`src/corgi.py`): hand-authored ASCII pixel parts (body, head, front-face head, 4 ear poses) composed per frame with auto-outline. 8 states: idle(4) walk(6) run(6) look_around(4) sniff(4) paw_touch(4) happy(4) rest(4). Same 32x22 RGBA API; renderer scales 2x nearest-neighbour.
- **Story** (`expand_timeline` in `src/renderer.py`): rest -> wake -> walk/run with ease-in/out -> look around -> sniff -> paw lift/touch -> stamp -> happy wag -> patrol -> settle to rest. Planner untouched; the renderer re-times its output.
- **Grid**: same 53x7 geometry (GX/GY/CELL/STEP unchanged). Flat rounded cells, quieter labels, subtle gold tint + hairline ring on target, three rising scent dots, stamp ring on pawprint.
- **Loop seam**: first and last frames are pixel-identical (paws fade during final rest).
- **Output**: one shared palette for all frames (no flicker, no dither), per-frame durations, bundled Pillow font (no system fonts).

## v3 — The Expressive Explorer (branch `feat/doggo-expressive-explorer`)

- **Targets** (`select_top_targets` in `src/planner.py`): only the five highest-`count` days (public HTML total daily
  contributions, never GraphQL `commit_count`), ties broken towards the more recent date, visited highest-first.
  Fewer than five active days -> all of them; none -> no targets are invented. The full 53x7 grid is always rendered.
  `is_new` days get a more special celebration but can never change the ranking or enter the top five.
- **Choreography** (`expand_timeline` in `src/renderer.py`): rest -> wake -> lookout -> per target: eased run that ends exactly
  on the sniff spot (soft amber approach ring) -> sniff -> paw-touch (stamp on the contact frame) -> tail wag (+ occasional
  glance) -> run to the next rank -> return -> settle. Sniff/paw/wag frame sequences are picked by `crc32(date|col|row)`
  (`variant_seed`), so identical calendars give byte-identical GIFs.
- **Pacing**: `DURATION_BAND_S` — five visits land in 30-35 s (1 visit 12-16 s, empty 8-12 s); if a calendar's geometry
  pushes it outside its band, beat durations are rescaled to the band centre.
- **Purple Galaxy**: `LEVELS` are the five mandatory exact colours and are placed first in the shared GIF palette.
  Warm accents: amber `#F8C860`, cream pawprints `#FFEEC4` (with a 1 px violet shadow for legibility on lavender cells).
- **Footer**: `EXPLORING · k / 5`, `SNIFFING · SEPTEMBER 21`, `NEW COMMIT DETECTED!`, `PAWPRINT VERIFIED · k / 5`,
  `EXPLORATION COMPLETE · 5 / 5`, plus five progress pips that fill only when a pawprint is actually stamped. Geometry lives
  in `footer_geometry()` so layout is testable.
- **Loop**: first and last frames are pixel-identical; pawprints stay until the final rest, then fade while the ticker resets
  to `READY · TOP 5 DAYS`.
- **QA** (`src/qa.py`, `scripts/preview_doggo.py`): decode the saved GIF and verify visits, exact level RGB in every frame,
  palette contents, loop seam, jumps and clipping.
