"""
Frame renderer and GIF generator for Contribution Doggo (v2 visual redesign).

Public API unchanged: render_gif(grid_days, timeline, total_commits, peak_day, username, output_path).
The planner's timeline is *expanded* here into a smoother, story-driven beat list
(rest -> wake -> walk/run with easing -> sniff -> paw -> stamp -> celebrate -> rest)
without changing planner data structures.
"""
from __future__ import annotations

import math
import time
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

from PIL import Image, ImageDraw, ImageFont

from src.corgi import BASELINE_Y, CENTER_X, PALETTE as SPRITE_PALETTE, get_anchors, render_corgi_frame
from src.planner import select_top_targets
from src.layout import (
    CARD_MARGIN,
    CELL,
    GAP,
    GUTTER_LEFT,
    GX,
    GY,
    H,
    SCALE,
    SPR_H,
    SPR_W,
    STEP,
    W,
    WEEKS,
    cell_origin,
)

# Purple Galaxy palette (mandatory exact five-level contribution colours)
BG = (14, 12, 22)
PANEL = (22, 19, 32)
BORDER = (48, 42, 68)
EMPTY_BORDER = (54, 48, 76)
FOOTER_RULE = (42, 37, 58)
TEXT = (238, 242, 252)            # readable cool white
MUTED = (150, 156, 178)           # muted cool grey
FAINT = (112, 116, 142)
GOLD = (248, 200, 96)             # warm amber accent (#F8C860)
PALE_GOLD = (255, 226, 150)
PAW_SHADOW = (52, 36, 88)
PIP_EMPTY = (60, 52, 86)
LEVELS = [
    (36, 32, 51),     # 0 Deep Space        #242033
    (69, 51, 107),    # 1 Dark Violet       #45336B
    (104, 72, 166),   # 2 Galaxy Purple     #6848A6
    (150, 113, 217),  # 3 Nebula Purple     #9671D9
    (201, 167, 255),  # 4 Starlight Lavender #C9A7FF
]
LEVEL_NAMES = ["Deep Space", "Dark Violet", "Galaxy Purple", "Nebula Purple", "Starlight Lavender"]
GREEN_LEVELS = LEVELS           # backwards-compatible alias (now Purple Galaxy)
PAW_COLOR = (255, 238, 196, 240)  # warm cream #FFEEC4

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MONTH_LABEL_Y = GY - 42           # 76: clears 13px subtitle (y<=64) and row-0 2x ears (y>=93)


def get_font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    """Pillow's bundled FreeType font: identical on every platform, no system fonts needed."""
    return ImageFont.load_default(size=size)


def draw_pawprint(d: ImageDraw.ImageDraw, cx: int, cy: int, color=PAW_COLOR) -> None:
    """Crisp pixel-art pawprint centred at (cx, cy); fits inside an 18px cell (or 12px fallback)."""
    if CELL >= 16:
        # 11x9 pawprint: 7x5 notched pad + four 2x2 toe beans
        d.rectangle([cx - 2, cy, cx + 2, cy + 3], fill=color)
        d.rectangle([cx - 3, cy + 1, cx + 3, cy + 3], fill=color)
        d.rectangle([cx - 2, cy + 4, cx - 1, cy + 4], fill=color)
        d.rectangle([cx + 1, cy + 4, cx + 2, cy + 4], fill=color)
        for tx, ty in ((cx - 5, cy - 2), (cx - 2, cy - 4), (cx + 1, cy - 4), (cx + 4, cy - 2)):
            d.rectangle([tx, ty, tx + 1, ty + 1], fill=color)
        return

    d.rectangle([cx - 2, cy, cx + 1, cy + 2], fill=color)
    for px, py in ((cx - 3, cy - 2), (cx + 3, cy - 2)):
        d.rectangle([px, py, px, py + 1], fill=color)
    for px in (cx - 1, cx + 1):
        d.rectangle([px, cy - 3, px, cy - 2], fill=color)
    for px, py in ((cx - 2, cy + 2), (cx + 1, cy + 2)):
        d.point((px, py), fill=(0, 0, 0, 0))


def sprite_origin(b: Dict[str, Any]) -> Tuple[int, int]:
    """Top-left screen px of a beat's sprite: horizontally centred on b['x']+16, feet on the row baseline."""
    return round(b["x"] + 16 - CENTER_X * SCALE), round(b["y"] + 21 - BASELINE_Y * SCALE) + int(b.get("dy", 0))


