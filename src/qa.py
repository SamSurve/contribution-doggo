"""
QA helpers for Contribution Doggo: decode a *saved* GIF and verify visits, palette fidelity,
loop seam and clipping. Used by tests and by scripts/preview_doggo.py. No network, no writes.
"""
from __future__ import annotations

from typing import Any, Dict, List, Sequence, Tuple

from PIL import Image, ImageChops

from src import renderer as R


def decode_gif(path: str) -> Tuple[List[Image.Image], List[int], int | None]:
    """Decode every frame of a GIF to RGB (the real output, not the pre-encoding frames)."""
    frames: List[Image.Image] = []
    durations: List[int] = []
    with Image.open(path) as im:
        loop = im.info.get("loop")
        for i in range(im.n_frames):
            im.seek(i)
            frames.append(im.convert("RGB").copy())
            durations.append(int(im.info.get("duration", 0)))
    return frames, durations, loop


def gif_palette_rgbs(path: str) -> set:
    """Set of RGB triples present in the GIF's (shared) palette."""
    with Image.open(path) as im:
        im.seek(0)
        pal = im.getpalette() or []
    return {tuple(pal[i:i + 3]) for i in range(0, len(pal) - 2, 3)}


def frame_for_beat(beats: Sequence[Dict[str, Any]], durations: Sequence[int], beat_index: int) -> int:
    """Index of the decoded GIF frame that shows beat `beat_index` (Pillow merges identical frames)."""
    t = sum(b["dur"] for b in beats[:beat_index])
    acc = 0
    for i, d in enumerate(durations):
        if acc <= t < acc + max(d, 1):
            return i
        acc += d
    return len(durations) - 1


def verify_visits(beats: Sequence[Dict[str, Any]], expected: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Confirmed (stamped) visits vs expected targets: duplicates, missed, extra, and order."""
    stamped = [b["stamp"] for b in beats if b.get("stamp") is not None]
    exp_cells = [(t["col"], t["row"]) for t in expected]
    seen: Dict[Tuple[int, int], int] = {}
    for c in stamped:
        seen[c] = seen.get(c, 0) + 1
    return {
        "expected": len(exp_cells),
        "confirmed": len(set(stamped)),
        "duplicates": sum(v - 1 for v in seen.values()),
        "missed": [c for c in exp_cells if c not in seen],
        "unexpected": [c for c in seen if c not in exp_cells],
        "order_ok": stamped == exp_cells,
    }


def verify_level_colors(
    frames: Sequence[Image.Image],
    beats: Sequence[Dict[str, Any]],
    durations: Sequence[int],
    grid_days: Dict[Tuple[int, int], Dict[str, Any]],
) -> Dict[str, Any]:
    """
    In every decoded frame, sample an overlay-free pixel of each grid cell that is not under the
    dog, a highlight ring or a stamp, and require the exact Purple Galaxy RGB for its level.
    """
    checked, bad = 0, []
    starts, acc = [], 0
    for b in beats:
        starts.append(acc)
        acc += b["dur"]
    acc = 0
    fidx_start = []
    for d in durations:
        fidx_start.append(acc)
        acc += d
    for fi, fr in enumerate(frames):
        t = fidx_start[fi]
        bi = max(i for i, s in enumerate(starts) if s <= t)
        b = beats[bi]
        skip = set()
        for key in ("target",):
            if b.get(key):
                skip.add((b[key]["col"], b[key]["row"]))
        if b.get("aim"):
            skip.add((b["aim"]["col"], b["aim"]["row"]))
        if b.get("trail"):
            skip.add((b["trail"][0]["col"], b["trail"][0]["row"]))
        sx, sy = R.sprite_origin(b)
        rect = (sx - 8, sy - 8, sx + R.SPR_W + 8, sy + R.SPR_H + 12)
        for (c, r), info in grid_days.items():
            if (c, r) in skip:
                continue
            x0, y0 = R.cell_origin(c, r)
            if x0 + R.CELL > rect[0] and x0 < rect[2] and y0 + R.CELL > rect[1] and y0 < rect[3]:
                continue
            lvl = info["level"] if info else 0
            if b["state"] == "rest":                     # tiny "z" glyph floats above a resting dog
                continue
            px = fr.getpixel((x0 + 9, y0 + 2))
            checked += 1
            if px != R.LEVELS[lvl]:
                bad.append((fi, c, r, lvl, px))
    return {"checked": checked, "mismatches": len(bad), "examples": bad[:5]}


def verify_levels_in_palette(path: str) -> Dict[str, Any]:
    pal = gif_palette_rgbs(path)
    return {f"L{i} {n}": (rgb in pal) for i, (rgb, n) in enumerate(zip(R.LEVELS, R.LEVEL_NAMES))}


def loop_seam(frames: Sequence[Image.Image]) -> Dict[str, Any]:
    diff = ImageChops.difference(frames[0], frames[-1]).getbbox()
    return {"first_equals_last": diff is None, "diff_bbox": diff}


def max_position_step(beats: Sequence[Dict[str, Any]]) -> float:
    """Largest sprite displacement between consecutive beats (including the loop wrap)."""
    worst = 0.0
    for a, b in zip(beats, list(beats[1:]) + [beats[0]]):
        ax, ay = R.sprite_origin(a)
        bx, by = R.sprite_origin(b)
        worst = max(worst, ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5)
    return worst


def clipping_report(beats: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Sprite must stay fully inside the card interior in every beat."""
    lo, hi = R.CARD_MARGIN, (R.W - R.CARD_MARGIN, R.H - R.CARD_MARGIN)
    bad = []
    for i, b in enumerate(beats):
        sx, sy = R.sprite_origin(b)
        if sx < lo or sy < lo or sx + R.SPR_W > hi[0] or sy + R.SPR_H > hi[1]:
            bad.append(i)
    return {"clipped_beats": bad[:10], "count": len(bad)}
