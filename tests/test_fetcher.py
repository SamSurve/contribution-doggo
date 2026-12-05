"""
Tests for contribution data fetching, true commit detection,
timezone normalization, pagination, and grid-square mapping.
"""
import json
import pytest
from datetime import date, timedelta
from pathlib import Path
from src.fetcher import (
    ContributionResult,
    aggregate_commit_contributions,
    fetch_contributions,
    fetch_contributions_graphql,
    normalize_occurred_at,
    validate_public_calendar,
)
from src.planner import build_timeline, select_diverse_targets
from src.snapshot import detect_new_contributions


def test_synthetic_offline_fallback():
    # Explicitly permitted fallback returns a 53x7 calendar
    grid_days, active_days, total, brightest = fetch_contributions(
        username="mock_user_xyz", token="invalid", allow_synthetic=True
    )
    assert len(grid_days) == 53 * 7
    assert total >= 0


def test_production_rejects_synthetic_fallback(monkeypatch):
    # Production runs must not silently overwrite output with synthetic data
    monkeypatch.delenv("ALLOW_SYNTHETIC", raising=False)
    with pytest.raises(RuntimeError, match="Failed to fetch live contribution data"):
        fetch_contributions(username="mock_user_xyz", token="invalid", allow_synthetic=False)


def test_timezone_and_midnight_boundary_handling():
    """
    OccurredAt timestamps near midnight (+/- UTC shifts)
    must align correctly with the calendar's valid YYYY-MM-DD dates.
    """
    valid_calendar_dates = {"2026-10-28", "2026-10-29", "2026-10-30"}

    # Direct match
    assert normalize_occurred_at("2026-10-29T12:00:00Z", valid_calendar_dates) == "2026-10-29"

    # Shifted UTC time where raw date is outside calendar dates
    # E.g., 2026-10-31T00:05:00Z when 2026-10-30 is the last calendar date
    assert normalize_occurred_at("2026-10-31T00:05:00Z", valid_calendar_dates) == "2026-10-30"

    # E.g., 2026-10-27T23:55:00Z when 2026-10-28 is the first calendar date
    assert normalize_occurred_at("2026-10-27T23:55:00Z", valid_calendar_dates) == "2026-10-28"


def test_aggregate_commit_contributions_multiple_repos():
    """
    Verifies that commitCount values are summed across multiple repositories
    for the same calendar date.
    """
    valid_dates = {"2026-10-29", "2026-10-30"}
    repos_data = [
        {
            "repository": {"nameWithOwner": "SamSurve/RepoA"},
            "contributions": {
                "nodes": [
                    {"occurredAt": "2026-10-29T10:00:00Z", "commitCount": 15, "isRestricted": False},
                    {"occurredAt": "2026-10-30T10:00:00Z", "commitCount": 4, "isRestricted": False},
                ]
            },
        },
        {
            "repository": {"nameWithOwner": "SamSurve/RepoB"},
            "contributions": {
                "nodes": [
                    {"occurredAt": "2026-10-29T15:30:00Z", "commitCount": 9, "isRestricted": False},
                ]
            },
        },
    ]
    daily = aggregate_commit_contributions(repos_data, valid_dates)
    # RepoA (15) + RepoB (9) = 24 on 2026-10-29
    assert daily["2026-10-29"] == 24
    assert daily["2026-10-30"] == 4


def test_correct_grid_square_mapping():
    """
    Every parsed day in grid_days must map to a valid (col, row) coordinate
    within bounds 0 <= col < 53 and 0 <= row < 7.
    """
    grid_days, active_days, total, brightest = fetch_contributions(
        username="mock_user_xyz", token="invalid", allow_synthetic=True
    )
    assert len(grid_days) == 53 * 7
    for (c, r), item in grid_days.items():
        assert 0 <= c < 53, f"Col {c} out of bounds"
        assert 0 <= r < 7, f"Row {r} out of bounds"
        assert item["col"] == c
        assert item["row"] == r
        assert len(item["date"]) == 10
        assert "commit_count" in item