def anchor_screen(b: Dict[str, Any], name: str) -> Tuple[float, float]:
    """Screen position of a named sprite anchor (nose / paw / baseline), honouring facing direction."""
    ax, ay = get_anchors(b["state"], b["frame"])[name]
    if b["facing_left"]:
        ax = 32 - ax
    ox, oy = sprite_origin(b)
    return ox + ax * SCALE, oy + ay * SCALE


def _x_for_anchor(state: str, frame: int, name: str, fl: bool, target_x: float) -> int:
    """Planner-style x that puts the named anchor on target_x."""
    ax = get_anchors(state, frame)[name][0]
    if fl:
        ax = 32 - ax
    return round(target_x - ax * SCALE + CENTER_X * SCALE - 16)


def _smooth(t: float) -> float:
    s = t * t * (3 - 2 * t)
    return 0.65 * s + 0.35 * t          # eased but never stalls completely


def _short_status(s: str) -> str:
    """Planner statuses are already short footer text; just sanitise and bound the length."""
    return s.replace("✦", "").strip()[:60]


def compute_month_labels(
    grid_days: Dict[Tuple[int, int], Dict[str, Any]],
    font: ImageFont.ImageFont | None = None,
    min_gap: float = 4.0,
) -> List[Tuple[int, str]]:
    """
    Compute non-overlapping (col, label) month headers from actual dates in grid_days.

    Follows the Monday-on-or-before-the-1st rule: each (year, month) present in the
    calendar is anchored on the Monday on or before date(year, month, 1). Labels whose
    anchor falls outside the calendar window or lacks horizontal space (against the
    grid's right edge or an earlier placed label) are suppressed rather than shifted.
    """
    if not grid_days:
        return []

    label_font = font or get_font(11)
    date_to_col: Dict[date, int] = {}
    week_sunday_to_col: Dict[date, int] = {}
    months_present: Set[Tuple[int, int]] = set()
    valid_cols: List[int] = []

    for (col, _row), info in grid_days.items():
        if not info or "date" not in info or not (0 <= col < WEEKS):
            continue
        dt = date.fromisoformat(info["date"])
        date_to_col[dt] = col
        week_sunday = dt - timedelta(days=(dt.weekday() + 1) % 7)
        week_sunday_to_col.setdefault(week_sunday, col)
        months_present.add((dt.year, dt.month))
        valid_cols.append(col)

    if not date_to_col:
        return []

    min_date = min(date_to_col)
    max_date = max(date_to_col)
    grid_right = GX + max(valid_cols) * STEP + CELL

    candidates: List[Tuple[int, date, str]] = []
    for year, month in sorted(months_present):
        first_day = date(year, month, 1)
        anchor = first_day - timedelta(days=first_day.weekday())
        if anchor < min_date or anchor > max_date:
            continue
        col = date_to_col.get(anchor)
        if col is None:
            col = week_sunday_to_col.get(anchor - timedelta(days=1))
        if col is None:
            continue
        candidates.append((col, first_day, MONTHS[month - 1]))

    candidates.sort(key=lambda item: (item[0], item[1]))

    placed: List[Tuple[int, str]] = []
    prev_end_x = -float("inf")
    for col, _first_day, label in candidates:
        x = GX + col * STEP
        width = float(label_font.getlength(label))
        if x + max(width, float(STEP)) > grid_right:
            continue
        if placed and x < prev_end_x + min_gap:
            continue
        placed.append((col, label))
        prev_end_x = x + width

    return placed


# ---------------------------------------------------------------------------
# Pacing (all durations in ms; GIF delays are multiples of 10 ms)
# ---------------------------------------------------------------------------
PACE = {
    "rest_frames": 4, "rest_dur": 200,
    "wake_frames": 3, "wake_dur": 150,
    "look_frames": 4, "look_dur": 150,
    "glance_dur": 140,
    "run_dur": 80, "walk_dur": 100,
    "px_per_run_frame": 30, "min_run_frames": 3, "max_run_frames": 28,
    "sniff_dur": 120, "paw_dur": 110, "touch_hold": 380, "happy_dur": 110,
    "outro_idle": 6, "outro_idle_dur": 150, "outro_rest": 5, "end_dur": 380,
}

