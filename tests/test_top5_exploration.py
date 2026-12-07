"""
Contribution Doggo 3.0 (Expressive Explorer): TOP-5 exploration, pacing, Purple Galaxy palette,
loop quality and footer layout.

Doggo visits ONLY the five highest-contribution days (total daily `count`, ties -> more recent),
highest first. The whole 53x7 grid stays visible and accurate.
"""
from __future__ import annotations

import hashlib
import random
from collections import Counter
from datetime import date, timedelta
from typing import Any, Dict, List, Tuple

import pytest
from PIL import Image, ImageChops, ImageDraw

from src import qa
from src import renderer as R
from src.planner import (
    MAX_TARGETS,
    build_timeline,
    pretty_date,
    select_diverse_targets,
    select_top_targets,
    variant_seed,
)

START = date(2025, 11, 30)


def _make_grid_with_active(
    active_coords: List[Tuple[int, int, int, bool]],
    start: date = START,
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
                "date": d_str, "col": c, "row": r, "count": cnt,
                "commit_count": cnt if is_new else 0,   # issues/PRs: count>0 but commit_count==0
                "commit_tracking_available": True, "level": lvl,
            }
            if is_new:
                item["is_new"] = True
                item["new_commits_diff"] = cnt
            grid[(c, r)] = item
            if cnt > 0:
                active.append(item)
    return grid, active


def _spread_coords(n: int, seed: int = 7, new: Tuple[int, ...] = ()) -> List[Tuple[int, int, int, bool]]:
    """n distinct active cells spread over the whole calendar with partly tied counts."""
    rng = random.Random(seed)
    cells = [(c, r) for c in range(53) for r in range(7)]
    rng.shuffle(cells)
    out = []
    for i, (c, r) in enumerate(cells[:n]):
        out.append((c, r, 1 + (i * 7) % 29, i in new))
    return out


def _pipeline(coords):
    grid, active = _make_grid_with_active(coords)
    total = sum(d["count"] for d in active) or 0
    peak = max(active, key=lambda d: d["count"]) if active else None
    tl = build_timeline(grid, active, total, peak)
    return grid, active, total, peak, tl, R.expand_timeline(tl)


def _stamped_dates(beats) -> List[str]:
    return [b["target"]["date"] for b in beats if b["stamp"] is not None and b["target"] is not None]


def _stamped_cells(beats) -> List[Tuple[int, int]]:
    return [b["stamp"] for b in beats if b["stamp"] is not None]


# ---------------------------------------------------------------------------
# Selection: exactly the five highest `count` days, descending, ties -> recent
# ---------------------------------------------------------------------------
def test_exactly_five_highest_counts_in_descending_order():
    counts = [3, 19, 7, 26, 11, 2, 24, 9, 17, 5, 13, 22]
    coords = [(4 * i, i % 7, c, False) for i, c in enumerate(counts)]
    _, active = _make_grid_with_active(coords)
    targets = select_top_targets(active)
    assert len(targets) == MAX_TARGETS == 5
    assert [t["count"] for t in targets] == [26, 24, 22, 19, 17]
    assert [t["rank"] for t in targets] == [1, 2, 3, 4, 5]
    assert {t["count"] for t in targets}.isdisjoint({13, 11, 9, 7, 5, 3, 2})


def test_ties_prioritise_more_recent_date():
    # six days tie at 10: the OLDEST must be dropped, and the order is newest first
    coords = [(c, 2, 10, False) for c in (3, 9, 15, 21, 27, 33)] + [(40, 1, 4, False)]
    _, active = _make_grid_with_active(coords)
    targets = select_top_targets(active)
    tied = sorted((d for d in active if d["count"] == 10), key=lambda d: d["date"], reverse=True)
    assert [t["date"] for t in targets] == [d["date"] for d in tied[:5]]
    assert tied[-1]["date"] not in {t["date"] for t in targets}
    assert all(t["count"] == 10 for t in targets)


