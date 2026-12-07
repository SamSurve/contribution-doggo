"""Public-calendar validation: contiguous annual window, no 371-cell assumption, no padding."""
from datetime import date, timedelta

import pytest

from src import qa, renderer as R
from src.fetcher import ContributionResult, validate_public_calendar
from src.planner import build_timeline


def _cal(start: date, end: date, active=None):
    """Cells for start..end placed exactly as GitHub does (Sunday = row 0, week offset = column)."""
    first_sun = start - timedelta(days=(start.weekday() + 1) % 7)
    grid, d = {}, start
    while d <= end:
        row = (d.weekday() + 1) % 7
        col = ((d - timedelta(days=row)) - first_sun).days // 7
        cnt = (active or {}).get(d.isoformat(), 0)
        grid[(col, row)] = {"date": d.isoformat(), "col": col, "row": row, "count": cnt,
                            "count_verified": True, "commit_count": None, "level": min(4, cnt),
                            "commit_tracking_available": False}
        d += timedelta(days=1)
    return grid


def _res(grid, dup=False):
    act = [v for v in grid.values() if v["count"] > 0]
    return ContributionResult(grid, act, sum(v["count"] for v in grid.values()),
                              max(act, key=lambda x: x["count"]) if act else None, False, dup)


SUN = date(2025, 12, 7)


def test_365_cell_calendar_accepted():
    g = _cal(SUN, date(2026, 12, 6))
    assert len(g) == 365
    validate_public_calendar(_res(g))


def test_366_cell_calendar_accepted():
    g = _cal(SUN, date(2026, 12, 7))
    assert len(g) == 366
    validate_public_calendar(_res(g))


def test_full_371_cell_calendar_still_accepted():
    g = _cal(date(2025, 11, 30), date(2026, 12, 5))
    assert len(g) == 371
    validate_public_calendar(_res(g))


def test_partial_first_week_accepted():
    g = _cal(date(2025, 12, 10), date(2026, 12, 9))          # starts on a Wednesday
    assert len(g) == 365 and (0, 0) not in g and (0, 3) in g
    validate_public_calendar(_res(g))


def test_partial_final_week_accepted_and_no_padding():
    g = _cal(SUN, date(2026, 12, 9))
    assert (52, 6) not in g and len(g) == 368
    validate_public_calendar(_res(g))
    assert len(g) == 368                                       # validator never adds cells


def test_too_short_window_rejected():
    with pytest.raises(RuntimeError, match="annual window"):
        validate_public_calendar(_res(_cal(SUN, date(2026, 12, 5))))   # 364 days


def test_window_wider_than_53_weeks_rejected():
    with pytest.raises(RuntimeError):
        validate_public_calendar(_res(_cal(date(2025, 11, 29), date(2026, 12, 5))))  # 372 days


def test_missing_date_inside_calendar_rejected():
    g = _cal(SUN, date(2026, 12, 7))
    del g[(20, 3)]
    with pytest.raises(RuntimeError, match="not contiguous"):
        validate_public_calendar(_res(g))


def test_empty_calendar_rejected():
    with pytest.raises(RuntimeError):
        validate_public_calendar(_res({}))


def test_duplicate_coordinates_flag_rejected():
    with pytest.raises(RuntimeError, match="duplicate grid coordinates"):
        validate_public_calendar(_res(_cal(SUN, date(2026, 12, 7)), dup=True))


def test_duplicate_dates_rejected():
    g = _cal(SUN, date(2026, 12, 7))
    g[(21, 3)]["date"] = g[(20, 3)]["date"]      # same weekday/row, so only uniqueness fails
    with pytest.raises(RuntimeError, match="duplicate date"):
        validate_public_calendar(_res(g))


def test_unverified_tooltip_count_rejected():
    g = _cal(SUN, date(2026, 12, 7))
    g[(10, 2)]["count_verified"] = False
    with pytest.raises(RuntimeError, match="Unverified"):
        validate_public_calendar(_res(g))


def test_weekday_row_mismatch_rejected():
    g = _cal(SUN, date(2026, 12, 7))
    g[(10, 2)], g[(10, 3)] = {**g[(10, 3)], "row": 2}, {**g[(10, 2)], "row": 3}   # swap days across rows
    with pytest.raises(RuntimeError, match="weekday/row"):
        validate_public_calendar(_res(g))


def test_week_column_mismatch_rejected():
    g = _cal(SUN, date(2026, 12, 7))
    a, b = g[(10, 2)], g[(11, 2)]
    g[(10, 2)], g[(11, 2)] = {**b, "col": 10}, {**a, "col": 11}    # dates keep their row but swap weeks
    with pytest.raises(RuntimeError, match="week/column"):
        validate_public_calendar(_res(g))


def test_key_vs_item_coordinate_mismatch_and_out_of_grid_rejected():
    g = _cal(SUN, date(2026, 12, 7))
    g[(10, 2)]["col"] = 9
    with pytest.raises(RuntimeError, match="coordinate"):
        validate_public_calendar(_res(g))
    g2 = _cal(SUN, date(2026, 12, 7))
    g2[(53, 0)] = {**g2[(52, 1)], "col": 53, "row": 0}
    with pytest.raises(RuntimeError, match="outside the 53x7 grid"):
        validate_public_calendar(_res(g2))


def test_invalid_iso_date_level_and_count_rejected():
    for field, bad in (("date", "2026-13-40"), ("level", 5), ("count", -1)):
        g = _cal(SUN, date(2026, 12, 7))
        g[(10, 2)][field] = bad
        with pytest.raises(RuntimeError):
            validate_public_calendar(_res(g))


def test_renderer_shows_unused_positions_as_empty_level0(tmp_path):
    g = _cal(SUN, date(2026, 12, 6), active={"2026-09-27": 9, "2026-11-08": 12})
    validate_public_calendar(_res(g))
    res = _res(g)
    tl = build_timeline(g, res.active_days, res.total_contributions, res.brightest_day)
    out = tmp_path / "p.gif"
    R.render_gif(g, tl, res.total_contributions, res.brightest_day, "SamSurve", str(out))
    frames, _, loop = qa.decode_gif(str(out))
    assert loop == 0 and len(g) == 365
    for (c, r) in [(52, 1), (52, 6)]:                         # positions with no date
        assert (c, r) not in g
        x0, y0 = R.cell_origin(c, r)
        for fr in (frames[0], frames[-1]):
            assert fr.getpixel((x0 + 9, y0 + 2)) == R.LEVELS[0]
            assert fr.getpixel((x0 + 9, y0 + 9)) == R.LEVELS[0]