def test_graphql_pagination(monkeypatch):
    """
    Mocks a paginated GraphQL response where a repository's contributions
    has hasNextPage=True, verifying that subsequent pages are requested and aggregated.
    """
    call_count = 0

    class MockResponse:
        def __init__(self, json_data, status_code=200):
            self._json = json_data
            self.status_code = status_code

        def json(self):
            return self._json

        def raise_for_status(self):
            pass

    page1_data = {
        "data": {
            "user": {
                "contributionsCollection": {
                    "contributionCalendar": {
                        "totalContributions": 25,
                        "weeks": [
                            {
                                "contributionDays": [
                                    {"date": "2026-10-29", "contributionCount": 25, "contributionLevel": "FOURTH_QUARTILE", "weekday": 4}
                                ]
                            }
                        ],
                    },
                    "commitContributionsByRepository": [
                        {
                            "repository": {"nameWithOwner": "SamSurve/LargeRepo"},
                            "contributions": {
                                "nodes": [
                                    {"occurredAt": "2026-10-29T08:00:00Z", "commitCount": 10, "isRestricted": False}
                                ],
                                "pageInfo": {"hasNextPage": True, "endCursor": "cursor_page_2"},
                            },
                        }
                    ],
                }
            }
        }
    }

    page2_data = {
        "data": {
            "user": {
                "contributionsCollection": {
                    "commitContributionsByRepository": [
                        {
                            "repository": {"nameWithOwner": "SamSurve/LargeRepo"},
                            "contributions": {
                                "nodes": [
                                    {"occurredAt": "2026-10-29T14:00:00Z", "commitCount": 15, "isRestricted": False}
                                ],
                                "pageInfo": {"hasNextPage": False, "endCursor": None},
                            },
                        }
                    ]
                }
            }
        }
    }

    def mock_post(self, url, headers=None, json=None, timeout=None):
        nonlocal call_count
        call_count += 1
        if "cursor" in json.get("variables", {}):
            return MockResponse(page2_data)
        return MockResponse(page1_data)

    import requests
    monkeypatch.setattr(requests.Session, "post", mock_post)

    grid_days, active_days, total, brightest = fetch_contributions_graphql(
        username="SamSurve", token="fake_token"
    )

    assert call_count == 2, f"Expected 2 GraphQL calls for pagination, got {call_count}"
    assert (0, 4) in grid_days
    # Commits from page 1 (10) + page 2 (15) = 25
    assert grid_days[(0, 4)]["commit_count"] == 25


def test_web_fallback_marks_commit_tracking_unavailable(monkeypatch):
    """
    Public web fallback must never equate total contribution counts with commits.
    Must set commit_count=None and commit_tracking_available=False.
    """
    html_sample = """
    <div>
      <td id="contribution-day-component-2-10" data-date="2026-10-25" data-level="3"></td>
      <tool-tip for="contribution-day-component-2-10">8 contributions on October 25, 2026</tool-tip>
    </div>
    """
    class MockWebResponse:
        def __init__(self, text):
            self.text = text
            self.status_code = 200
        def raise_for_status(self):
            pass

    import requests
    monkeypatch.setattr(requests.Session, "get", lambda self, url, headers=None, timeout=None: MockWebResponse(html_sample))

    from src.fetcher import fetch_contributions_web
    res = fetch_contributions_web(username="SamSurve")

    assert res.commit_tracking_available is False
    grid_days, active_days, total, brightest = res
    assert (10, 2) in grid_days
    item = grid_days[(10, 2)]
    assert item["count"] == 8
    # Must NEVER use total contribution count as commit count
    assert item["commit_count"] is None
    assert item["commit_tracking_available"] is False


