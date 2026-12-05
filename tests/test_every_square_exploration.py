"""
Comprehensive tests for M6: Every-square exploration, dynamic animation budget,
new-commit celebration, empty/single/dense calendars, and spatial invariants.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from typing import Any, Dict, List, Tuple

from PIL import Image, ImageChops, ImageDraw

from src import renderer as R
from src.planner import build_timeline, select_diverse_targets


def _make_grid_with_active(
    active_coords: List[Tuple[int, int, int, bool]],
    start: date = date(2025, 11, 30),
) -> Tuple[Dict[Tuple[int, int], Dict[str, Any]], List[Dict[str, Any]]]:
    """Build a 53x7 calendar where specified (col, row, count, is_new) tuples are active."""
    by_coord = {(c, r): (cnt, is_new) for c, r, cnt, is_new in active_coords}
    grid: Dict[Tuple[int, int], Dict[str, Any]] = {}
    active: List[Dict[str, Any]] = []
    for c in range(53):
        for r in range(7):
            d_str = (start + timedelta(days=c * 7 + r)).isoformat()
            cnt, is_new = by_coord.get((c, r), (0, False))
            lvl = 0 if cnt == 0 else min(4, 1 + cnt // 3)
            item: Dict[str, Any] = {
                "date": d_str,
                "col": c,
                "row": r,
                "count": cnt,
                "commit_count": cnt if is_new else 0,  # supports non-commit contributions too
                "commit_tracking_available": True,
                "level": lvl,
            }
            if is_new:
                item["is_new"] = True
                item["new_commits_diff"] = cnt
            grid[(c, r)] = item
            if cnt > 0:
                active.append(item)
    return grid, active


def _stamped_dates_from_beats(beats: List[Dict[str, Any]]) -> List[str]:
    return [b["target"]["date"] for b in beats if b["stamp"] is not None and b["target"] is not None]


def test_all_active_squares_including_issues_prs_visited():
    # Mix of commit-free contributions (issues/PRs: commit_count=0, count>0) and commits across cols 0..52
    coords = [
        (0, 0, 2, False),
        (5, 3, 4, False),
        (12, 6, 1, False),
        (25, 2, 7, False),
        (38, 1, 3, False),
        (44, 4, 5, False),
        (52, 6, 9, False),
    ]
    grid, active = _make_grid_with_active(coords)
    targets = select_diverse_targets(active)
    assert [t["date"] for t in targets] == sorted(d["date"] for d in active)

    tl = build_timeline(grid, active, sum(d["count"] for d in active), active[-1])
    beats = R.expand_timeline(tl)
    stamped = _stamped_dates_from_beats(beats)
    assert stamped == sorted(d["date"] for d in active)


def test_every_active_date_visited_exactly_once_and_deduplicated():
    coords = [(10, i, i + 1, False) for i in range(6)] + [(20, 2, 3, False), (50, 5, 4, False)]
    grid, active = _make_grid_with_active(coords)
    # Inject a duplicate active entry to confirm deduplication prevents duplicate visits
    active_with_dup = active + [dict(active[0])]

    targets = select_diverse_targets(active_with_dup)
    assert len(targets) == len(coords)

    tl = build_timeline(grid, active_with_dup, 30, active[-1])
    beats = R.expand_timeline(tl)
    stamped = _stamped_dates_from_beats(beats)
    counts = Counter(stamped)
    assert set(counts.keys()) == {d["date"] for d in active}
    assert all(v == 1 for v in counts.values())


def test_five_or_more_new_commit_dates_all_visited():
    # 7 newly committed dates + 5 ordinary dates: zero truncation allowed
    coords = [
        (35, 1, 2, True),
        (36, 3, 4, True),
        (38, 0, 3, True),
        (40, 5, 6, True),
        (42, 2, 5, True),
        (45, 4, 8, True),
        (48, 6, 10, True),
        (37, 2, 1, False),
        (39, 4, 2, False),
        (41, 1, 1, False),
        (44, 0, 3, False),
        (50, 3, 2, False),
    ]
    grid, active = _make_grid_with_active(coords)
    targets = select_diverse_targets(active)
    new_dates = {d["date"] for d in active if d.get("is_new")}
    assert len(new_dates) == 7
    assert new_dates.issubset({t["date"] for t in targets})

    tl = build_timeline(grid, active, sum(d["count"] for d in active), active[6])
    beats = R.expand_timeline(tl)
    stamped = _stamped_dates_from_beats(beats)
    assert len(stamped) == len(coords)
    assert new_dates.issubset(set(stamped))


def test_new_commit_dates_receive_enhanced_animation():
    coords = [
        (25, 2, 3, False),  # ordinary active day
        (30, 2, 3, True),   # newly committed day
    ]
    grid, active = _make_grid_with_active(coords)
    tl = build_timeline(grid, active, 6, active[1])
    beats = R.expand_timeline(tl)

    ord_beats = [b for b in beats if (b.get("target") or {}).get("col") == 25]
    new_beats = [b for b in beats if (b.get("target") or {}).get("col") == 30]

    assert len(new_beats) > len(ord_beats)
    assert sum(1 for b in new_beats if b["state"] == "sniff") > sum(1 for b in ord_beats if b["state"] == "sniff")
    assert sum(1 for b in new_beats if b["state"] == "happy") > sum(1 for b in ord_beats if b["state"] == "happy")
    assert any(b["state"] == "happy" and b["sparkle"] for b in new_beats)


def test_empty_calendar_creates_no_invented_targets(tmp_path):
    grid, active = _make_grid_with_active([])
    assert select_diverse_targets(active) == []

    tl = build_timeline(grid, active, 0, None)
    assert all(it.get("target") is None for it in tl)
    assert all(len(it["paws"]) == 0 for it in tl)

    beats = R.expand_timeline(tl)
    assert all(b.get("target") is None for b in beats)
    assert all(b["stamp"] is None for b in beats)
    assert beats[0]["state"] == "rest" and beats[-1]["state"] == "rest"

    out = tmp_path / "empty.gif"
    R.render_gif(grid, tl, 0, None, "SamSurve", str(out))
    with Image.open(out) as im:
        assert im.n_frames >= 10
        first = im.convert("RGB").copy()
        im.seek(im.n_frames - 1)
        last = im.convert("RGB")
        assert ImageChops.difference(first, last).getbbox() is None


def test_single_square_calendar_and_edge_columns(tmp_path):
    for col, row in ((0, 0), (26, 3), (52, 6)):
        grid, active = _make_grid_with_active([(col, row, 4, False)])
        targets = select_diverse_targets(active)
        assert len(targets) == 1
        assert (targets[0]["col"], targets[0]["row"]) == (col, row)

        tl = build_timeline(grid, active, 4, active[0])
        beats = R.expand_timeline(tl)
        stamped = [b["stamp"] for b in beats if b["stamp"] is not None]
        assert stamped == [(col, row)]

        out = tmp_path / f"single_{col}_{row}.gif"
        R.render_gif(grid, tl, 4, active[0], "SamSurve", str(out))
        with Image.open(out) as im:
            assert im.size == (R.W, R.H) and im.info.get("loop") == 0


def test_over_90_active_days_reduces_dwell_without_skipping_visits():
    # 120 active days spread across the entire calendar
    coords = []
    for i in range(120):
        c = (i * 3) % 53
        r = i % 7
        if (c, r) in {(x, y) for x, y, _, _ in coords}:
            # pick next open slot deterministically
            while (c, r) in {(x, y) for x, y, _, _ in coords}:
                r = (r + 1) % 7
                if r == 0:
                    c = (c + 1) % 53
        coords.append((c, r, 2 + (i % 5), i in (10, 55, 110)))

    grid, active = _make_grid_with_active(coords)
    assert len(active) == 120

    tl = build_timeline(grid, active, sum(d["count"] for d in active), active[0])
    beats = R.expand_timeline(tl)
    stamped = _stamped_dates_from_beats(beats)
    assert len(stamped) == 120
    assert set(stamped) == {d["date"] for d in active}

    # Duration stays within ~60s budget even for >90 active days
    total_s = sum(b["dur"] for b in beats) / 1000.0
    assert total_s <= 60.0

    # Dwell per ordinary visit is compressed compared to typical calendar
    ord_dwell = [b for b in beats if b.get("target") and not b["target"].get("is_new") and b["state"] in ("sniff", "paw_touch", "happy")]
    assert len(ord_dwell) / (120 - 3) <= 4.0


def test_target_coordinates_and_pawprints_inside_53x7_grid():
    coords = [(0, 0, 2, False), (0, 6, 3, True), (1, 3, 2, False), (26, 3, 5, False), (52, 0, 4, False), (52, 6, 7, True)]
    grid, active = _make_grid_with_active(coords)
    tl = build_timeline(grid, active, 23, active[-1])
    beats = R.expand_timeline(tl)

    stamped_cells = set()
    for b in beats:
        tgt = b.get("target")
        if tgt:
            assert 0 <= tgt["col"] < R.WEEKS
            assert 0 <= tgt["row"] < 7
        if b["state"] == "paw_touch" and b["frame"] == 3 and tgt:
            px, py = R.anchor_screen(b, "paw")
            x0, y0 = R.cell_origin(tgt["col"], tgt["row"])
            assert x0 <= px <= x0 + R.CELL
            assert y0 <= py <= y0 + R.CELL
            stamped_cells.add(b["stamp"])
    assert stamped_cells == {(c, r) for c, r, _, _ in coords}


def test_typical_38_square_animation_duration_and_frame_budget():
    # Simulate 38 active squares clustered in recent columns (similar to SamSurve's calendar)
    coords = []
    for c in range(38, 53):
        for r in range(7):
            if len(coords) < 38 and (c + r) % 2 == 0:
                coords.append((c, r, 1 + (c + r) % 6, False))
    while len(coords) < 38:
        c = 38 + (len(coords) % 15)
        r = len(coords) % 7
        if (c, r) not in {(x, y) for x, y, _, _ in coords}:
            coords.append((c, r, 2, False))

    grid, active = _make_grid_with_active(coords)
    tl = build_timeline(grid, active, sum(d["count"] for d in active), active[0])
    beats = R.expand_timeline(tl)

    stamped = _stamped_dates_from_beats(beats)
    assert len(stamped) == 38

    total_frames = len(beats)
    total_sec = sum(b["dur"] for b in beats) / 1000.0
    assert 400 <= total_frames <= 600
    assert 50.0 <= total_sec <= 59.5


def test_refined_geometry_and_github_level_colors_preserved():
    assert (R.CELL, R.GAP, R.STEP, R.WEEKS) == (18, 4, 22, 53)
    assert (R.W, R.H, R.SCALE) == (1280, 340, 2.0)
    assert R.LEVELS == [(22, 27, 34), (14, 68, 41), (0, 109, 50), (38, 166, 65), (57, 211, 83)]


def test_saved_gif_preserves_exact_level_0_to_4_rgb_colors(tmp_path):
    # Level-1..4 active squares placed away from initial rest sprite (3, 2); (0, 0) stays level 0
    coords = [(10, 0, 1, False), (12, 0, 3, False), (14, 0, 6, False), (16, 0, 12, False)]
    grid, active = _make_grid_with_active(coords)
    for lvl, coord in enumerate(((0, 0), (10, 0), (12, 0), (14, 0), (16, 0))):
        grid[coord]["level"] = lvl

    tl = build_timeline(grid, active, sum(d["count"] for d in active), active[-1])
    out = tmp_path / "levels_fidelity.gif"
    R.render_gif(grid, tl, sum(d["count"] for d in active), active[-1], "SamSurve", str(out))

    with Image.open(out) as im:
        im.seek(0)
        decoded = im.convert("RGB")
        for lvl, coord in enumerate(((0, 0), (10, 0), (12, 0), (14, 0), (16, 0))):
            x0, y0 = R.cell_origin(*coord)
            assert decoded.getpixel((x0 + R.CELL // 2, y0 + R.CELL // 2)) == R.LEVELS[lvl]


def test_month_labels_never_overlap_header_or_row0_doggo_across_all_frames():
    coords = [(c, 0, 2 + (c % 5), c in (4, 43)) for c in (0, 4, 8, 17, 26, 39, 43, 47, 52)]
    grid, active = _make_grid_with_active(coords)
    tl = build_timeline(grid, active, sum(d["count"] for d in active), active[-1])
    beats = R.expand_timeline(tl)

    probe_draw = ImageDraw.Draw(Image.new("RGB", (R.W, R.H)))
    sub_bbox = probe_draw.textbbox((94, 48), "@SamSurve · 265 contributions in the last year", font=R.get_font(13))
    month_font = R.get_font(11)
    labels = R.compute_month_labels(grid, font=month_font)
    assert labels

    label_boxes = [
        probe_draw.textbbox((R.GX + col * R.STEP, R.MONTH_LABEL_Y), lbl, font=month_font)
        for col, lbl in labels
    ]
    for box in label_boxes:
        assert box[1] > sub_bbox[3], f"Month label {box} overlaps header subtitle {sub_bbox}"

    max_label_bottom = max(box[3] for box in label_boxes)
    for idx, b in enumerate(beats):
        _sx, sy = R.sprite_origin(b)
        alpha_box = R.render_corgi_frame(b["state"], b["frame"], b["facing_left"]).getchannel("A").getbbox()
        top_screen_y = sy + alpha_box[1] * R.SCALE
        assert top_screen_y > max_label_bottom, (
            f"Frame {idx} ({b['state']}) sprite top {top_screen_y} overlaps month label bottom {max_label_bottom}"
        )
