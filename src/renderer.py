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

# Palette (GitHub contribution levels preserved identically)
BG = (6, 9, 14)
PANEL = (13, 17, 23)
BORDER = (30, 37, 46)
EMPTY_BORDER = (36, 44, 56)
FOOTER_RULE = (24, 30, 40)
TEXT = (240, 246, 252)
MUTED = (145, 152, 161)
FAINT = (110, 118, 129)
GOLD = (248, 200, 96)
LEVELS = [(22, 27, 34), (14, 68, 41), (0, 109, 50), (38, 166, 65), (57, 211, 83)]
GREEN_LEVELS = LEVELS           # backwards-compatible alias
PAW_COLOR = (255, 238, 196, 240)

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
    return round(b["x"] + 16 - CENTER_X * SCALE), round(b["y"] + 21 - BASELINE_Y * SCALE)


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
    s = s.replace("✦", "").strip()
    if ":" in s:
        s = s.split(":", 1)[1].strip()
    return s[:70]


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


MAX_LOOP_MS = 59000


def _visit_budget(n_visits: int) -> Dict[str, Any]:
    """Return dynamic frame/duration budget parameters (all durations multiples of 10ms)."""
    if n_visits == 0:
        return {
            "intro_rest": 6, "intro_idle": 4, "look": 6, "outro_idle": 4, "outro_rest": 4,
            "rest_dur": 220, "idle_dur": 160, "look_dur": 180, "end_dur": 400,
            "ord_sniff": (0, 1, 7), "ord_paw": (0, 1, 2, 3, 5), "ord_happy": (0, 1),
            "new_sniff": (0, 1, 2, 3, 7), "new_paw": (0, 1, 2, 3, 4, 5), "new_happy": (0, 1, 2, 3, 0, 1),
            "run_dur": 90, "walk_dur": 110, "sniff_dur": 120, "paw_dur": 100, "touch_dur": 220, "happy_dur": 110,
        }
    if n_visits <= 15:
        return {
            "intro_rest": 6, "intro_idle": 3, "look": 6, "outro_idle": 3, "outro_rest": 5,
            "rest_dur": 220, "idle_dur": 150, "look_dur": 170, "end_dur": 380,
            "ord_sniff": (0, 1, 7), "ord_paw": (0, 1, 2, 3, 5), "ord_happy": (0, 1),
            "new_sniff": (0, 1, 2, 3, 7), "new_paw": (0, 1, 2, 3, 4, 5), "new_happy": (0, 1, 2, 3, 0, 1),
            "run_dur": 90, "walk_dur": 110, "sniff_dur": 120, "paw_dur": 100, "touch_dur": 220, "happy_dur": 120,
        }
    if n_visits <= 65:
        return {
            "intro_rest": 4, "intro_idle": 2, "look": 4, "outro_idle": 2, "outro_rest": 5,
            "rest_dur": 200, "idle_dur": 140, "look_dur": 160, "end_dur": 360,
            "ord_sniff": (0, 1, 7), "ord_paw": (0, 1, 2, 3, 5), "ord_happy": (0, 1),
            "new_sniff": (0, 1, 2, 3, 7), "new_paw": (0, 1, 2, 3, 4, 5), "new_happy": (0, 1, 2, 3, 0, 1),
            "run_dur": 90, "walk_dur": 110, "sniff_dur": 110, "paw_dur": 90, "touch_dur": 220, "happy_dur": 110,
        }
    if n_visits <= 90:
        return {
            "intro_rest": 4, "intro_idle": 2, "look": 3, "outro_idle": 2, "outro_rest": 4,
            "rest_dur": 160, "idle_dur": 120, "look_dur": 140, "end_dur": 300,
            "ord_sniff": (0, 7), "ord_paw": (1, 3, 5), "ord_happy": (1,),
            "new_sniff": (0, 2, 7), "new_paw": (0, 1, 2, 3, 4, 5), "new_happy": (0, 1, 2, 3),
            "run_dur": 80, "walk_dur": 90, "sniff_dur": 90, "paw_dur": 80, "touch_dur": 150, "happy_dur": 90,
        }
    # Dense calendar (> 90 active days): reduce dwell time while visiting every single active cell
    return {
        "intro_rest": 3, "intro_idle": 1, "look": 2, "outro_idle": 1, "outro_rest": 4,
        "rest_dur": 130, "idle_dur": 100, "look_dur": 110, "end_dur": 240,
        "ord_sniff": (7,), "ord_paw": (2, 3), "ord_happy": (),
        "new_sniff": (0, 2, 7), "new_paw": (1, 2, 3, 5), "new_happy": (0, 1),
        "run_dur": 60, "walk_dur": 70, "sniff_dur": 70, "paw_dur": 70, "touch_dur": 110, "happy_dur": 80,
    }


