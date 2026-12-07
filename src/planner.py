"""
Pathfinding, target selection, and state machine planner for Contribution Doggo.
Selects the five highest-contribution days as exploration targets and plans the
visit sequence. Newly detected commits get a special celebration but never change the ranking.
"""
from __future__ import annotations

import math
import zlib
from datetime import date
from typing import Any, Dict, List, Set, Tuple

from src.layout import (
    CELL,
    GAP,
    GX,
    GY,
    STEP,
    WEEKS,
    corgi_cell_pos,
    corgi_sniff_pos,
)

MAX_TARGETS = 5

_MONTH_NAMES = [
    "JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE",
    "JULY", "AUGUST", "SEPTEMBER", "OCTOBER", "NOVEMBER", "DECEMBER",
]


def select_top_targets(active_days: List[Dict[str, Any]], limit: int = MAX_TARGETS) -> List[Dict[str, Any]]:
    """
    Returns the exploration targets: the `limit` (default 5) highest-contribution days.

    Rules:
    - Ranked by the public calendar's total daily ``count`` (never GraphQL ``commit_count``).
    - Ties are broken in favour of the more recent date.
    - Result is ordered highest -> lowest ranking, and each target gets ``rank`` (1-based).
    - Days with a non-positive count are never targets; an empty list yields [] (nothing invented).
    - Fewer than ``limit`` active days -> all of them.
    - Repeated grid coordinates / dates are deduplicated (new-commit flags are preserved).
    """
    if not active_days:
        return []

    deduped: Dict[Tuple[int, int], Dict[str, Any]] = {}
    for item in active_days:
        if int(item.get("count", 0) or 0) <= 0:
            continue
        key = (int(item["col"]), int(item["row"]))
        if key not in deduped:
            deduped[key] = dict(item)
            continue
        existing = deduped[key]
        if item.get("is_new") and not existing.get("is_new"):
            existing["is_new"] = True
        if item.get("new_commits_diff", 0) > existing.get("new_commits_diff", 0):
            existing["new_commits_diff"] = item["new_commits_diff"]
        if item.get("count", 0) > existing.get("count", 0):
            existing["count"] = item["count"]

    # count DESC, then date DESC (more recent first); col/row only as a final stable tiebreak
    ranked = sorted(
        deduped.values(),
        key=lambda d: (-int(d["count"]), _neg_date_key(d["date"]), -int(d["col"]), -int(d["row"])),
    )
    out: List[Dict[str, Any]] = []
    for i, item in enumerate(ranked[: max(0, int(limit))], start=1):
        t = dict(item)
        t["rank"] = i
        out.append(t)
    return out


def _neg_date_key(iso: str) -> int:
    return -date.fromisoformat(iso).toordinal()


# Backwards-compatible name used by older callers/tests.
select_diverse_targets = select_top_targets


def variant_seed(target: Dict[str, Any]) -> int:
    """Deterministic 0..2**32 seed from the target's date + coordinates (same input -> same GIF)."""
    key = f"{target.get('date')}|{target.get('col')}|{target.get('row')}"
    return zlib.crc32(key.encode("utf-8"))


def pretty_date(iso: str) -> str:
    try:
        d = date.fromisoformat(iso)
    except ValueError:
        return str(iso).upper()
    return f"{_MONTH_NAMES[d.month - 1]} {d.day}"