def test_tie_break_applies_at_the_cutoff_between_mixed_counts():
    coords = [(2, 0, 30, False), (8, 3, 12, False), (14, 5, 12, False), (20, 1, 12, False),
              (26, 6, 12, False), (32, 2, 12, False), (38, 4, 12, False)]
    _, active = _make_grid_with_active(coords)
    targets = select_top_targets(active)
    assert targets[0]["count"] == 30
    twelves = sorted((d for d in active if d["count"] == 12), key=lambda d: d["date"], reverse=True)
    assert [t["date"] for t in targets[1:]] == [d["date"] for d in twelves[:4]]


def test_ranking_uses_total_count_not_graphql_commit_count():
    # Highest-count days are issues/PRs (commit_count == 0). A tiny new-commit day must not outrank them.
    grid, active = _make_grid_with_active([
        (5, 1, 20, False), (10, 2, 18, False), (15, 3, 16, False), (20, 4, 14, False), (25, 5, 12, False),
        (30, 6, 2, True),
    ])
    for d in active:
        if d["col"] == 30:
            d["commit_count"] = 999                     # huge GraphQL commit count, tiny total count
    targets = select_top_targets(active)
    assert [t["count"] for t in targets] == [20, 18, 16, 14, 12]
    assert all(t["commit_count"] == 0 for t in targets)


def test_fewer_than_five_active_days_are_all_visited():
    for n in (1, 2, 3, 4):
        grid, active, _, _, tl, beats = _pipeline(_spread_coords(n, seed=n))
        targets = select_top_targets(active)
        assert len(targets) == n
        assert _stamped_cells(beats) == [(t["col"], t["row"]) for t in targets]


def test_exactly_five_active_days():
    _, active, _, _, _, beats = _pipeline(_spread_coords(5))
    assert len(_stamped_cells(beats)) == 5
    assert set(_stamped_dates(beats)) == {d["date"] for d in active}


def test_empty_calendar_creates_no_invented_targets(tmp_path):
    grid, active = _make_grid_with_active([])
    assert select_top_targets(active) == [] == select_diverse_targets(active)
    tl = build_timeline(grid, active, 0, None)
    assert all(it.get("target") is None for it in tl)
    assert all(len(it["paws"]) == 0 for it in tl)
    beats = R.expand_timeline(tl)
    assert all(b.get("target") is None and b["stamp"] is None and b["aim"] is None for b in beats)
    assert beats[0]["state"] == "rest" and beats[-1]["state"] == "rest"
    out = tmp_path / "empty.gif"
    R.render_gif(grid, tl, 0, None, "SamSurve", str(out))
    frames, durs, loop = qa.decode_gif(str(out))
    assert loop == 0 and len(frames) >= 10
    assert qa.loop_seam(frames)["first_equals_last"]
    lo, hi = R.duration_band(0)
    assert lo <= sum(durs) / 1000 <= hi


def test_zero_count_days_are_never_targets():
    items = [{"date": "2026-01-01", "col": 1, "row": 1, "count": 0, "level": 0},
             {"date": "2026-01-02", "col": 1, "row": 2, "count": 3, "level": 1}]
    assert [t["date"] for t in select_top_targets(items)] == ["2026-01-02"]


def test_duplicate_active_entries_are_deduplicated():
    _, active = _make_grid_with_active(_spread_coords(8))
    targets = select_top_targets(active + [dict(active[0]), dict(active[3])])
    cells = [(t["col"], t["row"]) for t in targets]
    assert len(cells) == len(set(cells)) == 5


# ---------------------------------------------------------------------------
# Visits: each selected target exactly once, in rank order; nothing else visited
# ---------------------------------------------------------------------------
def test_each_target_visited_exactly_once_in_rank_order_and_nothing_else():
    coords = _spread_coords(38)
    grid, active, total, peak, tl, beats = _pipeline(coords)
    targets = select_top_targets(active)
    stamped = _stamped_cells(beats)
    assert stamped == [(t["col"], t["row"]) for t in targets]            # order == ranking, no repeats
    lower = {(d["col"], d["row"]) for d in active} - set(stamped)
    visited_cells = {(b["target"]["col"], b["target"]["row"]) for b in beats if b["target"]}
    assert visited_cells == set(stamped)
    assert visited_cells.isdisjoint(lower)
    peak_paws = max(len(b["paws"]) for b in beats)
    assert peak_paws == 5
    assert max(beats, key=lambda b: len(b["paws"]))["paws"] == set(stamped)