def test_graphql_pagination_missing_cursor_raises(monkeypatch):
    """
    If hasNextPage is True but endCursor is missing or empty,
    pagination must raise RuntimeError and never silently truncate.
    """
    page_data = {
        "data": {
            "user": {
                "contributionsCollection": {
                    "contributionCalendar": {
                        "totalContributions": 10,
                        "weeks": [{"contributionDays": [{"date": "2026-10-29", "contributionCount": 10, "contributionLevel": "FOURTH_QUARTILE", "weekday": 4}]}],
                    },
                    "commitContributionsByRepository": [
                        {
                            "repository": {"nameWithOwner": "SamSurve/RepoWithBuggyCursor"},
                            "contributions": {
                                "nodes": [{"occurredAt": "2026-10-29T10:00:00Z", "commitCount": 5, "isRestricted": False}],
                                "pageInfo": {"hasNextPage": True, "endCursor": None},  # Missing cursor!
                            },
                        }
                    ],
                }
            }
        }
    }
    class MockResp:
        def __init__(self, d):
            self._d = d
            self.status_code = 200
        def json(self):
            return self._d
        def raise_for_status(self):
            pass

    import requests
    monkeypatch.setattr(requests.Session, "post", lambda self, url, headers=None, json=None, timeout=None: MockResp(page_data))

    with pytest.raises(RuntimeError, match="endCursor is missing or empty"):
        fetch_contributions_graphql(username="SamSurve", token="fake_token")


def test_graphql_pagination_non_advancing_cursor_raises(monkeypatch):
    """
    If endCursor does not advance between pages, pagination must raise RuntimeError.
    """
    page_data = {
        "data": {
            "user": {
                "contributionsCollection": {
                    "contributionCalendar": {
                        "totalContributions": 10,
                        "weeks": [{"contributionDays": [{"date": "2026-10-29", "contributionCount": 10, "contributionLevel": "FOURTH_QUARTILE", "weekday": 4}]}],
                    },
                    "commitContributionsByRepository": [
                        {
                            "repository": {"nameWithOwner": "SamSurve/RepoStuckCursor"},
                            "contributions": {
                                "nodes": [{"occurredAt": "2026-10-29T10:00:00Z", "commitCount": 5, "isRestricted": False}],
                                "pageInfo": {"hasNextPage": True, "endCursor": "stuck_cursor_token"},
                            },
                        }
                    ],
                }
            }
        }
    }
    class MockResp:
        def __init__(self, d):
            self._d = d
            self.status_code = 200
        def json(self):
            return self._d
        def raise_for_status(self):
            pass

    import requests
    # Both initial and subsequent paginate calls return the same endCursor
    monkeypatch.setattr(requests.Session, "post", lambda self, url, headers=None, json=None, timeout=None: MockResp(page_data))

    with pytest.raises(RuntimeError, match="non-advancing endCursor"):
        fetch_contributions_graphql(username="SamSurve", token="fake_token")


def test_graphql_pagination_missing_repo_raises(monkeypatch):
    """
    If the matching repository is missing in the paginated response,
    pagination must raise RuntimeError instead of silently terminating.
    """
    page1_data = {
        "data": {
            "user": {
                "contributionsCollection": {
                    "contributionCalendar": {
                        "totalContributions": 10,
                        "weeks": [{"contributionDays": [{"date": "2026-10-29", "contributionCount": 10, "contributionLevel": "FOURTH_QUARTILE", "weekday": 4}]}],
                    },
                    "commitContributionsByRepository": [
                        {
                            "repository": {"nameWithOwner": "SamSurve/RepoToFind"},
                            "contributions": {
                                "nodes": [{"occurredAt": "2026-10-29T10:00:00Z", "commitCount": 5, "isRestricted": False}],
                                "pageInfo": {"hasNextPage": True, "endCursor": "page_2_cursor"},
                            },
                        }
                    ],
                }
            }
        }
    }
    page2_missing_repo = {
        "data": {
            "user": {
                "contributionsCollection": {
                    # No RepoToFind here!
                    "commitContributionsByRepository": [],
                }
            }
        }
    }
    class MockResp:
        def __init__(self, d):
            self._d = d
            self.status_code = 200
        def json(self):
            return self._d
        def raise_for_status(self):
            pass

    import requests
    def mock_post(self, url, headers=None, json=None, timeout=None):
        if "cursor" in json.get("variables", {}):
            return MockResp(page2_missing_repo)
        return MockResp(page1_data)

    monkeypatch.setattr(requests.Session, "post", mock_post)

    with pytest.raises(RuntimeError, match="matching repository 'SamSurve/RepoToFind' not found"):
        fetch_contributions_graphql(username="SamSurve", token="fake_token")