# Allowed loop duration (seconds) by number of visits. Five visits -> 30-35 s.
DURATION_BAND_S = {0: (8.0, 12.0), 1: (12.0, 16.0), 2: (17.0, 21.0), 3: (22.0, 26.0), 4: (26.0, 30.0), 5: (30.0, 35.0)}
MAX_LOOP_MS = 35000

# Deterministic frame-sequence variants, picked by a hash of the target's date + coordinates.
# index 7 (== sprite frame 3) is the settled "nose on the square" frame that ends every sniff
SNIFF_VARIANTS = [(0, 1, 2, 1, 0, 1, 7), (0, 2, 1, 3, 2, 1, 7), (1, 0, 1, 2, 3, 2, 7)]
SNIFF_NEW = (0, 1, 2, 3, 2, 1, 2, 3, 7)
PAW_VARIANTS = [(0, 1, 2, 3, 5), (0, 2, 1, 3, 4, 5), (1, 2, 3, 4, 5)]   # frame 3 = contact/stamp, exactly once
PAW_NEW = (0, 1, 2, 3, 4, 5)
HAPPY_VARIANTS = [(0, 1, 2, 3, 0, 1, 2, 3), (1, 0, 3, 2, 1, 0, 1, 2), (2, 3, 2, 1, 0, 1, 0, 1)]
HAPPY_NEW = (0, 1, 2, 3, 0, 1, 2, 3, 0, 1, 2, 3)
HOP_NEW = (0, -1, -2, -2, -1, 0, 0, -1, -2, -2, -1, 0)   # celebratory hops (px, 2x sprite space)
GLANCE_SEQ = (0, 1, 2, 3)


def duration_band(n_visits: int) -> Tuple[float, float]:
    return DURATION_BAND_S[min(max(n_visits, 0), 5)]


def _fit_duration(beats: List[Dict[str, Any]], n_visits: int) -> None:
    """If the loop falls outside its band, rescale beat durations to the band's centre (multiples of 10 ms)."""
    lo, hi = duration_band(n_visits)
    total = sum(b["dur"] for b in beats)
    if total <= 0 or lo * 1000 <= total <= hi * 1000:
        return
    k = ((lo + hi) / 2.0 * 1000.0) / float(total)
    for b in beats:
        b["dur"] = max(40, int(round(b["dur"] * k / 10.0) * 10))


def _run_frames(pts, total, fl, src_for, dur_run, dur_walk, aim, trail_from, out_append, mk):
    """Emit `total` eased running frames along polyline `pts` (walk at both ends for long runs)."""
    for k in range(1, total + 1):
        t = _smooth(k / total)
        seg = t * (len(pts) - 1)
        i0 = min(int(seg), len(pts) - 2)
        f = seg - i0
        x = round(pts[i0][0] + (pts[i0 + 1][0] - pts[i0][0]) * f)
        y = round(pts[i0][1] + (pts[i0 + 1][1] - pts[i0][1]) * f)
        slow = total >= 6 and (k <= 2 or k > total - 2)
        b = mk(src_for(k), x=x, y=y, facing_left=fl, state="walk" if slow else "run", frame=k,
               dur=dur_walk if slow else dur_run)
        if aim is not None:
            b["aim"] = aim
            b["aim_k"] = k / float(total)
        if trail_from is not None and k <= 3:
            b["trail"] = (trail_from, 1.0 - (k - 1) / 3.0)
        out_append(b)