def test_planner_timeline_progress_never_counts_unvisited_targets():
    _, _, _, _, tl, _ = _pipeline(_spread_coords(12))
    assert all(it["total"] == 5 for it in tl)
    assert [it["progress"] for it in tl] == sorted(it["progress"] for it in tl)
    assert tl[0]["progress"] == 0 and tl[-1]["progress"] == 5
    assert max(len(it["paws"]) for it in tl) == 5


def test_progress_counter_matches_actual_stamps_every_beat():
    _, _, _, _, _, beats = _pipeline(_spread_coords(38))
    stamps = 0
    for i, b in enumerate(beats):
        if b["stamp"] is not None:
            stamps += 1
        if b["state"] == "rest" and i > 0:            # outro: counter resets to READY as paws fade
            assert b["progress"] == 0
            continue
        assert b["progress"] == stamps, (i, b["state"], b["progress"], stamps)
    assert stamps == 5


def test_status_text_is_short_and_reports_real_progress():
    _, _, _, _, _, beats = _pipeline(_spread_coords(38))
    statuses = [b["status"] for b in beats]
    assert any(s == "READY · TOP 5 DAYS" for s in statuses)
    assert any(s.startswith("EXPLORING · 1 / 5") for s in statuses)
    assert any(s.startswith("SNIFFING · ") and s.count("·") == 1 for s in statuses)
    assert any(s.startswith("VERIFYING · ") for s in statuses)
    assert any(s.startswith("PAWPRINT VERIFIED · 5 / 5") for s in statuses)
    assert any(s.startswith("EXPLORATION COMPLETE · 5 / 5") for s in statuses)
    assert not any("6 / 5" in s or "/ 38" in s for s in statuses)
    assert all(len(s) <= 40 for s in statuses)


def test_target_coordinates_and_paws_inside_grid_and_paw_touches_target_cell():
    coords = [(0, 0, 9, False), (0, 6, 8, True), (26, 3, 7, False), (52, 0, 6, False), (52, 6, 5, True), (30, 2, 1, False)]
    _, active, _, _, _, beats = _pipeline(coords)
    seen_dirs = set()
    for b in beats:
        tgt = b.get("target")
        if tgt:
            assert 0 <= tgt["col"] < R.WEEKS and 0 <= tgt["row"] < 7
        if b["state"] == "paw_touch" and b["frame"] == 3 and tgt:
            px, py = R.anchor_screen(b, "paw")
            x0, y0 = R.cell_origin(tgt["col"], tgt["row"])
            assert x0 <= px <= x0 + R.CELL and y0 <= py <= y0 + R.CELL
            assert b["stamp"] == (tgt["col"], tgt["row"])
            seen_dirs.add(b["facing_left"])
    assert {c for c in _stamped_cells(beats)} == {(c, r) for c, r, cnt, _ in coords if cnt >= 5}


def test_pawprint_appears_exactly_at_stamp_and_persists_until_final_fade():
    _, _, _, _, _, beats = _pipeline(_spread_coords(38))
    first_fade = next(i for i, b in enumerate(beats) if b["paw_alpha"] < 1.0)
    stamps = [(i, b["stamp"]) for i, b in enumerate(beats) if b["stamp"] is not None]
    assert len(stamps) == 5
    for i, cell in stamps:
        assert cell in beats[i]["paws"], "pawprint must be visible on the very beat of the stamp"
        assert cell not in beats[i - 1]["paws"], "pawprint must not exist before the stamp"
        assert all(cell in b["paws"] for b in beats[i:first_fade]), "pawprint vanished before the final fade"