def test_graphql_pagination_graphql_error_raises(monkeypatch):
    """
    If paginated query returns GraphQL errors, must raise RuntimeError immediately.
    """
    page1_data = {
        "data": {
            "user": {
                "contributionsCollection": {
                    "contributionCalendar": {
                        "totalContributions": 10,
                        "weeks": [{"contributionDays": [{"date": "2026-10-29", "contributionCount": 10, "contributionLevel": "FOURTH_QUARTILE", "weekday": 4}]}],
                    },
                    "commitContributionsByRepository": [
                        {
                            "repository": {"nameWithOwner": "SamSurve/RepoError"},
                            "contributions": {
                                "nodes": [{"occurredAt": "2026-10-29T10:00:00Z", "commitCount": 5, "isRestricted": False}],
                                "pageInfo": {"hasNextPage": True, "endCursor": "page_2_cursor"},
                            },
                        }
                    ],
                }
            }
        }
    }
    page2_error = {
        "errors": [{"message": "Rate limit exceeded during connection pagination"}]
    }
    class MockResp:
        def __init__(self, d):
            self._d = d
            self.status_code = 200
        def json(self):
            return self._d
        def raise_for_status(self):
            pass

    import requests
    def mock_post(self, url, headers=None, json=None, timeout=None):
        if "cursor" in json.get("variables", {}):
            return MockResp(page2_error)
        return MockResp(page1_data)

    monkeypatch.setattr(requests.Session, "post", mock_post)

    with pytest.raises(RuntimeError, match="GraphQL pagination error"):
        fetch_contributions_graphql(username="SamSurve", token="fake_token")


def test_incomplete_graphql_missing_collection_raises(monkeypatch):
    """
    If GraphQL response is missing contributionsCollection, it must raise RuntimeError.
    """
    payload = {"data": {"user": {"login": "SamSurve"}}}
    class MockResp:
        def __init__(self, d): self._d = d; self.status_code = 200
        def json(self): return self._d
        def raise_for_status(self): pass

    import requests
    monkeypatch.setattr(requests.Session, "post", lambda self, url, headers=None, json=None, timeout=None: MockResp(payload))

    with pytest.raises(RuntimeError, match="missing contributionsCollection"):
        fetch_contributions_graphql(username="SamSurve", token="fake_token")


def test_incomplete_graphql_missing_calendar_raises(monkeypatch):
    """
    If GraphQL response is missing contributionCalendar, it must raise RuntimeError.
    """
    payload = {"data": {"user": {"login": "SamSurve", "contributionsCollection": {"commitContributionsByRepository": []}}}}
    class MockResp:
        def __init__(self, d): self._d = d; self.status_code = 200
        def json(self): return self._d
        def raise_for_status(self): pass

    import requests
    monkeypatch.setattr(requests.Session, "post", lambda self, url, headers=None, json=None, timeout=None: MockResp(payload))

    with pytest.raises(RuntimeError, match="missing contributionCalendar"):
        fetch_contributions_graphql(username="SamSurve", token="fake_token")


def test_incomplete_graphql_missing_weeks_raises(monkeypatch):
    """
    If GraphQL response is missing weeks in contributionCalendar, it must raise RuntimeError.
    """
    payload = {"data": {"user": {"login": "SamSurve", "contributionsCollection": {"contributionCalendar": {"totalContributions": 0}}}}}
    class MockResp:
        def __init__(self, d): self._d = d; self.status_code = 200
        def json(self): return self._d
        def raise_for_status(self): pass

    import requests
    monkeypatch.setattr(requests.Session, "post", lambda self, url, headers=None, json=None, timeout=None: MockResp(payload))

    with pytest.raises(RuntimeError, match="missing weeks"):
        fetch_contributions_graphql(username="SamSurve", token="fake_token")


