#!/usr/bin/env python3
"""
Generate a Contribution Doggo PREVIEW from the live public GitHub contribution calendar.

Writes only to --out-dir (default ./preview). Refuses production paths. Never touches the
production GIF, snapshots, the `output` branch or the profile README. No GraphQL token is used,
so commit tracking is unavailable and no snapshot logic runs.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw  # noqa: E402

from src import qa, renderer as R  # noqa: E402
from src.fetcher import fetch_contributions_web, validate_public_calendar  # noqa: E402
from src.planner import build_timeline, select_top_targets  # noqa: E402

FORBIDDEN = [ROOT / "dist", ROOT / "data"]


def _safe_out_dir(p: str) -> Path:
    out = Path(p).resolve()
    for bad in FORBIDDEN:
        if out == bad.resolve() or bad.resolve() in out.parents:
            raise SystemExit(f"Refusing to write previews inside production path: {bad}")
    out.mkdir(parents=True, exist_ok=True)
    return out


def _panel(img: Image.Image, label: str, scale: float = 0.5) -> Image.Image:
    w, h = int(img.width * scale), int(img.height * scale)
    pic = img.resize((w, h), Image.LANCZOS)
    out = Image.new("RGB", (w, h + 22), (14, 12, 22))
    out.paste(pic, (0, 22))
    ImageDraw.Draw(out).text((8, 4), label, fill=(248, 200, 96), font=R.get_font(13))
    return out


def _crop_dog(img: Image.Image, beat: dict, label: str, zoom: int = 3) -> Image.Image:
    sx, sy = R.sprite_origin(beat)
    box = (max(0, sx - 70), max(0, sy - 40), min(img.width, sx + R.SPR_W + 70), min(img.height, sy + R.SPR_H + 50))
    pic = img.crop(box)
    pic = pic.resize((pic.width * zoom, pic.height * zoom), Image.NEAREST)
    out = Image.new("RGB", (pic.width, pic.height + 22), (14, 12, 22))
    out.paste(pic, (0, 22))
    ImageDraw.Draw(out).text((8, 4), label, fill=(248, 200, 96), font=R.get_font(13))
    return out


def _grid_sheet(panels, cols: int) -> Image.Image:
    cw = max(p.width for p in panels)
    ch = max(p.height for p in panels)
    rows = (len(panels) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cw + (cols + 1) * 8, rows * ch + (rows + 1) * 8), (6, 5, 12))
    for i, p in enumerate(panels):
        sheet.paste(p, (8 + (i % cols) * (cw + 8), 8 + (i // cols) * (ch + 8)))
    return sheet


def _pick(beats, pred, which="first"):
    idx = [i for i, b in enumerate(beats) if pred(b)]
    if not idx:
        return 0
    return idx[0] if which == "first" else idx[len(idx) // 2] if which == "mid" else idx[-1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--username", default="SamSurve")
    ap.add_argument("--out-dir", default="preview")
    args = ap.parse_args()
    out_dir = _safe_out_dir(args.out_dir)

    web = fetch_contributions_web(args.username)
    try:
        validate_public_calendar(web)       # never preview an incomplete or unverified calendar
    except RuntimeError as exc:
        print(f"ERROR: refusing to generate a preview: {exc}", file=sys.stderr)
        return 1
    grid, active, total, peak = web
    targets = select_top_targets(active)
    tl = build_timeline(grid, active, total, peak)
    beats = R.expand_timeline(tl)

    gif = out_dir / "doggo-preview.gif"
    R.render_gif(grid, tl, total, peak, args.username, str(gif))
    frames, durs, loop = qa.decode_gif(str(gif))

    # Simulated new-commit variant (DEMO ONLY: public HTML has no commit tracking). Highest-ranked day flagged.
    demo_active = [dict(a) for a in active]
    if targets:
        for a in demo_active:
            if a["date"] == targets[0]["date"]:
                a["is_new"], a["new_commits_diff"] = True, 1
    demo_grid = {k: dict(v) for k, v in grid.items()}
    demo_tl = build_timeline(demo_grid, demo_active, total, peak)
    demo_beats = R.expand_timeline(demo_tl)
    demo_gif = out_dir / "doggo-preview-new-commit-demo.gif"
    R.render_gif(demo_grid, demo_tl, total, peak, args.username, str(demo_gif))
    dframes, ddurs, _ = qa.decode_gif(str(demo_gif))

    def fr(beats_, durs_, frames_, i):
        return frames_[qa.frame_for_beat(beats_, durs_, i)]

    first_run = _pick(beats, lambda b: b["state"] == "run" and b["aim"] is not None, "mid")
    sniff = _pick(beats, lambda b: b["state"] == "sniff", "mid")
    paw = _pick(beats, lambda b: b["stamp"] is not None)
    happy = _pick(beats, lambda b: b["state"] == "happy" and not b["new"], "mid")
    last_idle = _pick(beats, lambda b: b["state"] == "idle", "last")
    fading = _pick(beats, lambda b: b["state"] == "rest" and 0 < b["paw_alpha"] < 1, "mid")
    new_h = _pick(demo_beats, lambda b: b["state"] == "happy" and b["new"] and b["dy"] < 0, "first")
    new_s = _pick(demo_beats, lambda b: b["state"] == "sniff" and b["new"], "mid")

    panels = [
        ("1. Introduction (resting)", fr(beats, durs, frames, 0), beats[0]),
        ("2. Running (approach, soft target ring)", fr(beats, durs, frames, first_run), beats[first_run]),
        ("3. Sniffing", fr(beats, durs, frames, sniff), beats[sniff]),
        ("4. Paw touch + stamp", fr(beats, durs, frames, paw), beats[paw]),
        ("5. Happy tail wag (ordinary)", fr(beats, durs, frames, happy), beats[happy]),
        ("6a. New-commit sniff (SIMULATED demo)", fr(demo_beats, ddurs, dframes, new_s), demo_beats[new_s]),
        ("6b. New-commit celebration (SIMULATED demo)", fr(demo_beats, ddurs, dframes, new_h), demo_beats[new_h]),
        ("7a. Final: complete, paws held", fr(beats, durs, frames, last_idle), beats[last_idle]),
        ("7b. Final: paws fading, ticker reset", fr(beats, durs, frames, fading), beats[fading]),
        ("7c. Loop seam: last frame (== first)", frames[-1], beats[-1]),
    ]
    _grid_sheet([_panel(img, lab) for lab, img, _ in panels], cols=2).save(out_dir / "contact-sheet.png")
    _grid_sheet([_crop_dog(img, b, lab) for lab, img, b in panels], cols=2).save(out_dir / "contact-sheet-detail.png")

    visits = qa.verify_visits(beats, targets)
    report = {
        "username": args.username,
        "preview_gif": str(gif),
        "size_kb": round(gif.stat().st_size / 1024, 1),
        "frames_decoded": len(frames),
        "beats": len(beats),
        "duration_s": round(sum(durs) / 1000, 2),
        "loop_flag": loop,
        "active_squares": len(active),
        "targets": [{"rank": t["rank"], "date": t["date"], "count": t["count"], "cell": [t["col"], t["row"]]} for t in targets],
        "visits": visits,
        "palette_has_all_levels": qa.verify_levels_in_palette(str(gif)),
        "level_pixel_check": qa.verify_level_colors(frames, beats, durs, grid),
        "loop_seam": qa.loop_seam(frames),
        "max_step_px": round(qa.max_position_step(beats), 1),
        "clipping": qa.clipping_report(beats),
        "demo_gif": str(demo_gif),
        "demo_size_kb": round(demo_gif.stat().st_size / 1024, 1),
        "demo_duration_s": round(sum(ddurs) / 1000, 2),
    }
    (out_dir / "report.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(json.dumps(report, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