def expand_timeline(timeline: List[Dict[str, Any]], target_aligned: bool = True) -> List[Dict[str, Any]]:
    """Turn the planner's coarse timeline into the final beat list (smooth, paced, deterministic)."""
    out: List[Dict[str, Any]] = []
    groups: List[List[Dict[str, Any]]] = []
    for it in timeline:
        if (groups and groups[-1][0]["state"] == it["state"]
                and groups[-1][0].get("target") == it.get("target")
                and bool(groups[-1][0].get("glance")) == bool(it.get("glance"))):
            groups[-1].append(it)
        else:
            groups.append([it])

    n_visits = sum(1 for g in groups if g[0]["state"] == "paw_touch")
    P = PACE

    def beat(src, **kw):
        b = {"x": src["x"], "y": src["y"], "facing_left": src["facing_left"], "state": src["state"],
             "frame": 0, "status": src["status"], "target": src.get("target"), "paws": set(src["paws"]),
             "sparkle": False, "dur": 100, "paw_alpha": 1.0, "stamp": None, "age": 0, "dy": 0,
             "happy_k": 0.0, "progress": src.get("progress", 0), "total": src.get("total", 0),
             "aim": None, "aim_k": 0.0, "trail": None, "new": False}
        b.update(kw)
        return b

    def aligned_sniff_x(grp) -> Tuple[int, int] | None:
        """Where the following sniff group will stand (so the run ends exactly there)."""
        tgt = grp[0].get("target")
        if not tgt or not target_aligned:
            return None
        fl = grp[0]["facing_left"]
        tcx = GX + tgt["col"] * STEP + CELL / 2
        return _x_for_anchor("sniff", 0, "nose", fl, tcx), grp[0]["y"]

    last_pos = (timeline[0]["x"], timeline[0]["y"])
    last_target = None
    for gi, g in enumerate(groups):
        st = g[0]["state"]
        first, last = g[0], g[-1]
        nxt = groups[gi + 1] if gi + 1 < len(groups) else None
        if st == "idle" and gi == 0:
            for k in range(P["rest_frames"]):
                out.append(beat(first, state="rest", frame=k % 4, dur=P["rest_dur"]))
            for k in range(P["wake_frames"]):
                out.append(beat(first, state="idle", frame=k % 4, dur=P["wake_dur"]))
        elif st == "idle":                               # final: settle back to sleep, paws fade
            for k in range(P["outro_idle"]):
                out.append(beat(first, state="idle", frame=k % 4, dur=P["outro_idle_dur"]))
            n_outro = P["outro_rest"]
            for k in range(n_outro):
                a = 0.0 if k == n_outro - 1 else round(max(0.0, 1.0 - (k + 1) / float(n_outro)), 2)
                out.append(beat(first, state="rest", frame=k % 4, dur=P["rest_dur"], paw_alpha=a,
                                status=timeline[0]["status"], progress=0))
            out[-1]["dur"] = P["end_dur"]
            out[-1]["frame"] = 0
        elif st == "run":
            end_pt = (last["x"], last["y"])
            aim = last.get("aim")
            if nxt is not None and nxt[0]["state"] == "sniff":
                al = aligned_sniff_x(nxt)
                if al:
                    end_pt = al
            pts = [last_pos] + [(it["x"], it["y"]) for it in g[:-1]] + [end_pt]
            px_dist = sum(math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1))
            if px_dist <= 24:
                total = 1
            else:
                total = max(P["min_run_frames"], min(P["max_run_frames"], round(px_dist / P["px_per_run_frame"])))
            fl = first["facing_left"]
            _run_frames(pts, total, fl, lambda k: g[min(k * len(g) // total, len(g) - 1)],
                        P["run_dur"], P["walk_dur"], aim, last_target, out.append, beat)
            last_pos = end_pt
        elif st == "look_around":
            if first.get("glance"):
                for k, fr in enumerate(GLANCE_SEQ):
                    out.append(beat(first, state="look_around", frame=fr, dur=P["glance_dur"]))
            else:
                for k in range(P["look_frames"]):
                    out.append(beat(first, state="look_around", frame=k % 4, dur=P["look_dur"]))
        elif st in ("sniff", "paw_touch", "happy"):
            tgt = first.get("target")
            is_new = bool(tgt and tgt.get("is_new"))
            seed = first.get("seed", 0)
            x, y, fl = first["x"], first["y"], first["facing_left"]
            tcx = GX + tgt["col"] * STEP + CELL / 2 if tgt else None
            if tgt and target_aligned:
                if st == "sniff":
                    x = _x_for_anchor("sniff", 0, "nose", fl, tcx)
                else:
                    x = _x_for_anchor("paw_touch", 3, "paw", fl, tcx)
            if st == "sniff":
                frames = SNIFF_NEW if is_new else SNIFF_VARIANTS[seed % len(SNIFF_VARIANTS)]
                m = len(frames)
                for idx, fr in enumerate(frames):
                    lerp = 1.0 if idx == m - 1 else (idx + 1) / float(m)
                    px = round(last_pos[0] + (x - last_pos[0]) * lerp)
                    dur = P["sniff_dur"] + (15 if is_new else 0) + (30 if idx == m - 1 else 0)
                    out.append(beat(first, x=px, y=y, state="sniff", frame=fr,
                                    dur=dur, sparkle=True, age=idx, new=is_new))
            elif st == "paw_touch":
                frames = PAW_NEW if is_new else PAW_VARIANTS[(seed >> 3) % len(PAW_VARIANTS)]
                stamped = False
                for idx, fr in enumerate(frames):
                    first_contact = (fr == 3 and not stamped)
                    dur = P["touch_hold"] if first_contact else P["paw_dur"]
                    if is_new:
                        dur += 20
                    b = beat(first, x=x, y=y, state="paw_touch", frame=fr, dur=dur,
                             sparkle=True, age=4 + idx, new=is_new)
                    if tgt:
                        cell = (tgt["col"], tgt["row"])
                        b["paws"].discard(cell)
                        if stamped or fr >= 3:
                            b["paws"].add(cell)
                        if first_contact:
                            b["stamp"] = cell
                            stamped = True
                        if stamped:                      # progress is only counted once the paw lands
                            b["progress"] = first.get("progress", 0) + 1
                            if not is_new:
                                b["status"] = f"PAWPRINT VERIFIED · {tgt['rank']} / {first.get('total', 0)}"
                    out.append(b)
            else:
                frames = HAPPY_NEW if is_new else HAPPY_VARIANTS[(seed >> 5) % len(HAPPY_VARIANTS)]
                m = len(frames)
                for idx, fr in enumerate(frames):
                    hk = max(0.0, 1.0 - idx / float(max(1, m)))
                    dy = HOP_NEW[idx % len(HOP_NEW)] * (1 if tgt["row"] == 0 else 2) if is_new else 0
                    out.append(beat(first, x=x, y=y, state="happy", frame=fr,
                                    dur=P["happy_dur"] + (10 if is_new else 0),
                                    age=8 + idx, happy_k=hk, dy=dy, new=is_new,
                                    sparkle=is_new or idx < 2))
                last_target = tgt
            last_pos = (x, y)

    _fit_duration(out, n_visits)
    return out


PIP, PIP_GAP = 10, 8


def footer_geometry(n_pips: int, label_w: float) -> Dict[str, Tuple[int, int, int, int]]:
    """Bounding boxes (x0, y0, x1, y1) of the footer elements; the renderer draws from these."""
    legend_x0 = W - GUTTER_LEFT - 144 - 34
    pips_right = legend_x0 - 30
    pips_w = n_pips * PIP + max(0, n_pips - 1) * PIP_GAP
    pips_x0 = pips_right - pips_w
    label_x0 = int(pips_x0 - 12 - label_w)
    return {
        "status": (GUTTER_LEFT - 2, H - 43, label_x0 - 16, H - 28),
        "label": (label_x0, H - 41, pips_x0 - 12, H - 28),
        "pips": (pips_x0, H - 40, pips_right, H - 30),
        "legend": (legend_x0, H - 41, W - GUTTER_LEFT, H - 28),
    }


def _paw_layer(paws: Set[Tuple[int, int]], alpha: float, stamp_age: Dict[Tuple[int, int], int]) -> Image.Image:
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for (c, r) in sorted(paws):
        x0, y0 = cell_origin(c, r)
        a = int(PAW_COLOR[3] * alpha)
        if a <= 0:
            continue
        age = stamp_age.get((c, r), 99)
        cx, cy = x0 + CELL // 2, y0 + CELL // 2 - 1
        # one-pixel deep-violet shadow keeps the cream paw legible on light lavender cells
        draw_pawprint(d, cx + 1, cy + 1, PAW_SHADOW + (int(210 * alpha),))
        col = (255, 248, 224, a) if age == 0 else PAW_COLOR[:3] + (a,)
        draw_pawprint(d, cx, cy, col)
    return layer


def _build_shared_palette(must: List[Tuple[int, int, int]], counts: Counter) -> Image.Image:
    """Build a <=255-color palette that preserves every critical RGB color exactly under quantize()."""
    reserved = list(dict.fromkeys(must))
    extras = [
        c for c, _ in counts.most_common()
        if c not in reserved and all(max(abs(a - b) for a, b in zip(c, m)) > 8 for m in reserved)
    ]
    colors = (reserved + extras)[:255]

    probe = Image.new("RGB", (len(reserved), 1))
    for i, c in enumerate(reserved):
        probe.putpixel((i, 0), c)

    def _make_pal(pal_colors: List[Tuple[int, int, int]]) -> Image.Image:
        p = Image.new("P", (1, 1))
        p.putpalette([v for c in pal_colors for v in c] + [0] * (768 - 3 * len(pal_colors)))
        return p

    pal = _make_pal(colors)
    q = probe.quantize(palette=pal, dither=Image.Dither.NONE).convert("RGB")
    mapped = [q.getpixel((i, 0)) for i in range(len(reserved))]
    bad = [r for r, m in zip(reserved, mapped) if r != m]
    if bad:
        colors = reserved + [
            c for c in colors[len(reserved):]
            if all(max(abs(a - b) for a, b in zip(c, bcol)) > 20 for bcol in bad)
        ]
        pal = _make_pal(colors)
        q = probe.quantize(palette=pal, dither=Image.Dither.NONE).convert("RGB")
        if any(r != q.getpixel((i, 0)) for i, r in enumerate(reserved)):
            pal = _make_pal(reserved)
    return pal


def best_day(grid_days: Dict[Tuple[int, int], Dict[str, Any]], fallback: Dict[str, Any] | None = None):
    """Header 'Best day': same rule as Top-5 ranking (highest count, then most recent date)."""
    active = [v for v in grid_days.values() if v and int(v.get("count", 0) or 0) > 0]
    top = select_top_targets(active, limit=1)
    return top[0] if top else fallback


def render_gif(
    grid_days: Dict[Tuple[int, int], Dict[str, Any]],
    timeline: List[Dict[str, Any]],
    total_commits: int,
    peak_day: Dict[str, Any] | None,
    username: str = "SamSurve",
    output_path: str = "dist/contribution-doggo.gif",
) -> None:
    t0 = time.time()
    f_title, f_sub, f_small = get_font(18), get_font(13), get_font(11)

    # ---- static base card (includes the whole grid; only effects change per frame)
    base = Image.new("RGBA", (W, H), BG)
    d = ImageDraw.Draw(base)
    d.rounded_rectangle(
        [CARD_MARGIN, CARD_MARGIN, W - CARD_MARGIN - 1, H - CARD_MARGIN - 1],
        radius=14,
        fill=PANEL,
        outline=BORDER,
        width=1,
    )
    icon_raw = render_corgi_frame("idle", 0)
    icon = icon_raw.resize((48, 33), Image.NEAREST)
    base.paste(icon, (GUTTER_LEFT, 24), icon)
    d.text((94, 24), "Contribution Doggo", fill=TEXT, font=f_title)
    d.text((94, 48), f"@{username}  ·  {total_commits:,} contributions in the last year", fill=MUTED, font=f_sub)
    shown_best = best_day(grid_days, peak_day)
    if shown_best:
        s = f"Best day  {shown_best['count']} on {shown_best['date']}"
        d.text((W - GUTTER_LEFT - d.textlength(s, font=f_sub), 34), s, fill=MUTED, font=f_sub)

    for col, label in compute_month_labels(grid_days, font=f_small):
        d.text((GX + col * STEP, MONTH_LABEL_Y), label, fill=FAINT, font=f_small)
    for r, name in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        d.text((GUTTER_LEFT, GY + r * STEP + 3), name, fill=FAINT, font=f_small)
    for col in range(WEEKS):
        for row in range(7):
            info = grid_days.get((col, row))
            lvl = info["level"] if info else 0
            x0, y0 = cell_origin(col, row)
            d.rounded_rectangle(
                [x0, y0, x0 + CELL - 1, y0 + CELL - 1],
                radius=3,
                fill=LEVELS[lvl],
                outline=EMPTY_BORDER if lvl == 0 else None,
                width=1 if lvl == 0 else 0,
            )

    # Footer divider + Legend
    d.line([GUTTER_LEFT, H - 56, W - GUTTER_LEFT, H - 56], fill=FOOTER_RULE, width=1)
    lx, ly = W - GUTTER_LEFT - 144, H - 41
    d.text((lx - 34, ly), "Less", fill=FAINT, font=f_small)
    for i, c in enumerate(LEVELS):
        d.rounded_rectangle(
            [lx + i * 17, ly, lx + i * 17 + 12, ly + 12],
            radius=2,
            fill=c,
            outline=EMPTY_BORDER if i == 0 else None,
            width=1 if i == 0 else 0,
        )
    d.text((lx + 5 * 17 + 4, ly), "More", fill=FAINT, font=f_small)

    # ---- expand + render
    beats = expand_timeline(timeline)
    sprites: Dict[Tuple[str, int, bool], Image.Image] = {}
    stamp_seen: Dict[Tuple[int, int], int] = {}
    rgb_frames: List[Image.Image] = []
    durations: List[int] = []
    counts: Counter = Counter()

    for idx, b in enumerate(beats):
        fr = base.copy()
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        tgt = b["target"]

        if b["stamp"]:
            stamp_seen[b["stamp"]] = idx
        stamp_age = {k: idx - v for k, v in stamp_seen.items()}
        paws = b["paws"]

        # target highlight: soft tint + hairline ring, enhanced for newly committed squares
        if tgt and (b["sparkle"] or b["state"] in ("paw_touch", "happy")):
            tx0, ty0 = cell_origin(tgt["col"], tgt["row"])
            is_new = bool(tgt.get("is_new"))
            k = min(1.0, (b["age"] + 1) / 3.0) if b["state"] != "happy" else b.get("happy_k", 0.5)
            k = max(0.0, min(1.0, k))
            fill_alpha = int((115 if is_new else 60) * k)
            ring_alpha = int((240 if is_new else 195) * k)
            od.rounded_rectangle([tx0, ty0, tx0 + CELL - 1, ty0 + CELL - 1], radius=2,
                                 fill=PALE_GOLD + (fill_alpha,))
            od.rounded_rectangle([tx0 - 2, ty0 - 2, tx0 + CELL + 1, ty0 + CELL + 1], radius=4,
                                 outline=GOLD + (ring_alpha,), width=2 if is_new else 1)
            if is_new:
                od.rounded_rectangle([tx0 - 4, ty0 - 4, tx0 + CELL + 3, ty0 + CELL + 3], radius=5,
                                     outline=(255, 236, 190, int(130 * k)), width=1)
            if b["state"] == "sniff":                    # scent wisps: rising dots (more for new commits)
                n_dots = 5 if is_new else 3
                for j in range(n_dots):
                    ph = ((b["frame"] % 4) * 0.6 + j * 0.75) % 3.0
                    sx = tx0 + 1 + (j * 3) % (CELL - 2) + round(math.sin(ph * 2.2 + j) * 1.5)
                    sy = ty0 - 4 - int(ph * (3.5 if is_new else 2.5))
                    od.rectangle([sx, sy, sx + 1, sy + 1], fill=(255, 236, 190, int(215 * (1 - ph / 3.4))))
            if is_new and b["state"] == "happy" and b["sparkle"]:
                sp = b["frame"] % 4
                for sx_off, sy_off in ((-3, -3), (CELL + 2, -2), (-2, CELL + 2), (CELL + 2, CELL + 1)):
                    px, py = tx0 + sx_off + (sp % 2), ty0 + sy_off - (sp % 2)
                    od.rectangle([px, py, px + 1, py + 1], fill=GOLD + (220,))
            if b["stamp"] or (stamp_age.get((tgt["col"], tgt["row"]), 99) in (1, 2)):
                a = stamp_age.get((tgt["col"], tgt["row"]), 0)
                rr = 8 + a * 2
                cx, cy = tx0 + CELL // 2, ty0 + CELL // 2
                od.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=(255, 236, 190, 150 - 55 * a), width=1)

        # soft approach ring on the next target, and a fading trail ring on the one just left
        for ring_tgt, strength in ((b.get("aim"), 0.25 + 0.75 * b.get("aim_k", 0.0)),
                                   (b["trail"][0], b["trail"][1]) if b.get("trail") else (None, 0.0)):
            if ring_tgt is not None and strength > 0:
                rx0, ry0 = cell_origin(ring_tgt["col"], ring_tgt["row"])
                od.rounded_rectangle([rx0 - 2, ry0 - 2, rx0 + CELL + 1, ry0 + CELL + 1], radius=4,
                                     outline=GOLD + (int(150 * strength),), width=1)

        fr = Image.alpha_composite(fr, ov)
        fr = Image.alpha_composite(fr, _paw_layer(paws, b["paw_alpha"], {k: v for k, v in stamp_age.items() if v == 0}))

        # dog: shadow + sprite
        key = (b["state"], b["frame"], b["facing_left"])
        if key not in sprites:
            s = render_corgi_frame(*key)
            sprites[key] = s.resize((SPR_W, SPR_H), Image.NEAREST)
        spr = sprites[key]
        sx, sy = sprite_origin(b)
        sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(sh).ellipse([sx + 10, sy + SPR_H - 5, sx + SPR_W - 10, sy + SPR_H + 3], fill=(0, 0, 0, 75))
        fr = Image.alpha_composite(fr, sh)
        fr.alpha_composite(spr, (sx, sy)) if 0 <= sx <= W - SPR_W and 0 <= sy <= H - SPR_H else fr.paste(spr, (sx, sy), spr)

        # status line (Purple Galaxy LED) + progress pips
        dd = ImageDraw.Draw(fr)
        pulse = 1 if b["state"] == "rest" else (idx // 3) % 2
        is_new_status = "NEW COMMIT" in b["status"]
        led = GOLD if is_new_status else (LEVELS[4] if pulse else LEVELS[3])
        dd.ellipse([GUTTER_LEFT - 2, H - 41, GUTTER_LEFT + 8, H - 31], outline=LEVELS[3] if pulse else BORDER, width=1)
        dd.ellipse([GUTTER_LEFT, H - 39, GUTTER_LEFT + 6, H - 33], fill=led)
        dd.text((GUTTER_LEFT + 16, H - 43), _short_status(b["status"]),
                fill=(GOLD if is_new_status else TEXT) if b["state"] != "rest" else MUTED, font=f_sub)
        n_pips = int(b.get("total", 0))
        if n_pips > 0:
            lab = f"TOP {n_pips} DAYS"
            geo = footer_geometry(n_pips, dd.textlength(lab, font=f_small))
            px0 = geo["pips"][0]
            for j in range(n_pips):
                x_p = px0 + j * (PIP + PIP_GAP)
                if j < b.get("progress", 0):
                    dd.rounded_rectangle([x_p, H - 40, x_p + PIP - 1, H - 40 + PIP - 1], radius=2, fill=GOLD)
                else:
                    # the pip of the visit currently in flight gets a lavender outline
                    cur = (j == b.get("progress", 0) and b["state"] in ("run", "walk", "sniff", "paw_touch"))
                    dd.rounded_rectangle([x_p, H - 40, x_p + PIP - 1, H - 40 + PIP - 1], radius=2,
                                         fill=PIP_EMPTY, outline=LEVELS[4] if cur else None, width=1 if cur else 0)
            dd.text((geo["label"][0], H - 41), lab, fill=FAINT, font=f_small)
        if b["state"] == "rest":                          # tiny pixel "z"
            zk = b["frame"] % 4
            zx, zy = sx + SPR_W - 8 + zk * 2, sy - 2 - zk * 2
            for (px, py) in ((0, 0), (1, 0), (2, 0), (2, 1), (1, 2), (0, 3), (0, 4), (1, 4), (2, 4)):
                dd.rectangle([zx + px * 2, zy + py * 2, zx + px * 2 + 1, zy + py * 2 + 1], fill=FAINT if zk % 2 == 0 else MUTED)

        rgb = fr.convert("RGB")
        rgb_frames.append(rgb)
        durations.append(b["dur"])
        counts.update({c: n for n, c in rgb.getcolors(W * H)})

    # ---- one shared palette for every frame (no flicker, crisp pixels, no dithering)
    # The five Purple Galaxy levels go first so they are always palette indices 0-4 and exact.
    must = list(LEVELS) + [tuple(v[:3]) for v in SPRITE_PALETTE.values() if v[3]] + [
        BG, PANEL, BORDER, EMPTY_BORDER, FOOTER_RULE, TEXT, MUTED, FAINT, GOLD, PALE_GOLD,
        PAW_COLOR[:3], PAW_SHADOW, PIP_EMPTY,
    ]
    pal = _build_shared_palette(must, counts)
    frames = [f.quantize(palette=pal, dither=Image.Dither.NONE) for f in rgb_frames]

    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    frames[0].save(out_file, save_all=True, append_images=frames[1:], duration=durations, loop=0, optimize=False)
    print(f"Successfully generated {out_file} ({len(frames)} frames, {sum(durations)/1000:.1f}s) "
          f"in {time.time()-t0:.2f}s! Size: {out_file.stat().st_size / 1024:.1f} KB")
