#!/usr/bin/env python3
"""
Read-only, warn-only GitHub contribution graph parity audit (M2).

Compares two independent sources by actual calendar date:
  A. Authenticated GitHub GraphQL contribution calendar (fetch_contributions_graphql)
  B. Public GitHub contribution page (fetch_contributions_web)

Never uses the generic fallback dispatcher, never substitutes sources,
never modifies GIF/snapshots/planner/commit state, and always exits 0.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Ensure UTF-8 output encoding on Windows consoles
if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

# Ensure repo root is importable when invoked directly as `python scripts/audit_contribution_parity.py`
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.fetcher import fetch_contributions_graphql, fetch_contributions_web

MAX_DISCREPANCIES = 25


def _sanitize_error(exc: Exception, token: Optional[str] = None) -> str:
    """Return a concise error string without exposing tokens or full payloads."""
    msg = str(exc)
    if token:
        msg = msg.replace(token, "[REDACTED]")
    msg = re.sub(r"Bearer\s+\S+", "Bearer [REDACTED]", msg, flags=re.IGNORECASE)
    if len(msg) > 200:
        msg = msg[:200] + "..."
    return msg


def _index_by_date(grid_days: Dict[Tuple[int, int], Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Index calendar cells by ISO date string regardless of dictionary key position."""
    indexed: Dict[str, Dict[str, Any]] = {}
    for (key_col, key_row), item in grid_days.items():
        if not item or "date" not in item:
            continue
        dt_s = str(item["date"])
        indexed[dt_s] = {
            "date": dt_s,
            "col": int(key_col),
            "row": int(key_row),
            "level": int(item.get("level", 0)),
            "count": int(item.get("count", 0)),
            "count_verified": bool(item.get("count_verified", False)),
        }
    return indexed


def compare_calendars(
    graphql_grid: Dict[Tuple[int, int], Dict[str, Any]],
    public_grid: Dict[Tuple[int, int], Dict[str, Any]],
    max_discrepancies: int = MAX_DISCREPANCIES,
) -> Dict[str, Any]:
    """
    Compare GraphQL and public calendar dictionaries by actual date.

    Checks missing/extra dates, week-column & weekday-row mapping, contribution
    colour levels, and verified tooltip counts (excluding unverified fallbacks).
    """
    g_by_date = _index_by_date(graphql_grid)
    p_by_date = _index_by_date(public_grid)

    all_dates = sorted(set(g_by_date) | set(p_by_date))
    missing_dates: List[str] = []
    extra_dates: List[str] = []
    position_mismatches = 0
    level_mismatches = 0
    verified_count_mismatches = 0
    unverified_public_counts = 0
    total_discrepancies = 0
    discrepancies: List[Dict[str, Any]] = []

    def record(entry: Dict[str, Any]) -> None:
        nonlocal total_discrepancies
        total_discrepancies += 1
        if len(discrepancies) < max_discrepancies:
            discrepancies.append(entry)

    for dt_s in all_dates:
        g_item = g_by_date.get(dt_s)
        p_item = p_by_date.get(dt_s)

        if g_item is not None and p_item is None:
            missing_dates.append(dt_s)
            record({
                "date": dt_s,
                "kind": "missing_in_public",
                "graphql": f"col={g_item['col']}, row={g_item['row']}, level={g_item['level']}, count={g_item['count']}",
                "public": "<missing>",
            })
            continue

        if g_item is None and p_item is not None:
            extra_dates.append(dt_s)
            record({
                "date": dt_s,
                "kind": "extra_in_public",
                "graphql": "<missing>",
                "public": f"col={p_item['col']}, row={p_item['row']}, level={p_item['level']}, count={p_item['count']}",
            })
            continue

        assert g_item is not None and p_item is not None

        if g_item["col"] != p_item["col"] or g_item["row"] != p_item["row"]:
            position_mismatches += 1
            record({
                "date": dt_s,
                "kind": "position",
                "graphql": f"col={g_item['col']}, row={g_item['row']}",
                "public": f"col={p_item['col']}, row={p_item['row']}",
            })

        if g_item["level"] != p_item["level"]:
            level_mismatches += 1
            record({
                "date": dt_s,
                "kind": "level",
                "graphql": g_item["level"],
                "public": p_item["level"],
            })

        if p_item["count_verified"]:
            if g_item["count"] != p_item["count"]:
                verified_count_mismatches += 1
                record({
                    "date": dt_s,
                    "kind": "verified_count",
                    "graphql": g_item["count"],
                    "public": p_item["count"],
                })
        else:
            unverified_public_counts += 1

    return {
        "graphql_dates": len(g_by_date),
        "public_dates": len(p_by_date),
        "missing_dates": missing_dates,
        "extra_dates": extra_dates,
        "missing_extra_count": len(missing_dates) + len(extra_dates),
        "position_mismatches": position_mismatches,
        "level_mismatches": level_mismatches,
        "verified_count_mismatches": verified_count_mismatches,
        "unverified_public_counts": unverified_public_counts,
        "total_discrepancies": total_discrepancies,
        "discrepancies": discrepancies,
        "max_discrepancies": max_discrepancies,
        "truncated": total_discrepancies > len(discrepancies),
    }