def expand_timeline(timeline: List[Dict[str, Any]], target_aligned: bool = True) -> List[Dict[str, Any]]:
    """Turn the planner's coarse timeline into the final beat list with a dynamic duration budget."""
    out: List[Dict[str, Any]] = []
    groups: List[List[Dict[str, Any]]] = []
    for it in timeline:
        if groups and groups[-1][0]["state"] == it["state"] and groups[-1][0].get("target") == it.get("target"):
            groups[-1].append(it)
        else:
            groups.append([it])

    n_visits = sum(1 for g in groups if g[0]["state"] == "paw_touch")
    budget = _visit_budget(n_visits)

    def beat(src, **kw):
        b = {"x": src["x"], "y": src["y"], "facing_left": src["facing_left"], "state": src["state"],
             "frame": 0, "status": src["status"], "target": src.get("target"), "paws": set(src["paws"]),
             "sparkle": False, "dur": 100, "paw_alpha": 1.0, "stamp": None, "age": 0, "dy": 0,
             "happy_k": 0.0}
        b.update(kw)
        return b

    last_pos = (timeline[0]["x"], timeline[0]["y"])
    for gi, g in enumerate(groups):
        st = g[0]["state"]
        first, last = g[0], g[-1]
        if st == "idle" and gi == 0:
            for k in range(budget["intro_rest"]):
                out.append(beat(first, state="rest", frame=k % 4, dur=budget["rest_dur"],
                                status="Resting between patrols"))
            for k in range(budget["intro_idle"]):
                out.append(beat(first, state="idle", frame=k % 4, dur=budget["idle_dur"], status="Waking up..."))
        elif st == "idle":                               # final: settle back to sleep, paws fade
            for k in range(budget["outro_idle"]):
                out.append(beat(first, state="idle", frame=k % 4, dur=budget["idle_dur"], status="Back on guard"))
            n_outro = budget["outro_rest"]
            for k in range(n_outro):
                a = 0.0 if k == n_outro - 1 else round(max(0.0, 1.0 - (k + 1) / float(n_outro)), 2)
                out.append(beat(first, state="rest", frame=k % 4, dur=budget["rest_dur"], paw_alpha=a,
                                status="Resting between patrols"))
            out[-1]["dur"] = budget["end_dur"]
            out[-1]["frame"] = 0
        elif st == "run":
            pts = [last_pos] + [(it["x"], it["y"]) for it in g]
            px_dist = math.hypot(pts[-1][0] - pts[0][0], pts[-1][1] - pts[0][1])
            is_return = (gi >= len(groups) - 2)
            if is_return:
                total = max(3, min(8, round(px_dist / 55) + 2))
            elif n_visits > 90:
                total = 1 if px_dist <= 54 else max(2, min(4, round(px_dist / 64)))
            elif n_visits > 65:
                total = 1 if px_dist <= 40 else max(2, min(5, round(px_dist / 48)))
            else:
                total = 1 if px_dist <= 24 else (2 if px_dist <= 64 else max(3, min(7, round(px_dist / 36))))
            fl = first["facing_left"]
            for k in range(1, total + 1):
                t = _smooth(k / total)
                seg = t * (len(pts) - 1)
                i0 = min(int(seg), len(pts) - 2)
                f = seg - i0
                x = round(pts[i0][0] + (pts[i0 + 1][0] - pts[i0][0]) * f)
                y = round(pts[i0][1] + (pts[i0 + 1][1] - pts[i0][1]) * f)
                slow = total >= 3 and (k == 1 or k == total)
                out.append(beat(g[min(k * len(g) // total, len(g) - 1)], x=x, y=y, facing_left=fl,
                                state="walk" if slow else "run", frame=k,
                                dur=budget["walk_dur"] if slow else budget["run_dur"]))
            last_pos = (last["x"], last["y"])
        elif st == "look_around":
            for k in range(budget["look"]):
                out.append(beat(first, state="look_around", frame=k % 4, dur=budget["look_dur"]))
        elif st in ("sniff", "paw_touch", "happy"):
            tgt = first.get("target")
            is_new = bool(tgt and tgt.get("is_new"))
            x, y, fl = first["x"], first["y"], first["facing_left"]
            tcx = GX + tgt["col"] * STEP + CELL / 2 if tgt else None
            if tgt and target_aligned:
                if st == "sniff":
                    x = _x_for_anchor("sniff", 0, "nose", fl, tcx)
                else:
                    x = _x_for_anchor("paw_touch", 3, "paw", fl, tcx)
            if st == "sniff":
                frames = budget["new_sniff"] if is_new else budget["ord_sniff"]
                m = len(frames)
                for idx, fr in enumerate(frames):
                    lerp = 1.0 if idx == m - 1 else (idx + 1) / float(m)
                    px = round(last_pos[0] + (x - last_pos[0]) * lerp)
                    dur = budget["sniff_dur"] + (20 if is_new else 0) + (20 if idx == m - 1 else 0)
                    out.append(beat(first, x=px, y=y, state="sniff", frame=fr,
                                    dur=dur, sparkle=True, age=idx))
            elif st == "paw_touch":
                frames = budget["new_paw"] if is_new else budget["ord_paw"]
                for idx, fr in enumerate(frames):
                    dur = budget["touch_dur"] if fr == 3 else budget["paw_dur"]
                    if is_new:
                        dur += 20
                    b = beat(first, x=x, y=y, state="paw_touch", frame=fr, dur=dur,
                             sparkle=True, age=4 + idx)
                    if tgt:
                        cell = (tgt["col"], tgt["row"])
                        b["paws"].discard(cell)
                        if fr >= 3:
                            b["paws"].add(cell)
                        if fr == 3:
                            b["stamp"] = cell
                    out.append(b)
            else:
                frames = budget["new_happy"] if is_new else budget["ord_happy"]
                m = len(frames)
                for idx, fr in enumerate(frames):
                    hk = max(0.0, 1.0 - idx / float(max(1, m)))
                    out.append(beat(first, x=x, y=y, state="happy", frame=fr,
                                    dur=budget["happy_dur"] + (10 if is_new else 0),
                                    age=8 + idx, happy_k=hk,
                                    sparkle=is_new or idx == 0))
            last_pos = (x, y)

    # Cap total loop duration near MAX_LOOP_MS without skipping any square visits
    total_ms = sum(b["dur"] for b in out)
    if total_ms > MAX_LOOP_MS and total_ms > 0:
        scale = MAX_LOOP_MS / float(total_ms)
        for b in out:
            b["dur"] = max(30, int(round(b["dur"] * scale / 10.0) * 10))
    return out


def _paw_layer(paws: Set[Tuple[int, int]], alpha: float, stamp_age: Dict[Tuple[int, int], int]) -> Image.Image:
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for (c, r) in paws:
        x0, y0 = cell_origin(c, r)
        a = int(PAW_COLOR[3] * alpha)
        if a <= 0:
            continue
        age = stamp_age.get((c, r), 99)
        col = (255, 255, 255, a) if age == 0 else PAW_COLOR[:3] + (a,)
        draw_pawprint(d, x0 + CELL // 2, y0 + CELL // 2 - 1, col)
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
    if peak_day:
        s = f"Best day  {peak_day['count']} on {peak_day['date']}"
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
            k = min(1.0, (b["age"] + 1) / 2.0) if b["state"] != "happy" else b.get("happy_k", 0.5)
            k = max(0.0, min(1.0, k))
            fill_alpha = int((115 if is_new else 60) * k)
            ring_alpha = int((240 if is_new else 195) * k)
            od.rounded_rectangle([tx0, ty0, tx0 + CELL - 1, ty0 + CELL - 1], radius=2,
                                 fill=(255, 226, 150, fill_alpha))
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

        # status line
        dd = ImageDraw.Draw(fr)
        pulse = 1 if b["state"] == "rest" else (idx // 3) % 2
        dot_fill = (63, 185, 80) if pulse else (46, 140, 62)
        dd.ellipse([GUTTER_LEFT - 2, H - 41, GUTTER_LEFT + 8, H - 31], outline=(38, 166, 65) if pulse else BORDER, width=1)
        dd.ellipse([GUTTER_LEFT, H - 39, GUTTER_LEFT + 6, H - 33], fill=dot_fill)
        dd.text((GUTTER_LEFT + 16, H - 43), _short_status(b["status"]), fill=TEXT if b["state"] != "rest" else MUTED, font=f_sub)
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
    must = [tuple(v[:3]) for v in SPRITE_PALETTE.values() if v[3]] + LEVELS + [
        BG, PANEL, BORDER, EMPTY_BORDER, FOOTER_RULE, TEXT, MUTED, FAINT, GOLD
    ]
    pal = _build_shared_palette(must, counts)
    frames = [f.quantize(palette=pal, dither=Image.Dither.NONE) for f in rgb_frames]

    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    frames[0].save(out_file, save_all=True, append_images=frames[1:], duration=durations, loop=0, optimize=False)
    print(f"Successfully generated {out_file} ({len(frames)} frames, {sum(durations)/1000:.1f}s) "
          f"in {time.time()-t0:.2f}s! Size: {out_file.stat().st_size / 1024:.1f} KB")