# ---------------------------------------------------------------------------
# Hybrid architecture tests (public visual truth + GraphQL commit detection)
# ---------------------------------------------------------------------------


def _build_full_calendar_fixtures(
    start: date = date(2025, 11, 30),
    web_overrides: dict | None = None,
    graphql_overrides: dict | None = None,
    commit_overrides: dict | None = None,
):
    """Build matching 53x7 web HTML and GraphQL ContributionResult fixtures."""
    web_overrides = web_overrides or {}
    graphql_overrides = graphql_overrides or {}
    commit_overrides = commit_overrides or {}

    html_parts = ["<table>"]
    g_grid = {}
    g_active = []
    for c in range(53):
        for r in range(7):
            d_str = (start + timedelta(days=c * 7 + r)).isoformat()
            w_cnt, w_lvl = web_overrides.get(d_str, (0, 0))
            g_cnt, g_lvl = graphql_overrides.get(d_str, (w_cnt, w_lvl))
            c_cnt = commit_overrides.get(d_str, 0)

            cid = f"contribution-day-component-{r}-{c}"
            html_parts.append(f'<td id="{cid}" data-date="{d_str}" data-level="{w_lvl}"></td>')
            tip = "No contributions" if w_cnt == 0 else f"{w_cnt} contributions"
            html_parts.append(f'<tool-tip for="{cid}">{tip} on {d_str}.</tool-tip>')

            g_item = {
                "date": d_str,
                "row": r,
                "col": c,
                "count": g_cnt,
                "commit_count": c_cnt,
                "commit_tracking_available": True,
                "level": g_lvl,
            }
            g_grid[(c, r)] = g_item
            if g_cnt > 0 or c_cnt > 0:
                g_active.append(g_item)

    html_parts.append("</table>")
    g_total = sum(v["count"] for v in g_grid.values())
    g_bright = max(g_active, key=lambda x: x["count"]) if g_active else None
    g_res = ContributionResult(g_grid, g_active, g_total, g_bright, commit_tracking_available=True)
    return "\n".join(html_parts), g_res


def _mock_web_get(monkeypatch, html_text: str):
    import requests

    class MockResp:
        status_code = 200
        text = html_text

        def raise_for_status(self):
            pass

    monkeypatch.setattr(requests.Session, "get", lambda *args, **kwargs: MockResp())


def test_hybrid_preserves_public_visual_data_and_overlays_graphql_commits(monkeypatch):
    """
    Visual counts, levels, active squares, total, and peak day must come strictly
    from the public web calendar while commit_count is overlaid by ISO date from GraphQL.
    """
    web_ov = {
        "2026-08-24": (1, 1),
        "2026-08-25": (0, 0),
        "2026-09-21": (4, 1),
        "2026-09-22": (2, 1),
        "2026-11-01": (18, 3),
        "2026-11-02": (15, 3),
    }
    gql_ov = {
        "2026-08-24": (0, 0),
        "2026-08-25": (1, 1),
        "2026-09-21": (3, 1),
        "2026-09-22": (3, 1),
        "2026-11-01": (17, 3),
        "2026-11-02": (16, 3),
    }
    commits = {
        "2026-09-21": 3,
        "2026-09-22": 2,
        "2026-11-01": 16,
        "2026-11-02": 14,
    }
    html, g_res = _build_full_calendar_fixtures(
        web_overrides=web_ov, graphql_overrides=gql_ov, commit_overrides=commits
    )
    _mock_web_get(monkeypatch, html)
    monkeypatch.setattr("src.fetcher.fetch_contributions_graphql", lambda username, token: g_res)

    res = fetch_contributions(username="SamSurve", token="fake_token", allow_synthetic=False)
    assert res.commit_tracking_available is True
    assert res.total_contributions == 40  # 1+4+2+18+15
    assert res.brightest_day["date"] == "2026-11-01"
    assert res.brightest_day["count"] == 18

    by_date = {v["date"]: v for v in res.grid_days.values()}
    assert (by_date["2026-08-24"]["count"], by_date["2026-08-24"]["level"], by_date["2026-08-24"]["commit_count"]) == (1, 1, 0)
    assert (by_date["2026-08-25"]["count"], by_date["2026-08-25"]["level"], by_date["2026-08-25"]["commit_count"]) == (0, 0, 0)
    assert (by_date["2026-09-21"]["count"], by_date["2026-09-21"]["commit_count"]) == (4, 3)
    assert (by_date["2026-11-01"]["count"], by_date["2026-11-01"]["commit_count"]) == (18, 16)
    assert (by_date["2026-11-02"]["count"], by_date["2026-11-02"]["commit_count"]) == (15, 14)

    # Every-square exploration visits strictly the public active squares (including 2026-08-24, excluding 2026-08-25)
    active_dates = {d["date"] for d in res.active_days}
    assert active_dates == {"2026-08-24", "2026-09-21", "2026-09-22", "2026-11-01", "2026-11-02"}
    targets = select_diverse_targets(res.active_days)
    assert {t["date"] for t in targets} == active_dates
    tl = build_timeline(res.grid_days, res.active_days, res.total_contributions, res.brightest_day)
    stamped = {b["target"]["date"] for b in tl if b["state"] == "paw_touch" and b.get("target")}
    assert stamped == active_dates