def format_audit_report(report: Dict[str, Any], username: str) -> str:
    """Format a compact, secret-free human-readable parity summary."""
    lines = [
        f"[AUDIT] Contribution parity summary for @{username}:",
        f"- GraphQL dates: {report['graphql_dates']}",
        f"- Public dates: {report['public_dates']}",
        f"- Missing/extra dates: {report['missing_extra_count']}",
        f"- Position mismatches: {report['position_mismatches']}",
        f"- Level mismatches: {report['level_mismatches']}",
        f"- Verified count mismatches: {report['verified_count_mismatches']}",
        f"- Unverified public counts: {report['unverified_public_counts']}",
    ]

    total = report["total_discrepancies"]
    if total == 0:
        lines.append("[AUDIT-OK] Zero discrepancies found between GraphQL and public calendars.")
    else:
        max_shown = report["max_discrepancies"]
        lines.append(
            f"[AUDIT-WARN] Found {total} discrepancy(ies) between GraphQL and public calendars "
            f"(showing up to {max_shown}):"
        )
        for item in report["discrepancies"]:
            lines.append(
                f"  - {item['date']} [{item['kind']}]: "
                f"graphql={item['graphql']} | public={item['public']}"
            )
        if report["truncated"]:
            omitted = total - len(report["discrepancies"])
            lines.append(f"  ... and {omitted} more discrepancy(ies) omitted.")

    return "\n".join(lines)


def run_audit(
    username: str = "SamSurve",
    token: Optional[str] = None,
    max_discrepancies: int = MAX_DISCREPANCIES,
) -> int:
    """
    Execute the read-only, warn-only parity audit and always return exit code 0.
    """
    if not token:
        print(
            "[AUDIT-WARN] GraphQL source unavailable (no DOGGO_TOKEN/GH_TOKEN/GITHUB_TOKEN configured). "
            "Skipping parity comparison."
        )
        return 0

    try:
        graphql_res = fetch_contributions_graphql(username=username, token=token)
    except Exception as exc:
        print(
            f"[AUDIT-WARN] GraphQL source unavailable ({type(exc).__name__}: {_sanitize_error(exc, token)}). "
            "Skipping parity comparison."
        )
        return 0

    try:
        public_res = fetch_contributions_web(username=username)
    except Exception as exc:
        print(
            f"[AUDIT-WARN] Public contribution page unavailable "
            f"({type(exc).__name__}: {_sanitize_error(exc, token)}). "
            "Skipping parity comparison."
        )
        return 0

    try:
        report = compare_calendars(
            graphql_res.grid_days,
            public_res.grid_days,
            max_discrepancies=max_discrepancies,
        )
        print(format_audit_report(report, username=username))
    except Exception as exc:
        print(f"[AUDIT-WARN] Parity comparison failed ({type(exc).__name__}: {_sanitize_error(exc, token)}).")

    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Warn-only parity audit between GitHub GraphQL and public contribution page."
    )
    parser.add_argument(
        "--username",
        default=os.getenv("GITHUB_USERNAME", "SamSurve"),
        help="GitHub username to audit (default: GITHUB_USERNAME env or SamSurve)",
    )
    args = parser.parse_args(argv)
    token = os.getenv("DOGGO_TOKEN") or os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN")
    return run_audit(username=args.username, token=token)


if __name__ == "__main__":
    sys.exit(main())