def test_pawprints_persist_visibly_in_decoded_gif(tmp_path):
    grid, active, total, peak, tl, beats = _pipeline(_spread_coords(38))
    out = tmp_path / "paws.gif"
    R.render_gif(grid, tl, total, peak, "SamSurve", str(out))
    frames, durs, _ = qa.decode_gif(str(out))
    # the frame with all five paws held (end of exploration, before the fade)
    idx = max(i for i, b in enumerate(beats) if len(b["paws"]) == 5 and b["paw_alpha"] == 1.0)
    fr = frames[qa.frame_for_beat(beats, durs, idx)]
    cream = R.PAW_COLOR[:3]
    for (c, r) in _stamped_cells(beats):
        x0, y0 = R.cell_origin(c, r)
        px = {col: n for n, col in fr.crop((x0, y0, x0 + R.CELL, y0 + R.CELL)).getcolors(1000)}
        assert px.get(cream, 0) >= 20, f"pawprint missing at {(c, r)}"
    # a non-target active cell has no paw
    others = [(d["col"], d["row"]) for d in active if (d["col"], d["row"]) not in set(_stamped_cells(beats))]
    c, r = others[0]
    x0, y0 = R.cell_origin(c, r)
    assert cream not in {col for _, col in fr.crop((x0, y0, x0 + R.CELL, y0 + R.CELL)).getcolors(1000)}


# ---------------------------------------------------------------------------
# New-commit celebration: distinct, but never changes the ranking
# ---------------------------------------------------------------------------
def test_new_commit_celebration_is_distinct_and_does_not_change_ranking():
    base = [(5, 2, 20, False), (12, 3, 18, False), (19, 1, 16, False), (26, 4, 14, False), (33, 5, 12, False), (40, 6, 1, False)]
    flagged = [(c, r, n, (n == 14)) for c, r, n, _ in base]
    _, a0, _, _, _, b0 = _pipeline(base)
    _, a1, _, _, _, b1 = _pipeline(flagged)
    assert _stamped_cells(b0) == _stamped_cells(b1)                      # same targets, same order
    ord_beats = [b for b in b1 if (b.get("target") or {}).get("col") == 19]
    new_beats = [b for b in b1 if (b.get("target") or {}).get("col") == 26]
    assert len(new_beats) > len(ord_beats)
    for st in ("sniff", "happy"):
        assert sum(1 for b in new_beats if b["state"] == st) > sum(1 for b in ord_beats if b["state"] == st)
    assert any(b["state"] == "happy" and b["sparkle"] for b in new_beats)
    assert any(b["state"] == "happy" and b["dy"] < 0 for b in new_beats)      # celebratory hop
    assert not any(b["dy"] for b in ord_beats)
    assert any("NEW COMMIT DETECTED!" in b["status"] for b in new_beats)
    assert not any("NEW COMMIT" in b["status"] for b in b0)


def test_new_commit_outside_top_five_is_not_visited():
    coords = [(5, 2, 20, False), (12, 3, 18, False), (19, 1, 16, False), (26, 4, 14, False), (33, 5, 12, False), (40, 6, 3, True)]
    _, _, _, _, _, beats = _pipeline(coords)
    assert (40, 6) not in _stamped_cells(beats)
    assert all((b.get("target") or {}).get("col") != 40 for b in beats)


# ---------------------------------------------------------------------------
# Pacing: five visits ~30-35 s, every density
# ---------------------------------------------------------------------------
DENSITIES = (1, 20, 38, 65, 90, 120)


@pytest.mark.parametrize("n", DENSITIES)
def test_density_scenarios_end_to_end_on_decoded_gif(tmp_path, n):
    coords = _spread_coords(n, seed=100 + n, new=(0,) if n > 1 else ())
    grid, active, total, peak, tl, beats = _pipeline(coords)
    assert len(active) == n
    targets = select_top_targets(active)
    expected = min(n, 5)
    assert len(targets) == expected

    visits = qa.verify_visits(beats, targets)
    assert visits["confirmed"] == expected and visits["duplicates"] == 0
    assert visits["missed"] == [] and visits["unexpected"] == [] and visits["order_ok"]

    out = tmp_path / f"d{n}.gif"
    R.render_gif(grid, tl, total, peak, "SamSurve", str(out))
    frames, durs, loop = qa.decode_gif(str(out))
    assert loop == 0 and frames[0].size == (R.W, R.H)
    seconds = sum(durs) / 1000.0
    lo, hi = R.duration_band(expected)
    assert lo <= seconds <= hi, f"{n} active -> {seconds:.1f}s not in [{lo}, {hi}]"
    if expected == 5:
        assert 30.0 <= seconds <= 35.0
    assert all(qa.verify_levels_in_palette(str(out)).values())
    lv = qa.verify_level_colors(frames, beats, durs, grid)
    assert lv["checked"] > 10000 and lv["mismatches"] == 0, lv["examples"]
    assert qa.loop_seam(frames)["first_equals_last"]
    assert qa.clipping_report(beats)["count"] == 0
    assert out.stat().st_size < 2.2 * 1024 * 1024


