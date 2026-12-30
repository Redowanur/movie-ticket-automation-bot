"""Small, typed views over the JSON returned by the Kichole gateway."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def _localized(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return str(value.get("en") or value.get("bn") or "")
    return ""


@dataclass(frozen=True)
class Movie:
    id: str
    slug: str
    title: str
    is_now_showing: bool
    is_upcoming: bool
    local_release_date: str
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> "Movie":
        return cls(
            id=str(data.get("id", "")),
            slug=str(data.get("slug", "")),
            title=_localized(data.get("title")),
            is_now_showing=bool(data.get("isNowShowing")),
            is_upcoming=bool(data.get("isUpcoming")),
            local_release_date=str(data.get("localReleaseDate") or ""),
            raw=data,
        )


@dataclass(frozen=True)
class Show:
    id: str
    movie_id: str
    venue_id: str
    hall_id: str
    seat_map_id: str
    date: str
    time: str
    format: str
    language: str
    status: str
    total_seats: int
    available_seats: int
    pricing: tuple[tuple[str, int], ...]

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> "Show":
        pricing = tuple(
            (str(p.get("category", "")), int(p.get("price", 0) or 0))
            for p in data.get("pricing", []) or []
        )
        return cls(
            id=str(data.get("id", "")),
            movie_id=str(data.get("movieId", "")),
            venue_id=str(data.get("venueId", "")),
            hall_id=str(data.get("hallId", "")),
            seat_map_id=str(data.get("seatMapId", "")),
            date=str(data.get("date", "")),
            time=str(data.get("time", "")),
            format=str(data.get("format", "")),
            language=str(data.get("language", "en")),
            status=str(data.get("status", "")),
            total_seats=int(data.get("totalSeats", 0) or 0),
            available_seats=int(data.get("availableSeats", 0) or 0),
            pricing=pricing,
        )

    @property
    def is_sellable(self) -> bool:
        return self.status.lower() in {"selling", "onsale", "open", "available"}


@dataclass(frozen=True)
class Venue:
    id: str
    name: str
    slug: str
    short_code: str
    city: str

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> "Venue":
        return cls(
            id=str(data.get("id", "")),
            name=_localized(data.get("name")),
            slug=str(data.get("slug", "")),
            short_code=str(data.get("shortCode", "")),
            city=str(data.get("cityName", "")),
        )


@dataclass(frozen=True)
class Seat:
    id: str
    row: str
    column: int
    label: str
    category: str
    status: str
    width: int = 1
    online_locked: bool = False

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> "Seat":
        return cls(
            id=str(data.get("seatId", "")),
            row=str(data.get("row", "")),
            column=int(data.get("column", 0) or 0),
            label=str(data.get("label", "")),
            category=str(data.get("category", "regular") or "regular").lower(),
            status=str(data.get("status", "blocked") or "blocked").lower(),
            width=int(data.get("width", 1) or 1),
            online_locked=bool(data.get("onlineLocked")),
        )

    @property
    def available(self) -> bool:
        return self.status == "available" and not self.online_locked


@dataclass(frozen=True)
class Availability:
    show_id: str
    seats: tuple[Seat, ...]
    online_sales_open: bool
    sales_window_open: bool
    sales_open_at_utc: str | None
    orientation: dict[str, Any]
    aisle_layout: dict[str, Any]
    section_bands: tuple[dict[str, Any], ...]

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> "Availability":
        return cls(
            show_id=str(data.get("showId", "")),
            seats=tuple(Seat.from_api(s) for s in data.get("seats", []) or []),
            online_sales_open=bool(data.get("onlineSalesOpen", True)),
            sales_window_open=bool(data.get("salesWindowOpen", True)),
            sales_open_at_utc=data.get("salesOpenAtUtc"),
            orientation=dict(data.get("orientation") or {}),
            aisle_layout=dict(data.get("aisleLayout") or {}),
            section_bands=tuple(data.get("sectionBands") or []),
        )

    @property
    def available_seats(self) -> tuple[Seat, ...]:
        return tuple(seat for seat in self.seats if seat.available)