def test_public_html_incomplete_or_unverified_rejected_without_graphql_visual_fallback(monkeypatch):
    """
    Incomplete (<371 cells) or unverified (missing tooltip count=level) public HTML
    must raise RuntimeError and NEVER switch visual sources to GraphQL.
    """
    html_full, g_res = _build_full_calendar_fixtures(web_overrides={"2026-11-01": (5, 2)})
    monkeypatch.setattr("src.fetcher.fetch_contributions_graphql", lambda username, token: g_res)
    monkeypatch.delenv("ALLOW_SYNTHETIC", raising=False)

    # 1. Incomplete grid (< 371 cells)
    partial_html = "\n".join(html_full.splitlines()[:20])
    _mock_web_get(monkeypatch, partial_html)
    with pytest.raises(RuntimeError, match="Failed to fetch live contribution data"):
        fetch_contributions(username="SamSurve", token="fake_token", allow_synthetic=False)

    # 2. Unverified tooltip count (missing tooltip -> count_verified=False)
    unverified_html = html_full.replace(
        '<tool-tip for="contribution-day-component-0-48">5 contributions on 2026-11-01.</tool-tip>',
        "",
    )
    _mock_web_get(monkeypatch, unverified_html)
    with pytest.raises(RuntimeError, match="Failed to fetch live contribution data"):
        fetch_contributions(username="SamSurve", token="fake_token", allow_synthetic=False)


def test_public_html_failure_preserves_production_output_via_rollback(tmp_path, monkeypatch):
    """
    If public HTML fails or is structurally invalid during doggo.main(),
    generation must fail and roll back, preserving prior valid GIF and snapshots.
    """
    import doggo

    out_gif = tmp_path / "dist" / "contribution-doggo.gif"
    data_snap = tmp_path / "data" / "contributions_snapshot.json"
    dist_snap = tmp_path / "dist" / "contributions_snapshot.json"
    out_gif.parent.mkdir(parents=True, exist_ok=True)
    data_snap.parent.mkdir(parents=True, exist_ok=True)

    prior_gif_bytes = b"GIF89a-VALID-PRIOR-BACKUP"
    prior_snap = json.dumps({"daily_counts": {"2026-11-01": 18}, "daily_commit_counts": {"2026-11-01": 16}})
    out_gif.write_bytes(prior_gif_bytes)
    data_snap.write_text(prior_snap, encoding="utf-8")
    dist_snap.write_text(prior_snap, encoding="utf-8")

    monkeypatch.setattr(doggo, "OUTPUT_PATH", str(out_gif))
    monkeypatch.setenv("SNAPSHOT_PATH", str(data_snap))
    monkeypatch.setenv("DIST_SNAPSHOT_PATH", str(dist_snap))
    monkeypatch.setattr(doggo, "TOKEN", "fake_token")
    monkeypatch.delenv("ALLOW_SYNTHETIC", raising=False)

    _, g_res = _build_full_calendar_fixtures(web_overrides={"2026-11-01": (17, 3)})
    monkeypatch.setattr("src.fetcher.fetch_contributions_graphql", lambda username, token: g_res)
    _mock_web_get(monkeypatch, "<html><body>broken calendar</body></html>")

    rc = doggo.main()
    assert rc == 1
    assert out_gif.read_bytes() == prior_gif_bytes
    assert data_snap.read_text(encoding="utf-8") == prior_snap
    assert dist_snap.read_text(encoding="utf-8") == prior_snap


