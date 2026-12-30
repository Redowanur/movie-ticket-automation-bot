"""Optimal-seat selection.

The algorithm prefers:
  1. a comfortable row position (~62% from the screen by default),
  2. centre-of-hall columns,
  3. the user's category preference,
  4. physically adjacent seats (no aisle gap between the chosen seats).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from app.config import Config
from app.models import Availability, Seat


@dataclass(frozen=True)
class SeatChoice:
    seats: tuple[Seat, ...]
    score: float
    row: str
    labels: str
    category: str

    @property
    def seat_ids(self) -> list[str]:
        return [seat.id for seat in self.seats]

    @property
    def seat_labels(self) -> list[str]:
        return [seat.label for seat in self.seats]


def _row_order(availability: Availability) -> list[str]:
    """Natural-ish row ordering: A, B, C ... N (AA after N if present)."""
    rows = sorted({seat.row for seat in availability.seats if seat.row}, key=lambda r: (len(r), r))
    return rows


def _category_rank(category: str, order: Iterable[str]) -> int:
    order = list(order)
    try:
        return order.index(category)
    except ValueError:
        return len(order)


def choose_seats(
    availability: Availability,
    config: Config,
    *,
    count: int | None = None,
    limit: int = 5,
) -> list[SeatChoice]:
    count = count or config.ticket_count
    available = availability.available_seats
    if not available or count < 1:
        return []

    rows = _row_order(availability)
    row_index = {row: idx for idx, row in enumerate(rows)}
    row_count = max(1, len(rows) - 1)

    columns = [seat.column for seat in availability.seats if seat.column > 0]
    col_min, col_max = (min(columns), max(columns)) if columns else (1, 1)
    col_span = max(1, col_max - col_min)

    order = config.category_order
    max_rank = max(1, len(order))
    by_row: dict[str, list[Seat]] = {}
    for seat in available:
        by_row.setdefault(seat.row, []).append(seat)
    for seat_list in by_row.values():
        seat_list.sort(key=lambda s: s.column)

    def build(strict: bool) -> list[SeatChoice]:
        return _score_groups(by_row, row_index, row_count, col_min, col_span, order, max_rank, config, count, strict)

    # Adjacent seats (no aisle/gap between them) are a hard requirement; only
    # fall back to split groups if no contiguous block of `count` exists.
    choices = build(strict=True) or build(strict=False)
    choices.sort(key=lambda c: (-c.score, -len(c.seats), c.labels))
    return choices[:limit]


def _score_groups(by_row, row_index, row_count, col_min, col_span, order, max_rank, config, count, strict):
    choices: list[SeatChoice] = []
    for row, seat_list in by_row.items():
        row_norm = row_index.get(row, 0) / row_count
        row_fit = max(0.0, 1.0 - abs(row_norm - config.row_target) / 0.55)
        for start in range(0, len(seat_list) - count + 1):
            group = seat_list[start : start + count]
            if strict and any(r.column - l.column != 1 for l, r in zip(group, group[1:])):
                continue
            gap_penalty = 0.0
            for left, right in zip(group, group[1:]):
                gap = right.column - left.column
                if gap > 1:
                    gap_penalty += 0.12 * (gap - 1)
                if gap < 1:
                    gap_penalty += 0.5  # overlapping / duplicate column

            scores: list[float] = []
            for seat in group:
                col_norm = (seat.column - col_min) / col_span
                col_fit = max(0.0, 1.0 - abs(col_norm - config.column_target) / 0.5)
                cat_fit = 1.0 - (_category_rank(seat.category, order) / max_rank)
                width_penalty = 0.08 * (seat.width - 1) if seat.width > 1 else 0.0
                scores.append(
                    0.40 * row_fit + 0.42 * col_fit + 0.18 * cat_fit - width_penalty
                )

            same_category = len({seat.category for seat in group}) == 1
            score = sum(scores) / len(scores) + (0.05 if same_category else 0.0) - gap_penalty
            choices.append(
                SeatChoice(
                    seats=tuple(group),
                    score=round(score, 4),
                    row=row,
                    labels=", ".join(seat.label for seat in group),
                    category=group[0].category,
                )
            )

    return choices


def price_of(choice: SeatChoice, show_pricing: Iterable[tuple[str, int]]) -> int | None:
    for category, price in show_pricing:
        if category == choice.category:
            return price
    return None
