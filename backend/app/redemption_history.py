"""Private redemption history filters. MySQL stores UTC-naive DATETIME values."""
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from db import get_connection
import history_queries


ViewerText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
PAGE_SIZE = 50


class HistoryFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    view: Literal["viewers", "redemptions", "names"] = "viewers"
    viewer: ViewerText | None = None
    viewer_id: Identifier | None = None
    reward_id: Identifier | None = None
    period: Literal["all", "today", "custom", "session"] = "all"
    session_id: int | None = Field(default=None, gt=0, le=2147483647)
    from_date: date | None = None
    to_date: date | None = None
    browser_timezone: str | None = Field(default=None, max_length=128)
    offset: int = Field(default=0, ge=0, le=2147483647)
    snapshot: AwareDatetime | None = None

    @field_validator("from_date", "to_date", mode="before")
    @classmethod
    def calendar_date(cls, value):
        # Pydantic also accepts Unix timestamps as dates. Require calendar dates
        # and leave room at MySQL's limits for local-to-UTC conversion.
        if value is not None:
            if not isinstance(value, str) or len(value) != 10:
                raise ValueError("Use YYYY-MM-DD dates.")
            day = date.fromisoformat(value)
            if day.isoformat() != value or not 1001 <= day.year <= 9998:
                raise ValueError("Use YYYY-MM-DD dates between years 1001 and 9998.")
        return value

    @field_validator("snapshot", mode="before")
    @classmethod
    def utc_snapshot(cls, value):
        if value is not None and (not isinstance(value, str) or not value.endswith("Z")):
            raise ValueError("Use the UTC snapshot returned by history.")
        return value

    @model_validator(mode="after")
    def check_filters(self):
        if self.viewer and self.viewer_id:
            raise ValueError("Choose a viewer ID or a name search.")
        if (self.period == "session") != (self.session_id is not None):
            raise ValueError("Supply a session ID only for a stream search.")
        if self.period == "custom":
            if not self.from_date or not self.to_date or self.from_date > self.to_date:
                raise ValueError("Supply a valid start and end date in order.")
        elif self.from_date or self.to_date:
            raise ValueError("Only custom searches accept dates.")
        if self.snapshot and self.snapshot.year < 1001:
            raise ValueError("Invalid history snapshot.")
        return self


def history_zone(saved: str | None, browser: str | None) -> tuple[ZoneInfo, str]:
    for name, source in ((saved, "channel"), (browser, "browser")):
        if name:
            try:
                return ZoneInfo(name), source
            except (ZoneInfoNotFoundError, ValueError, OSError):
                continue
    return ZoneInfo("UTC"), "utc"


def utc_bounds(first: date, last: date, zone: ZoneInfo) -> tuple[datetime, datetime]:
    # Convert both local midnights independently to allow for 23- and 25-hour days.
    def midnight(day: date) -> datetime:
        local = datetime.combine(day, time.min, tzinfo=zone)
        return local.astimezone(timezone.utc).replace(tzinfo=None)

    return midnight(first), midnight(last + timedelta(days=1))


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="microseconds") + "Z"


def search(channel: str, filters: HistoryFilter) -> dict:
    with get_connection() as conn, conn.cursor(dictionary=True) as cur:
        context = history_queries.context(cur, channel)
        zone, source = history_zone(context["timezone"], filters.browser_timezone)
        snapshot = filters.snapshot.replace(tzinfo=None) if filters.snapshot else context["now"]
        if snapshot > context["now"]:
            raise HTTPException(status_code=422, detail="Invalid history snapshot.")

        start = end = None
        if filters.period == "today":
            today = snapshot.replace(tzinfo=timezone.utc).astimezone(zone).date()
            start, end = utc_bounds(today, today, zone)
        elif filters.period == "custom":
            start, end = utc_bounds(filters.from_date, filters.to_date, zone)

        offset = 0 if filters.view == "names" else filters.offset
        result = history_queries.search(
            cur, channel, snapshot=snapshot, viewer=filters.viewer, viewer_id=filters.viewer_id,
            reward_id=filters.reward_id, session_id=filters.session_id, start=start, end=end,
            view=filters.view, offset=offset, limit=PAGE_SIZE,
        )
    if filters.view != "names":
        field = "redeemed_at" if filters.view == "redemptions" else "last_redeemed_at"
        for row in result["rows"]:
            row[field] = _iso(row[field])
    return {
        **result, "limit": PAGE_SIZE, "offset": offset, "snapshot": _iso(snapshot),
        "timezone": zone.key, "timezone_source": source,
    }


def options(channel: str, browser_timezone: str | None) -> dict:
    with get_connection() as conn, conn.cursor(dictionary=True) as cur:
        context = history_queries.context(cur, channel)
        zone, source = history_zone(context["timezone"], browser_timezone)
        result = history_queries.options(cur, channel)
    for session in result["sessions"]:
        session["started_at"] = _iso(session["started_at"])
        if session["ended_at"] is not None:
            session["ended_at"] = _iso(session["ended_at"])
    return {**result, "timezone": zone.key, "timezone_source": source}


def viewers(channel: str, q: str) -> list:
    with get_connection() as conn, conn.cursor(dictionary=True) as cur:
        return history_queries.viewers(cur, channel, q)