def test_five_visit_calendars_hit_duration_band_regardless_of_distance():
    near = [(10 + i, i % 7, 20 - i, False) for i in range(5)]                      # tight cluster
    far = [(0, 0, 20, False), (52, 6, 19, False), (1, 5, 18, False), (51, 1, 17, False), (26, 3, 16, False)]
    for coords in (near, far):
        _, _, _, _, _, beats = _pipeline(coords)
        assert 30.0 <= sum(b["dur"] for b in beats) / 1000.0 <= 35.0


def test_pacing_has_no_long_idle_holds_and_smooth_run_frames():
    _, _, _, _, _, beats = _pipeline(_spread_coords(38))
    assert max(b["dur"] for b in beats) <= 600
    runs = [b for b in beats if b["state"] in ("run", "walk")]
    assert len(runs) >= 40                                   # many small steps, not a slideshow
    assert max(b["dur"] for b in runs) <= 130
    assert qa.max_position_step(beats) <= 70                  # no sudden jumps (incl. loop wrap)


def test_typical_38_square_calendar_budget():
    _, active, _, _, _, beats = _pipeline(_spread_coords(38))
    assert len(active) == 38
    assert 150 <= len(beats) <= 320
    assert 30.0 <= sum(b["dur"] for b in beats) / 1000.0 <= 35.0


# ---------------------------------------------------------------------------
# Single square / edge columns
# ---------------------------------------------------------------------------
def test_single_square_calendar_and_edge_columns(tmp_path):
    for col, row in ((0, 0), (26, 3), (52, 6)):
        grid, active = _make_grid_with_active([(col, row, 4, False)])
        targets = select_top_targets(active)
        assert [(t["col"], t["row"]) for t in targets] == [(col, row)]
        tl = build_timeline(grid, active, 4, active[0])
        beats = R.expand_timeline(tl)
        assert _stamped_cells(beats) == [(col, row)]
        assert qa.clipping_report(beats)["count"] == 0
        out = tmp_path / f"single_{col}_{row}.gif"
        R.render_gif(grid, tl, 4, active[0], "SamSurve", str(out))
        frames, durs, loop = qa.decode_gif(str(out))
        assert frames[0].size == (R.W, R.H) and loop == 0
        lo, hi = R.duration_band(1)
        assert lo <= sum(durs) / 1000 <= hi


# ---------------------------------------------------------------------------
# Palette: exact Purple Galaxy colours, size requirements, geometry
# ---------------------------------------------------------------------------
def test_purple_galaxy_palette_and_geometry_constants():
    assert R.LEVELS == [(36, 32, 51), (69, 51, 107), (104, 72, 166), (150, 113, 217), (201, 167, 255)]
    assert [f"#{r:02X}{g:02X}{b:02X}" for r, g, b in R.LEVELS] == ["#242033", "#45336B", "#6848A6", "#9671D9", "#C9A7FF"]
    assert R.GREEN_LEVELS == R.LEVELS
    assert R.GOLD == (248, 200, 96) and R.PAW_COLOR[:3] == (255, 238, 196)
    # level hierarchy: strictly increasing luminance
    lum = [0.299 * r + 0.587 * g + 0.114 * b for r, g, b in R.LEVELS]
    assert lum == sorted(lum) and all(b - a > 15 for a, b in zip(lum, lum[1:]))
    # big grid + big corgi are non-negotiable
    assert (R.CELL, R.GAP, R.STEP, R.WEEKS) == (18, 4, 22, 53)
    assert (R.W, R.H, R.SCALE) == (1280, 340, 2.0)
    assert (R.SPR_W, R.SPR_H) == (64, 44)