def build_timeline(
    grid_days: Dict[Tuple[int, int], Dict[str, Any]],
    active_days: List[Dict[str, Any]],
    total_commits: int,
    peak_day: Dict[str, Any] | None,
) -> List[Dict[str, Any]]:
    """
    Builds the coarse state-machine timeline for the corgi.

    Doggo visits only the top-ranked days (see ``select_top_targets``), highest first.
    Every item carries ``progress`` (stamped visits so far) and ``total`` (number of
    targets) so the footer ticker reports real progress only.
    """
    targets = select_top_targets(active_days)
    n_total = len(targets)
    timeline: List[Dict[str, Any]] = []
    visited_paws: Set[Tuple[int, int]] = set()
    done = 0

    def item(x, y, facing_left, state, frame, status, target=None, sparkle=False, **extra):
        d = {
            "x": x,
            "y": y,
            "facing_left": facing_left,
            "state": state,
            "frame": frame,
            "status": status,
            "target": target,
            "paws": set(visited_paws),
            "sparkle": sparkle,
            "progress": done,
            "total": n_total,
        }
        d.update(extra)
        return d

    # Initial start position: col 3, row 2
    start_col, start_row = 3, 2
    cur_x, cur_y = corgi_cell_pos(start_col, start_row)

    ready_status = f"READY · TOP {n_total} DAYS" if n_total else "NO ACTIVE DAYS YET"

    # 1. INITIAL IDLE (2 frames)
    for f in range(2):
        timeline.append(item(cur_x, cur_y, False, "idle", f, ready_status))

    # Empty calendar: natural idle/look-around loop without inventing any targets
    if not targets:
        for f in range(2):
            timeline.append(item(cur_x, cur_y, False, "look_around", f, "NO ACTIVE DAYS YET"))
        timeline.append(item(cur_x, cur_y, False, "idle", 0, "NO ACTIVE DAYS YET"))
        return timeline

    # 2. PATROL TO LOOKOUT, sized to the first (highest-ranked) target
    first_col = targets[0]["col"]
    lookout_col = 18 if first_col >= 16 else max(4, min(8, first_col + 2))
    lookout_row = 1
    patrol_steps = 5 if lookout_col >= 16 else 3
    for s in range(1, patrol_steps + 1):
        t = s / float(patrol_steps)
        c = start_col + (lookout_col - start_col) * t
        r = start_row + (lookout_row - start_row) * t
        px, py = corgi_cell_pos(c, r)
        timeline.append(item(px, py, lookout_col < start_col, "run", s % 4, f"EXPLORING · 0 / {n_total}"))

    # 3. LOOK AROUND at the lookout
    stop_x, stop_y = corgi_cell_pos(lookout_col, lookout_row)
    for f in range(2):
        timeline.append(item(stop_x, stop_y, False, "look_around", f, f"EXPLORING · 0 / {n_total}"))

    # 4. EXPLORE TARGETS, highest-ranked first
    prev_x, prev_y = stop_x, stop_y
    prev_col = lookout_col
    for target in targets:
        t_col, t_row = target["col"], target["row"]
        t_date = target["date"]
        t_count = target["count"]
        k = target["rank"]                      # 1-based visit number == ranking position
        seed = variant_seed(target)
        is_new = bool(target.get("is_new", False))
        pretty = pretty_date(t_date)

        facing_left = t_col < prev_col
        sniff_facing_left = facing_left
        if t_col < 2:
            sniff_facing_left = True
        elif t_col > 50:
            sniff_facing_left = False
        sniff_x, sniff_y = corgi_sniff_pos(t_col, t_row, sniff_facing_left)

        # EXPLORE: waypoints go straight to the sniff spot; renderer turns them into smooth frames
        dist = math.hypot(sniff_x - prev_x, sniff_y - prev_y) / STEP
        travel_steps = 1 if dist <= 1.5 else max(2, min(8, int(dist * 0.4) + 1))
        if is_new:
            run_status = f"NEW COMMIT DETECTED! · {k} / {n_total}"
        else:
            run_status = f"EXPLORING · {k} / {n_total}"
        for s in range(1, travel_steps + 1):
            t = s / float(travel_steps)
            timeline.append(item(
                round(prev_x + (sniff_x - prev_x) * t),
                round(prev_y + (sniff_y - prev_y) * t),
                facing_left, "run", s % 4, run_status, target=None, aim=target,
            ))

        if is_new:
            sniff_status = "NEW COMMIT DETECTED!"
            paw_status = "NEW COMMIT DETECTED!"
            stamp_status = f"PAWPRINT VERIFIED · {k} / {n_total}"
        else:
            sniff_status = f"SNIFFING · {pretty}"
            paw_status = f"VERIFYING · {pretty}"
            stamp_status = f"PAWPRINT VERIFIED · {k} / {n_total}"

        # INVESTIGATE
        for sf in range(3 if is_new else 2):
            timeline.append(item(sniff_x, sniff_y, sniff_facing_left, "sniff", sf, sniff_status,
                                 target=target, sparkle=True, seed=seed))
        # VERIFY
        for pf in range(2):
            timeline.append(item(sniff_x, sniff_y, sniff_facing_left, "paw_touch", pf, paw_status,
                                 target=target, sparkle=True, seed=seed))

        # STAMP
        visited_paws.add((t_col, t_row))
        done += 1

        # CELEBRATE
        for hf in range(4 if is_new else 2):
            timeline.append(item(sniff_x, sniff_y, sniff_facing_left, "happy", hf, stamp_status,
                                 target=target, sparkle=is_new, seed=seed))

        # Occasional playful glance around (deterministic per target, not on the last visit)
        if k < n_total and (seed >> 7) % 3 == 0:
            timeline.append(item(sniff_x, sniff_y, sniff_facing_left, "look_around", 0,
                                 f"EXPLORING · {done} / {n_total}", glance=True, seed=seed))

        prev_x, prev_y, prev_col = sniff_x, sniff_y, t_col

    # 5. RETURN TO START (col 3, row 2)
    end_x, end_y = corgi_cell_pos(start_col, start_row)
    dx, dy = end_x - prev_x, end_y - prev_y
    dist = math.hypot(dx, dy) / STEP
    ret_steps = max(5, min(10, int(dist * 0.35) + 3))
    facing_left = start_col < prev_col
    for s in range(1, ret_steps + 1):
        t = s / float(ret_steps)
        mid_arc = math.sin(t * math.pi) * 2.0 * STEP
        py = min(corgi_cell_pos(0, 6)[1], max(corgi_cell_pos(0, 0)[1], prev_y + dy * t + mid_arc))
        timeline.append(item(round(prev_x + dx * t), round(py), facing_left, "run", s % 4,
                             f"EXPLORATION COMPLETE · {done} / {n_total}"))

    # Seamless ending idle frame (matches frame 0 position)
    timeline.append(item(end_x, end_y, False, "idle", 0, f"EXPLORATION COMPLETE · {done} / {n_total}"))
    return timeline
