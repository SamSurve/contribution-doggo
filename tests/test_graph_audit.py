"""
Regression tests for M1 (exact month-label alignment) and M2 (read-only parity audit).
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, Tuple

import pytest
import requests

import scripts.audit_contribution_parity as audit
from src import renderer as R
from src import snapshot
from src.fetcher import ContributionResult, fetch_contributions_web


def _build_calendar_range(start: date, end: date) -> Dict[Tuple[int, int], Dict[str, Any]]:
    """Build a contiguous Sunday-first 7-row contribution grid between start and end inclusive."""
    start_sunday = start - timedelta(days=(start.weekday() + 1) % 7)
    grid: Dict[Tuple[int, int], Dict[str, Any]] = {}
    cur = start
    while cur <= end:
        offset_days = (cur - start_sunday).days
        col = offset_days // 7
        row = (cur.weekday() + 1) % 7
        grid[(col, row)] = {
            "date": cur.isoformat(),
            "col": col,
            "row": row,
            "count": 1 if (col + row) % 5 == 0 else 0,
            "commit_count": 1 if (col + row) % 5 == 0 else 0,
            "commit_tracking_available": True,
            "level": 1 if (col + row) % 5 == 0 else 0,
            "count_verified": True,
        }
        cur += timedelta(days=1)
    return grid


# ---------------------------------------------------------------------------
# M1: Month-label alignment regression fixtures & tests
# ---------------------------------------------------------------------------


def test_month_labels_nov30_2025_to_dec05_2026():
    grid = _build_calendar_range(date(2025, 11, 30), date(2026, 12, 5))
    labels = R.compute_month_labels(grid)

    expected = [
        (0, "Dec"),
        (4, "Jan"),
        (8, "Feb"),
        (12, "Mar"),
        (17, "Apr"),
        (21, "May"),
        (26, "Jun"),
        (30, "Jul"),
        (34, "Aug"),
        (39, "Sep"),
        (43, "Oct"),
        (47, "Nov"),
    ]
    assert labels == expected


def test_month_labels_dec05_2026_single_and_trailing_windows():
    # Single-day fixture on Dec 5, 2026: anchor 2026-11-30 is outside window and 1 col is too narrow
    single_day = {(52, 6): {"date": "2026-12-05", "col": 52, "row": 6, "count": 2, "level": 1}}
    assert R.compute_month_labels(single_day) == []

    # 1-year trailing window starting Dec 5, 2025 (partial Dec 2025) through Dec 5, 2026 (partial Dec 2026)
    trailing = _build_calendar_range(date(2025, 12, 5), date(2026, 12, 5))
    labels = R.compute_month_labels(trailing)
    # Dec 2025 anchor (2025-12-01) is before min_date (2025-12-05), Dec 2026 (col 52) lacks width
    assert labels == [
        (4, "Jan"),
        (8, "Feb"),
        (12, "Mar"),
        (17, "Apr"),
        (21, "May"),
        (26, "Jun"),
        (30, "Jul"),
        (34, "Aug"),
        (39, "Sep"),
        (43, "Oct"),
        (47, "Nov"),
    ]


def test_month_labels_start_on_sunday_monday_and_other_weekdays():
    # Full window from 2025-11-30..2026-12-05 contains:
    # - Sunday starts: 2026-02-01 (col 8), 2026-03-01 (col 12), 2026-11-01 (col 47)
    # - Monday starts: 2025-12-01 (col 0), 2026-06-01 (col 26)
    # - Other weekdays: Tue 2026-09-01 (39), Wed 2026-04-01 (17) & 2026-07-01 (30),
    #   Thu 2026-01-01 (4) & 2026-10-01 (43), Fri 2026-05-01 (21), Sat 2026-08-01 (34)
    grid = _build_calendar_range(date(2025, 11, 30), date(2026, 12, 5))
    by_label = {lbl: col for col, lbl in R.compute_month_labels(grid)}
    assert by_label["Feb"] == 8
    assert by_label["Mar"] == 12
    assert by_label["Nov"] == 47
    assert by_label["Dec"] == 0
    assert by_label["Jun"] == 26
    assert by_label["Jan"] == 4
    assert by_label["Apr"] == 17
    assert by_label["May"] == 21
    assert by_label["Jul"] == 30
    assert by_label["Aug"] == 34
    assert by_label["Sep"] == 39
    assert by_label["Oct"] == 43

    # Calendar starting directly on Sunday 2026-02-01: Feb's Monday anchor (2026-01-26) is outside window
    sunday_start = _build_calendar_range(date(2026, 2, 1), date(2026, 5, 2))
    assert R.compute_month_labels(sunday_start) == [
        (3, "Mar"),   # 2026-02-23 in week of 2026-02-22 (col 3)
        (8, "Apr"),   # 2026-03-30 in week of 2026-03-29 (col 8)
    ]

    # Calendar starting directly on Monday 2025-12-01: Dec anchor (2025-12-01) IS inside window at col 0
    # Ending 2026-03-07 puts Mar anchor (2026-02-23) at col 12 with 2 columns (12..13), so Mar fits too
    monday_start = _build_calendar_range(date(2025, 12, 1), date(2026, 3, 7))
    assert R.compute_month_labels(monday_start) == [
        (0, "Dec"),
        (4, "Jan"),
        (8, "Feb"),
        (12, "Mar"),
    ]


def test_month_labels_partial_first_and_partial_final_months():
    # Partial first month: 2025-11-15..2026-02-28 (Nov 2025 anchor 2025-10-27 is outside window)
    partial_first = _build_calendar_range(date(2025, 11, 15), date(2026, 2, 28))
    assert R.compute_month_labels(partial_first) == [
        (3, "Dec"),
        (7, "Jan"),
        (11, "Feb"),
    ]

    # Partial final month with 1 column (Dec 1..5 in col 52): suppressed due to insufficient space
    partial_end_1col = _build_calendar_range(date(2025, 11, 30), date(2026, 12, 5))
    assert "Dec" not in [lbl for col, lbl in R.compute_month_labels(partial_end_1col) if col >= 48]

    # Partial final month with 2 columns (Dec 1..12 spanning cols 51..52): fits at col 51
    partial_end_2cols = _build_calendar_range(date(2025, 12, 7), date(2026, 12, 12))
    labels_2cols = R.compute_month_labels(partial_end_2cols)
    assert labels_2cols[-1] == (51, "Dec")


def test_month_labels_closely_spaced_never_overlap_or_shift_columns():
    # Synthetic sparse grid with month anchors in adjacent columns (0, 1, 2) plus cols 6..7
    sparse_grid = {
        (0, 1): {"date": "2025-12-01", "col": 0, "row": 1, "level": 1},  # Dec anchor col 0
        (1, 4): {"date": "2026-01-01", "col": 1, "row": 4, "level": 1},  # Jan anchor col 1 (too close to col 0)
        (2, 3): {"date": "2026-04-01", "col": 2, "row": 3, "level": 1},  # Apr anchor col 2 (fits after col 0)
        (6, 1): {"date": "2026-06-01", "col": 6, "row": 1, "level": 1},  # Jun anchor col 6
        (7, 1): {"date": "2026-06-08", "col": 7, "row": 1, "level": 1},  # Gives Jun 2 columns so it fits
    }
    labels = R.compute_month_labels(sparse_grid)
    # Jan at col 1 is suppressed rather than overlapping Dec or shifting to col 2
    assert labels == [(0, "Dec"), (2, "Apr"), (6, "Jun")]

    # Verify non-overlapping horizontal bounding boxes for every returned label
    font = R.get_font(11)
    prev_right = -float("inf")
    for col, label in labels:
        x = R.GX + col * R.STEP
        w = font.getlength(label)
        assert x >= prev_right + 4.0
        prev_right = x + w


def test_renderer_preserves_grid_layout_and_renders_clean_header(tmp_path):
    grid = _build_calendar_range(date(2025, 11, 30), date(2026, 12, 5))
    # Verify centralized geometry constants
    assert (R.W, R.H) == (1280, 340)
    assert (R.GX, R.GY, R.CELL, R.GAP, R.STEP, R.WEEKS) == (76, 118, 18, 4, 22, 53)

    out_gif = tmp_path / "m1_check.gif"
    active = [v for v in grid.values() if v["count"] > 0]
    from src.planner import build_timeline
    tl = build_timeline(grid, active, sum(v["count"] for v in grid.values()), active[0])
    R.render_gif(grid, tl, sum(v["count"] for v in grid.values()), active[0], "SamSurve", str(out_gif))
    assert out_gif.is_file() and out_gif.stat().st_size > 0


# ---------------------------------------------------------------------------
# M2: Graph parity audit tests
# ---------------------------------------------------------------------------


def test_audit_identical_calendars_zero_discrepancies():
    grid = _build_calendar_range(date(2026, 10, 1), date(2026, 10, 14))
    report = audit.compare_calendars(grid, grid)
    assert report["graphql_dates"] == 14
    assert report["public_dates"] == 14
    assert report["missing_extra_count"] == 0
    assert report["position_mismatches"] == 0
    assert report["level_mismatches"] == 0
    assert report["verified_count_mismatches"] == 0
    assert report["unverified_public_counts"] == 0
    assert report["total_discrepancies"] == 0
    assert report["discrepancies"] == []


def test_audit_detects_missing_dates():
    g_grid = _build_calendar_range(date(2026, 10, 1), date(2026, 10, 5))
    p_grid = {k: v for k, v in g_grid.items() if v["date"] != "2026-10-03"}

    report = audit.compare_calendars(g_grid, p_grid)
    assert report["missing_dates"] == ["2026-10-03"]
    assert report["extra_dates"] == []
    assert report["missing_extra_count"] == 1
    assert report["total_discrepancies"] == 1
    assert report["discrepancies"][0]["date"] == "2026-10-03"
    assert report["discrepancies"][0]["kind"] == "missing_in_public"


def test_audit_detects_extra_dates():
    g_grid = _build_calendar_range(date(2026, 10, 1), date(2026, 10, 4))
    p_grid = _build_calendar_range(date(2026, 10, 1), date(2026, 10, 5))

    report = audit.compare_calendars(g_grid, p_grid)
    assert report["missing_dates"] == []
    assert report["extra_dates"] == ["2026-10-05"]
    assert report["missing_extra_count"] == 1
    assert report["total_discrepancies"] == 1
    assert report["discrepancies"][0]["date"] == "2026-10-05"
    assert report["discrepancies"][0]["kind"] == "extra_in_public"


def test_audit_detects_date_position_mismatches_by_date():
    # Shift public grid columns by +1 while keeping identical cell attributes -> must compare by date
    g_grid = {
        (4, 4): {"date": "2026-10-01", "col": 4, "row": 4, "level": 2, "count": 5, "count_verified": True},
        (4, 5): {"date": "2026-10-02", "col": 4, "row": 5, "level": 1, "count": 1, "count_verified": True},
    }
    p_grid = {
        (5, 4): {"date": "2026-10-01", "col": 5, "row": 4, "level": 2, "count": 5, "count_verified": True},
        (4, 6): {"date": "2026-10-02", "col": 4, "row": 6, "level": 1, "count": 1, "count_verified": True},
    }

    report = audit.compare_calendars(g_grid, p_grid)
    assert report["missing_extra_count"] == 0
    assert report["position_mismatches"] == 2
    assert report["level_mismatches"] == 0
    assert report["verified_count_mismatches"] == 0
    assert [d["date"] for d in report["discrepancies"]] == ["2026-10-01", "2026-10-02"]
    assert "col=4, row=4" in report["discrepancies"][0]["graphql"]
    assert "col=5, row=4" in report["discrepancies"][0]["public"]


def test_audit_detects_level_mismatches():
    g_grid = {(0, 0): {"date": "2026-10-04", "col": 0, "row": 0, "level": 3, "count": 7, "count_verified": True}}
    p_grid = {(0, 0): {"date": "2026-10-04", "col": 0, "row": 0, "level": 2, "count": 7, "count_verified": True}}

    report = audit.compare_calendars(g_grid, p_grid)
    assert report["level_mismatches"] == 1
    assert report["verified_count_mismatches"] == 0
    assert report["discrepancies"][0]["kind"] == "level"
    assert report["discrepancies"][0]["graphql"] == 3
    assert report["discrepancies"][0]["public"] == 2


def test_audit_detects_verified_count_mismatches():
    g_grid = {(0, 0): {"date": "2026-10-04", "col": 0, "row": 0, "level": 2, "count": 9, "count_verified": True}}
    p_grid = {(0, 0): {"date": "2026-10-04", "col": 0, "row": 0, "level": 2, "count": 6, "count_verified": True}}

    report = audit.compare_calendars(g_grid, p_grid)
    assert report["level_mismatches"] == 0
    assert report["verified_count_mismatches"] == 1
    assert report["unverified_public_counts"] == 0
    assert report["discrepancies"][0]["kind"] == "verified_count"
    assert report["discrepancies"][0]["graphql"] == 9
    assert report["discrepancies"][0]["public"] == 6


def test_audit_excludes_unverified_counts_and_exposes_flag(monkeypatch):
    # Test public HTML scraper: one cell with tooltip (verified), one cell without tooltip (unverified fallback)
    html_sample = """
    <table>
      <td id="contribution-day-component-0-0" data-date="2026-10-04" data-level="3"></td>
      <td id="contribution-day-component-1-0" data-date="2026-10-05" data-level="4"></td>
      <tool-tip for="contribution-day-component-0-0">11 contributions on October 4, 2026.</tool-tip>
    </table>
    """

    class MockResp:
        text = html_sample
        status_code = 200
        def raise_for_status(self):
            pass

    monkeypatch.setattr(requests.Session, "get", lambda *args, **kwargs: MockResp())
    web_res = fetch_contributions_web("SamSurve")

    assert web_res.grid_days[(0, 0)]["count"] == 11
    assert web_res.grid_days[(0, 0)]["count_verified"] is True
    assert web_res.grid_days[(0, 1)]["count"] == 4  # level fallback preserved
    assert web_res.grid_days[(0, 1)]["count_verified"] is False

    # Compare against GraphQL where 2026-10-05 has actual count=25 (level=4):
    # must NOT report a verified_count mismatch for unverified 2026-10-05.
    g_grid = {
        (0, 0): {"date": "2026-10-04", "col": 0, "row": 0, "level": 3, "count": 11, "count_verified": True},
        (0, 1): {"date": "2026-10-05", "col": 0, "row": 1, "level": 4, "count": 25, "count_verified": True},
    }
    report = audit.compare_calendars(g_grid, web_res.grid_days)
    assert report["verified_count_mismatches"] == 0
    assert report["unverified_public_counts"] == 1
    assert report["total_discrepancies"] == 0


def test_audit_caps_output_at_25_discrepancies():
    start = date(2026, 1, 1)
    g_grid: Dict[Tuple[int, int], Dict[str, Any]] = {}
    p_grid: Dict[Tuple[int, int], Dict[str, Any]] = {}
    for i in range(30):
        d = (start + timedelta(days=i)).isoformat()
        col, row = i // 7, i % 7
        g_grid[(col, row)] = {"date": d, "col": col, "row": row, "level": 1, "count": 1, "count_verified": True}
        p_grid[(col, row)] = {"date": d, "col": col, "row": row, "level": 2, "count": 5, "count_verified": True}

    report = audit.compare_calendars(g_grid, p_grid, max_discrepancies=25)
    assert report["level_mismatches"] == 30
    assert report["verified_count_mismatches"] == 30
    assert report["total_discrepancies"] == 60
    assert len(report["discrepancies"]) == 25
    assert report["truncated"] is True
    summary = audit.format_audit_report(report, "SamSurve")
    assert "showing up to 25" in summary
    assert "35 more discrepancy(ies) omitted" in summary


def test_audit_network_failures_warn_only_and_redact_token(monkeypatch, capsys):
    secret_tok = "ghp_super_secret_audit_token_999"

    # 1. Missing token warns and exits 0
    rc = audit.run_audit(username="SamSurve", token=None)
    assert rc == 0
    out = capsys.readouterr().out
    assert "[AUDIT-WARN]" in out

    # 2. GraphQL failure warns, redacts token, and exits 0
    def failing_graphql(username, token, **kwargs):
        raise requests.ConnectionError(f"Connection failed with Bearer {token}")

    monkeypatch.setattr(audit, "fetch_contributions_graphql", failing_graphql)
    rc = audit.run_audit(username="SamSurve", token=secret_tok)
    assert rc == 0
    out = capsys.readouterr().out
    assert "[AUDIT-WARN]" in out
    assert secret_tok not in out

    # 3. Public page failure warns and exits 0
    sample_grid = {(0, 0): {"date": "2026-10-04", "col": 0, "row": 0, "level": 0, "count": 0}}
    monkeypatch.setattr(
        audit,
        "fetch_contributions_graphql",
        lambda username, token: ContributionResult(sample_grid, [], 0, None, True),
    )

    def failing_web(username, **kwargs):
        raise requests.Timeout("Public page timed out")

    monkeypatch.setattr(audit, "fetch_contributions_web", failing_web)
    rc = audit.run_audit(username="SamSurve", token=secret_tok)
    assert rc == 0
    out = capsys.readouterr().out
    assert "[AUDIT-WARN]" in out
    assert secret_tok not in out


def test_audit_never_calls_snapshot_writers_or_fallback_dispatcher(monkeypatch, capsys):
    snapshot_calls = []

    def forbidden_snapshot(*args, **kwargs):
        snapshot_calls.append(("snapshot", args, kwargs))
        raise AssertionError("Audit must never call snapshot-writing functions")

    monkeypatch.setattr(snapshot, "save_snapshot", forbidden_snapshot)
    monkeypatch.setattr(snapshot, "stage_snapshot_data", forbidden_snapshot)

    import src.fetcher as fetcher
    monkeypatch.setattr(
        fetcher,
        "fetch_contributions",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("Audit must not use fallback dispatcher")),
    )

    g_grid = {(0, 0): {"date": "2026-10-04", "col": 0, "row": 0, "level": 1, "count": 2, "count_verified": True}}
    p_grid = {(0, 0): {"date": "2026-10-04", "col": 0, "row": 0, "level": 1, "count": 2, "count_verified": True}}

    monkeypatch.setattr(
        audit,
        "fetch_contributions_graphql",
        lambda username, token: ContributionResult(g_grid, [g_grid[(0, 0)]], 2, g_grid[(0, 0)], True),
    )
    monkeypatch.setattr(
        audit,
        "fetch_contributions_web",
        lambda username: ContributionResult(p_grid, [p_grid[(0, 0)]], 2, p_grid[(0, 0)], False),
    )

    rc = audit.run_audit(username="SamSurve", token="dummy_token")
    assert rc == 0
    assert snapshot_calls == []
    out = capsys.readouterr().out
    assert "[AUDIT-OK]" in out
