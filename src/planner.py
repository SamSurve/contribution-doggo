"""
Pathfinding, target selection, and state machine planner for Contribution Doggo.
Ensures newly detected commits become priority destinations visited before
ordinary historical exploration.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Set, Tuple

# Layout constants
GX, GY = 110, 122
CELL, GAP = 12, 4
STEP = CELL + GAP
WEEKS = 53


def select_diverse_targets(active_days: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Returns every active contribution square in chronological sweep order.

    Rules:
    - If active_days is empty, returns [] (never invents synthetic targets).
    - Visits every unique active (col, row) contribution cell (issues, PRs, commits, etc.).
    - No arbitrary 4-target cap and no truncation of newly detected commit dates.
    - Deduplicates repeated grid coordinates while preserving new-commit flags.
    """
    if not active_days:
        return []

    deduped: Dict[Tuple[int, int], Dict[str, Any]] = {}
    for item in active_days:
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

    return sorted(deduped.values(), key=lambda d: (d["date"], d["col"], d["row"]))


def build_timeline(
    grid_days: Dict[Tuple[int, int], Dict[str, Any]],
    active_days: List[Dict[str, Any]],
    total_commits: int,
    peak_day: Dict[str, Any] | None,
) -> List[Dict[str, Any]]:
    """
    Builds the frame-by-frame state machine timeline for the corgi.
    """
    targets = select_diverse_targets(active_days)
    timeline: List[Dict[str, Any]] = []
    visited_paws: Set[Tuple[int, int]] = set()

    # Initial start position: col 3, row 2
    start_col, start_row = 3, 2
    cur_x = int(GX + start_col * STEP + CELL // 2 - 16)
    cur_y = int(GY + start_row * STEP + CELL - 20)

    # 1. INITIAL IDLE (2 frames)
    for f in range(2):
        timeline.append({
            "x": cur_x,
            "y": cur_y,
            "facing_left": False,
            "state": "idle",
            "frame": f,
            "status": "PATROL: Starting daily inspection of @SamSurve calendar...",
            "target": None,
            "paws": set(visited_paws),
            "sparkle": False,
        })

    # Empty calendar: natural idle/rest/look-around loop without inventing any targets
    if not targets:
        for f in range(2):
            timeline.append({
                "x": cur_x,
                "y": cur_y,
                "facing_left": False,
                "state": "look_around",
                "frame": f,
                "status": "IDLE: Calendar quiet · resting on patrol.",
                "target": None,
                "paws": set(visited_paws),
                "sparkle": False,
            })
        timeline.append({
            "x": cur_x,
            "y": cur_y,
            "facing_left": False,
            "state": "idle",
            "frame": 0,
            "status": "PATROL: Starting daily inspection of @SamSurve calendar...",
            "target": None,
            "paws": set(visited_paws),
            "sparkle": False,
        })
        return timeline

    # 2. PATROL TO LOOKOUT (skip unnecessary col 18 detour if early squares exist)
    first_col = targets[0]["col"]
    lookout_col = 18 if first_col >= 16 else max(4, min(8, first_col + 2))
    lookout_row = 1
    patrol_steps = 5 if lookout_col >= 16 else 3
    for s in range(1, patrol_steps + 1):
        t = s / float(patrol_steps)
        c = start_col + (lookout_col - start_col) * t
        r = start_row + (lookout_row - start_row) * t
        timeline.append({
            "x": int(GX + c * STEP + CELL // 2 - 16),
            "y": int(GY + r * STEP + CELL - 20),
            "facing_left": lookout_col < start_col,
            "state": "run",
            "frame": s % 4,
            "status": "PATROL: Inspecting contribution calendar...",
            "target": None,
            "paws": set(visited_paws),
            "sparkle": False,
        })

    # 3. LOOK AROUND PAUSE at lookout
    stop_x = int(GX + lookout_col * STEP + CELL // 2 - 16)
    stop_y = int(GY + lookout_row * STEP + CELL - 20)
    for f in range(2):
        timeline.append({
            "x": stop_x,
            "y": stop_y,
            "facing_left": False,
            "state": "look_around",
            "frame": f,
            "status": f"SEARCH: {len(targets)} active contribution squares ahead! ✦",
            "target": None,
            "paws": set(visited_paws),
            "sparkle": False,
        })

    # 4. EXPLORATION OF EVERY TARGET
    prev_col, prev_row = lookout_col, lookout_row
    for target in targets:
        t_col, t_row = target["col"], target["row"]
        t_date = target["date"]
        t_count = target["count"]

        dx = t_col - prev_col
        dy = t_row - prev_row
        dist = math.hypot(dx, dy)
        travel_steps = 1 if dist <= 1.5 else max(2, min(8, int(dist * 0.4) + 1))
        facing_left = (t_col < prev_col)

        is_new = target.get("is_new", False)
        diff = target.get("new_commits_diff", 1)

        heading_status = (
            f"TRACKING: Approaching NEW COMMIT on {t_date} (+{diff})!"
            if is_new
            else f"TRACKING: Approaching contribution square on {t_date}..."
        )

        for s in range(1, travel_steps + 1):
            t = s / float(travel_steps)
            c = prev_col + dx * t
            r = prev_row + dy * t
            timeline.append({
                "x": int(GX + c * STEP + CELL // 2 - 16),
                "y": int(GY + r * STEP + CELL - 20),
                "facing_left": facing_left,
                "state": "run",
                "frame": s % 4,
                "status": heading_status,
                "target": None,
                "paws": set(visited_paws),
                "sparkle": False,
            })

        # Align dog to face the target cell
        t_cell_x = GX + t_col * STEP
        t_cell_y = GY + t_row * STEP

        sniff_facing_left = facing_left
        if t_col < 2:
            sniff_facing_left = True
        elif t_col > 50:
            sniff_facing_left = False

        if sniff_facing_left:
            sniff_x = t_cell_x + CELL + 2
        else:
            sniff_x = t_cell_x - 26
        sniff_y = t_cell_y + CELL - 20

        sniff_status = (
            f"NEW COMMIT: Sniffing fresh commit on {t_date} (+{diff})! ✦"
            if is_new
            else f"SNIFF: Discovered {t_date} · {t_count} contributions! ✦"
        )
        paw_status = (
            f"NEW CODE: Doggo verifying fresh commit on {t_date} 🐾"
            if is_new
            else "PAW TOUCH: Doggo verifying contribution square..."
        )
        stamp_status = (
            f"APPROVED: Fresh commit verified on {t_date}! ⭐"
            if is_new
            else f"APPROVED: Verified {t_date}! Pawprint stamped."
        )

        # Sniff
        for sf in range(3 if is_new else 2):
            timeline.append({
                "x": sniff_x,
                "y": sniff_y,
                "facing_left": sniff_facing_left,
                "state": "sniff",
                "frame": sf,
                "status": sniff_status,
                "target": target,
                "paws": set(visited_paws),
                "sparkle": True,
            })

        # Paw touch
        for pf in range(2):
            timeline.append({
                "x": sniff_x,
                "y": sniff_y,
                "facing_left": sniff_facing_left,
                "state": "paw_touch",
                "frame": pf,
                "status": paw_status,
                "target": target,
                "paws": set(visited_paws),
                "sparkle": True,
            })

        # Pawprint stamped
        visited_paws.add((t_col, t_row))

        # Happy tail wag
        for hf in range(3 if is_new else 1):
            timeline.append({
                "x": sniff_x,
                "y": sniff_y,
                "facing_left": sniff_facing_left,
                "state": "happy",
                "frame": hf,
                "status": stamp_status,
                "target": target,
                "paws": set(visited_paws),
                "sparkle": bool(is_new),
            })

        prev_col, prev_row = t_col, t_row

    # 5. RETURN TO START LOOP (col 3, row 2)
    dx = start_col - prev_col
    dy = start_row - prev_row
    dist = math.hypot(dx, dy)
    ret_steps = max(5, min(10, int(dist * 0.35) + 3))
    facing_left = (start_col < prev_col)

    for s in range(1, ret_steps + 1):
        t = s / float(ret_steps)
        mid_arc = math.sin(t * math.pi) * 2.0
        c = prev_col + dx * t
        r = min(6.0, max(0.0, prev_row + dy * t + mid_arc))
        timeline.append({
            "x": int(GX + c * STEP + CELL // 2 - 16),
            "y": int(GY + r * STEP + CELL - 20),
            "facing_left": facing_left,
            "state": "run",
            "frame": s % 4,
            "status": "PATROL: Patrol loop complete · Guarding contributions...",
            "target": None,
            "paws": set(visited_paws),
            "sparkle": False,
        })

    # Seamless ending idle frame (matches frame 0)
    timeline.append({
        "x": int(GX + start_col * STEP + CELL // 2 - 16),
        "y": int(GY + start_row * STEP + CELL - 20),
        "facing_left": False,
        "state": "idle",
        "frame": 0,
        "status": "PATROL: Starting daily inspection of @SamSurve calendar...",
        "target": None,
        "paws": set(visited_paws),
        "sparkle": False,
    })

    return timeline