def test_saved_gif_preserves_exact_level_0_to_4_rgb_colors(tmp_path):
    coords = [(10, 0, 1, False), (12, 0, 3, False), (14, 0, 6, False), (16, 0, 12, False)]
    grid, active = _make_grid_with_active(coords)
    for lvl, coord in enumerate(((0, 0), (10, 0), (12, 0), (14, 0), (16, 0))):
        grid[coord]["level"] = lvl
    tl = build_timeline(grid, active, sum(d["count"] for d in active), active[-1])
    out = tmp_path / "levels_fidelity.gif"
    R.render_gif(grid, tl, sum(d["count"] for d in active), active[-1], "SamSurve", str(out))
    frames, _, _ = qa.decode_gif(str(out))
    for lvl, coord in enumerate(((0, 0), (10, 0), (12, 0), (14, 0), (16, 0))):
        x0, y0 = R.cell_origin(*coord)
        assert frames[0].getpixel((x0 + R.CELL // 2, y0 + R.CELL // 2)) == R.LEVELS[lvl]
    assert all(qa.verify_levels_in_palette(str(out)).values())


def test_legend_swatches_show_exact_five_levels_in_decoded_gif(tmp_path):
    grid, active, total, peak, tl, beats = _pipeline(_spread_coords(38))
    out = tmp_path / "legend.gif"
    R.render_gif(grid, tl, total, peak, "SamSurve", str(out))
    frames, durs, _ = qa.decode_gif(str(out))
    lx, ly = R.W - R.GUTTER_LEFT - 144, R.H - 41
    for f in (frames[0], frames[len(frames) // 2], frames[-1]):
        for i, rgb in enumerate(R.LEVELS):
            assert f.getpixel((lx + i * 17 + 6, ly + 6)) == rgb


def test_colours_never_flicker_across_frames(tmp_path):
    """Every overlay-free grid cell keeps its exact level colour in EVERY decoded frame."""
    grid, active, total, peak, tl, beats = _pipeline(_spread_coords(38, new=(0,)))
    out = tmp_path / "flicker.gif"
    R.render_gif(grid, tl, total, peak, "SamSurve", str(out))
    frames, durs, _ = qa.decode_gif(str(out))
    lv = qa.verify_level_colors(frames, beats, durs, grid)
    assert lv["checked"] > 50 * len(frames) and lv["mismatches"] == 0, lv["examples"]
    assert set(R.LEVELS) <= qa.gif_palette_rgbs(str(out))


# ---------------------------------------------------------------------------
# Loop quality
# ---------------------------------------------------------------------------
def test_loop_seam_pixel_identical_and_paws_fade_not_vanish(tmp_path):
    grid, active, total, peak, tl, beats = _pipeline(_spread_coords(38))
    out = tmp_path / "seam.gif"
    R.render_gif(grid, tl, total, peak, "SamSurve", str(out))
    frames, durs, loop = qa.decode_gif(str(out))
    assert loop == 0
    assert qa.loop_seam(frames)["first_equals_last"]
    assert (beats[0]["x"], beats[0]["y"]) == (beats[-1]["x"], beats[-1]["y"])
    assert beats[0]["state"] == "rest" and beats[-1]["state"] == "rest"
    assert beats[0]["progress"] == beats[-1]["progress"] == 0 and beats[0]["status"] == beats[-1]["status"]
    # paws never disappear while Doggo is still exploring; they fade only in the final rest
    first_fade = next(i for i, b in enumerate(beats) if b["paw_alpha"] < 1.0)
    assert all(b["state"] == "rest" for b in beats[first_fade:])
    assert all(len(b["paws"]) == 5 for b in beats[first_fade:])
    alphas = [b["paw_alpha"] for b in beats[first_fade:]]
    assert alphas == sorted(alphas, reverse=True) and alphas[-1] == 0.0


# ---------------------------------------------------------------------------
# Header / month labels / footer layout
# ---------------------------------------------------------------------------
def test_month_labels_never_overlap_header_or_row0_doggo_across_all_frames():
    coords = [(c, 0, 2 + (c % 5) + (30 if c in (4, 43) else 0), c in (4, 43)) for c in (0, 4, 8, 17, 26, 39, 43, 47, 52)]
    grid, active = _make_grid_with_active(coords)
    tl = build_timeline(grid, active, sum(d["count"] for d in active), active[-1])
    beats = R.expand_timeline(tl)
    assert any(b["state"] == "happy" and b["dy"] < 0 and b["target"]["row"] == 0 for b in beats)  # hop on row 0 exercised

    probe_draw = ImageDraw.Draw(Image.new("RGB", (R.W, R.H)))
    sub_bbox = probe_draw.textbbox((94, 48), "@SamSurve · 265 contributions in the last year", font=R.get_font(13))
    month_font = R.get_font(11)
    labels = R.compute_month_labels(grid, font=month_font)
    assert labels
    label_boxes = [probe_draw.textbbox((R.GX + col * R.STEP, R.MONTH_LABEL_Y), lbl, font=month_font) for col, lbl in labels]
    for box in label_boxes:
        assert box[1] > sub_bbox[3], f"Month label {box} overlaps header subtitle {sub_bbox}"
    max_label_bottom = max(box[3] for box in label_boxes)
    for idx, b in enumerate(beats):
        _sx, sy = R.sprite_origin(b)
        alpha_box = R.render_corgi_frame(b["state"], b["frame"], b["facing_left"]).getchannel("A").getbbox()
        top_screen_y = sy + alpha_box[1] * R.SCALE
        assert top_screen_y > max_label_bottom, f"Frame {idx} ({b['state']}) sprite top {top_screen_y} overlaps labels {max_label_bottom}"


def test_footer_elements_never_overlap_for_any_status():
    coords = _spread_coords(38, new=(0, 1, 2, 3, 4, 5, 6, 7))
    _, _, _, _, _, beats = _pipeline(coords)
    statuses = {b["status"] for b in beats} | {"SNIFFING · SEPTEMBER 27", "NEW COMMIT DETECTED!", "PAWPRINT VERIFIED · 5 / 5",
                                                "EXPLORATION COMPLETE · 5 / 5"}
    draw = ImageDraw.Draw(Image.new("RGB", (R.W, R.H)))
    f_sub, f_small = R.get_font(13), R.get_font(11)
    for n in (1, 3, 5):
        label = f"TOP {n} DAYS"
        geo = R.footer_geometry(n, draw.textlength(label, font=f_small))
        for s in statuses:
            box = draw.textbbox((R.GUTTER_LEFT + 16, R.H - 43), R._short_status(s), font=f_sub)
            assert box[2] < geo["label"][0] - 8, f"status {s!r} runs into the progress label"
            assert box[3] <= R.H - R.CARD_MARGIN
        lab_box = draw.textbbox((geo["label"][0], R.H - 41), label, font=f_small)
        assert lab_box[2] <= geo["pips"][0] and geo["pips"][2] < geo["legend"][0]
        assert geo["legend"][2] <= R.W - R.CARD_MARGIN and geo["legend"][3] <= R.H - R.CARD_MARGIN


def test_header_best_day_text_clear_of_title(tmp_path):
    grid, active, total, peak, tl, _ = _pipeline(_spread_coords(38))
    draw = ImageDraw.Draw(Image.new("RGB", (R.W, R.H)))
    s = f"Best day  {peak['count']} on {peak['date']}"
    right = draw.textlength(s, font=R.get_font(13))
    title_box = draw.textbbox((94, 24), "Contribution Doggo", font=R.get_font(18))
    assert R.W - R.GUTTER_LEFT - right > title_box[2] + 40


# ---------------------------------------------------------------------------
# Determinism and variation
# ---------------------------------------------------------------------------
def _gif_hash(path) -> str:
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def test_rendering_is_deterministic_and_independent_of_input_order(tmp_path):
    coords = _spread_coords(38, new=(1,))
    grid, active = _make_grid_with_active(coords)
    total = sum(d["count"] for d in active)
    tl1 = build_timeline(grid, active, total, active[0])
    shuffled = list(active)
    random.Random(3).shuffle(shuffled)
    tl2 = build_timeline(grid, shuffled, total, active[0])
    assert R.expand_timeline(tl1) == R.expand_timeline(tl2)
    a, b = tmp_path / "a.gif", tmp_path / "b.gif"
    R.render_gif(grid, tl1, total, active[0], "SamSurve", str(a))
    R.render_gif(grid, tl2, total, active[0], "SamSurve", str(b))
    assert _gif_hash(a) == _gif_hash(b)


def test_variant_seed_depends_only_on_date_and_coordinates():
    t = {"date": "2026-09-27", "col": 42, "row": 0, "count": 5, "is_new": True}
    u = {"date": "2026-09-27", "col": 42, "row": 0, "count": 99}
    v = {"date": "2026-09-28", "col": 42, "row": 1, "count": 5}
    assert variant_seed(t) == variant_seed(u) != variant_seed(v)
    import zlib
    assert variant_seed(t) == zlib.crc32(b"2026-09-27|42|0")                      # stable crc32, not salted hash()


def test_visits_use_different_sniff_paw_and_happy_variants():
    seqs = {"sniff": set(), "paw_touch": set(), "happy": set()}
    for seed in range(12):
        coords = _spread_coords(5, seed=seed)
        _, active, _, _, _, beats = _pipeline(coords)
        for t in select_top_targets(active):
            mine = [b for b in beats if (b.get("target") or {}).get("date") == t["date"] and not b["new"]]
            for st in seqs:
                seqs[st].add(tuple(b["frame"] for b in mine if b["state"] == st))
    assert all(len(v) >= 2 for v in seqs.values()), {k: len(v) for k, v in seqs.items()}


def test_pretty_date_format():
    assert pretty_date("2026-09-21") == "SEPTEMBER 21"
    assert pretty_date("2026-12-04") == "DECEMBER 4"


def test_preview_script_refuses_production_paths(tmp_path):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("preview_doggo", Path(__file__).resolve().parent.parent / "scripts" / "preview_doggo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    root = Path(__file__).resolve().parent.parent
    for bad in (root / "dist", root / "data", root / "dist" / "nested"):
        with pytest.raises(SystemExit):
            mod._safe_out_dir(str(bad))
    assert mod._safe_out_dir(str(tmp_path / "ok")).is_dir()


def test_header_best_day_uses_top5_tie_break():
    grid, active = _make_grid_with_active([(10, 1, 26, False), (30, 2, 26, False), (20, 3, 9, False)])
    older, newer = sorted((d for d in active if d["count"] == 26), key=lambda d: d["date"])
    assert R.best_day(grid, fallback=older)["date"] == newer["date"]           # tie -> more recent
    assert R.best_day(grid)["date"] == select_top_targets(active)[0]["date"]  # same as Top-5 rank 1
    assert R.best_day({}, fallback=None) is None


def test_preview_script_validates_calendar_before_generating(tmp_path, monkeypatch, capsys):
    import importlib.util
    from pathlib import Path
    from src.fetcher import ContributionResult
    spec = importlib.util.spec_from_file_location("preview_doggo2", Path(__file__).resolve().parent.parent / "scripts" / "preview_doggo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    grid, active = _make_grid_with_active(_spread_coords(8))
    for v in grid.values():
        v["count_verified"] = True
    partial = {k: v for k, v in grid.items() if k != (20, 3)}                   # missing interior date
    monkeypatch.setattr(mod, "fetch_contributions_web", lambda u: ContributionResult(partial, active, 1, active[0], False))
    monkeypatch.setattr("sys.argv", ["preview_doggo.py", "--out-dir", str(tmp_path / "pv")])
    assert mod.main() == 1
    assert "refusing to generate a preview" in capsys.readouterr().err
    assert not list((tmp_path / "pv").glob("*"))                                # nothing generated