def test_graphql_failure_retains_public_visual_and_preserves_snapshot(tmp_path, monkeypatch, capsys):
    """
    When GraphQL fails (or no token is present), valid public HTML still renders the GIF
    with commit_tracking_available=False and snapshots are NOT advanced.
    """
    import doggo

    html, _ = _build_full_calendar_fixtures(web_overrides={"2026-11-01": (18, 3)})
    _mock_web_get(monkeypatch, html)

    secret = "ghp_super_secret_token_should_not_leak"

    def fail_gql(username, token):
        raise RuntimeError(f"GraphQL down for Bearer {token}")

    monkeypatch.setattr("src.fetcher.fetch_contributions_graphql", fail_gql)
    res = fetch_contributions(username="SamSurve", token=secret, allow_synthetic=False)
    out_log = capsys.readouterr().out
    assert secret not in out_log
    assert res.commit_tracking_available is False
    assert res.total_contributions == 18
    assert all(item["commit_count"] is None for item in res.grid_days.values())

    # End-to-end doggo.main(): GIF renders, prior snapshot stays untouched
    out_gif = tmp_path / "dist" / "doggo.gif"
    data_snap = tmp_path / "data" / "snap.json"
    dist_snap = tmp_path / "dist" / "snap.json"
    out_gif.parent.mkdir(parents=True, exist_ok=True)
    data_snap.parent.mkdir(parents=True, exist_ok=True)
    prior_snap = json.dumps({"daily_counts": {"2026-10-29": 24}, "daily_commit_counts": {"2026-10-29": 1}})
    data_snap.write_text(prior_snap, encoding="utf-8")
    dist_snap.write_text(prior_snap, encoding="utf-8")

    monkeypatch.setattr(doggo, "OUTPUT_PATH", str(out_gif))
    monkeypatch.setenv("SNAPSHOT_PATH", str(data_snap))
    monkeypatch.setenv("DIST_SNAPSHOT_PATH", str(dist_snap))
    monkeypatch.setattr(doggo, "TOKEN", None)
    monkeypatch.delenv("DOGGO_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)

    rc = doggo.main()
    assert rc == 0
    assert out_gif.is_file() and out_gif.stat().st_size > 0
    assert data_snap.read_text(encoding="utf-8") == prior_snap
    assert dist_snap.read_text(encoding="utf-8") == prior_snap

    # Also verify GraphQL failure inside doggo.main() with a token preserves snapshot
    monkeypatch.setattr(doggo, "TOKEN", secret)
    rc2 = doggo.main()
    assert rc2 == 0
    assert data_snap.read_text(encoding="utf-8") == prior_snap
    assert dist_snap.read_text(encoding="utf-8") == prior_snap


def test_graphql_date_set_mismatch_disables_commit_tracking(monkeypatch):
    """
    If GraphQL calendar dates do not match the public calendar's 371 dates,
    commit tracking must be disabled while retaining public visual data.
    """
    html, _ = _build_full_calendar_fixtures(
        start=date(2025, 11, 30), web_overrides={"2026-11-01": (18, 3)}
    )
    # Shift GraphQL date window by 1 week -> date-set mismatch
    _, g_res_shifted = _build_full_calendar_fixtures(
        start=date(2025, 12, 7), graphql_overrides={"2026-11-01": (18, 3)}, commit_overrides={"2026-11-01": 16}
    )
    _mock_web_get(monkeypatch, html)
    monkeypatch.setattr("src.fetcher.fetch_contributions_graphql", lambda username, token: g_res_shifted)

    res = fetch_contributions(username="SamSurve", token="fake_token", allow_synthetic=False)
    assert res.commit_tracking_available is False
    assert res.total_contributions == 18
    assert all(item["commit_count"] is None for item in res.grid_days.values())


def test_no_false_new_commit_alerts_when_visual_counts_shift_to_public_profile(tmp_path, monkeypatch):
    """
    Switching visual daily_counts from GraphQL to public HTML (e.g. Aug 24-25, Sep 21-22,
    Nov 1-2 non-commit shifts) must NOT trigger false new-commit alerts when daily_commit_counts
    is unchanged, and must advance snapshot only when commit_tracking_available is True.
    """
    import doggo

    prev_snapshot = {
        "username": "SamSurve",
        "total_contributions": 40,
        "total_commits": 35,
        "daily_counts": {
            "2026-08-25": 1,
            "2026-09-21": 3,
            "2026-09-22": 3,
            "2026-11-01": 17,
            "2026-11-02": 16,
        },
        "daily_commit_counts": {
            "2026-09-21": 3,
            "2026-09-22": 2,
            "2026-11-01": 16,
            "2026-11-02": 14,
        },
    }
    html, g_res = _build_full_calendar_fixtures(
        web_overrides={
            "2026-08-24": (1, 1),
            "2026-09-21": (4, 1),
            "2026-09-22": (2, 1),
            "2026-11-01": (18, 3),
            "2026-11-02": (15, 3),
        },
        graphql_overrides={
            "2026-08-25": (1, 1),
            "2026-09-21": (3, 1),
            "2026-09-22": (3, 1),
            "2026-11-01": (17, 3),
            "2026-11-02": (16, 3),
        },
        commit_overrides={
            "2026-09-21": 3,
            "2026-09-22": 2,
            "2026-11-01": 16,
            "2026-11-02": 14,
        },
    )
    _mock_web_get(monkeypatch, html)
    monkeypatch.setattr("src.fetcher.fetch_contributions_graphql", lambda username, token: g_res)

    merged = fetch_contributions(username="SamSurve", token="fake_token", allow_synthetic=False)
    detected = detect_new_contributions(merged.grid_days, prev_snapshot, commit_tracking_available=True)
    assert detected == []
    assert not any(v.get("is_new") for v in merged.grid_days.values())

    # End-to-end snapshot advancement writes public daily_counts and GraphQL daily_commit_counts
    out_gif = tmp_path / "dist" / "doggo.gif"
    data_snap = tmp_path / "data" / "snap.json"
    dist_snap = tmp_path / "dist" / "snap.json"
    out_gif.parent.mkdir(parents=True, exist_ok=True)
    data_snap.parent.mkdir(parents=True, exist_ok=True)
    data_snap.write_text(json.dumps(prev_snapshot), encoding="utf-8")
    dist_snap.write_text(json.dumps(prev_snapshot), encoding="utf-8")

    monkeypatch.setattr(doggo, "OUTPUT_PATH", str(out_gif))
    monkeypatch.setenv("SNAPSHOT_PATH", str(data_snap))
    monkeypatch.setenv("DIST_SNAPSHOT_PATH", str(dist_snap))
    monkeypatch.setattr(doggo, "TOKEN", "fake_token")

    rc = doggo.main()
    assert rc == 0
    saved = json.loads(data_snap.read_text(encoding="utf-8"))
    assert saved["daily_counts"] == {
        "2026-08-24": 1,
        "2026-09-21": 4,
        "2026-09-22": 2,
        "2026-11-01": 18,
        "2026-11-02": 15,
    }
    assert saved["daily_commit_counts"] == prev_snapshot["daily_commit_counts"]
