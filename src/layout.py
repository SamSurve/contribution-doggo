"""
Centralized layout geometry and coordinate helpers for Contribution Doggo.

All grid, canvas, and sprite-scale constants live here so planner, renderer,
and tests stay strictly synchronized.
"""
from __future__ import annotations

from typing import Tuple

from src.corgi import SPRITE_H, SPRITE_W

# Grid dimensions (53 weeks x 7 days, 18px cells with 4px gap)
CELL = 18
GAP = 4
STEP = CELL + GAP
WEEKS = 53
DAYS = 7
GRID_W = WEEKS * STEP - GAP       # 1162 px
GRID_H = DAYS * STEP - GAP        # 150 px

# Canvas & card geometry
CARD_MARGIN = 12
GUTTER_LEFT = 36
GX = 76                           # leaves 36..62 for weekday labels + 14px gap
GY = 118                          # leaves header + month labels above row 0
W = 1280                          # GX(76) + GRID_W(1162) + 42px right margin
H = 340                           # GY(118) + GRID_H(150) + 72px footer area

# Sprite upscale (exact 2x integer nearest-neighbour scaling of 32x22 corgi sprite)
SCALE = 2.0
SPR_W = round(SPRITE_W * SCALE)   # 64 px
SPR_H = round(SPRITE_H * SCALE)   # 44 px


def cell_origin(col: int, row: int) -> Tuple[int, int]:
    """Top-left pixel coordinates of contribution square (col, row)."""
    return GX + col * STEP, GY + row * STEP


def corgi_cell_pos(col: float, row: float) -> Tuple[int, int]:
    """Planner-space (x, y) aligning Doggo's center with col and feet with row baseline."""
    return (
        int(GX + col * STEP + CELL // 2 - 16),
        int(GY + row * STEP + CELL - 20),
    )


def corgi_sniff_pos(col: int, row: int, facing_left: bool) -> Tuple[int, int]:
    """Planner-space (x, y) placing Doggo facing cell (col, row)."""
    x0, y0 = cell_origin(col, row)
    x = x0 + CELL + 2 if facing_left else x0 - 26
    return x, y0 + CELL - 20
