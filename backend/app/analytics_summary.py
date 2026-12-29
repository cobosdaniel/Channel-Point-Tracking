"""One private analytics report for a local date range or a whole broadcast."""
from datetime import date, timedelta, timezone
from statistics import median
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

import analytics_queries
from db import get_connection
import history_queries
from redemption_history import HistoryFilter, history_zone, utc_bounds


CalendarDate = Annotated[date, BeforeValidator(HistoryFilter.calendar_date)]


class AnalyticsFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period: Literal["all", "today", "7d", "30d", "90d", "custom", "session"] = "30d"
    browser_timezone: str | None = Field(default=None, max_length=128)
    session_id: int | None = Field(default=None, gt=0, le=2147483647)
    from_date: CalendarDate | None = None
    to_date: CalendarDate | None = None

    @model_validator(mode="after")
    def validate_range(self):
        if (self.period == "session") != (self.session_id is not None):
            raise ValueError("Supply a session ID only for a stream report.")
        if self.period == "custom":
            if not self.from_date or not self.to_date or self.from_date > self.to_date:
                raise ValueError("Supply a valid start and end date in order.")
        elif self.from_date or self.to_date:
            raise ValueError("Only custom reports accept dates.")
        return self

    def dates(self, today: date) -> tuple[date | None, date | None]:
        if self.period == "custom":
            return self.from_date, self.to_date
        if self.period in ("session", "all"):
            return None, None
        days = {"today": 1, "7d": 7, "30d": 30, "90d": 90}[self.period]
        return today - timedelta(days=days - 1), today


def _stream(row):
    return {
        **row,
        "started_at": row["started_at"].isoformat() + "Z",
        "ended_at": row["ended_at"].isoformat() + "Z" if row["ended_at"] else None,
    }


def _recap(completed):
    if not completed:
        return None
    sample = completed[1:6]
    return {
        "stream": _stream(completed[0]),
        "sample_size": len(sample),
        "median_events": median(row["total_events"] for row in sample) if sample else None,
        "median_unique_viewers": median(row["unique_viewers"] for row in sample) if sample else None,
    }


def latest(channel: str) -> dict | None:
    """Live or most recent stream for Overview, without the full analytics report."""
    with get_connection() as conn, conn.cursor(dictionary=True) as cur:
        row = analytics_queries.latest(cur, channel)
    return _stream(row) if row else None


def summary(channel: str, filters: AnalyticsFilter) -> dict:
    with get_connection() as conn, conn.cursor(dictionary=True) as cur:
        context = history_queries.context(cur, channel)
        snapshot = context["now"]
        zone, source = history_zone(context["timezone"], filters.browser_timezone)
        today = snapshot.replace(tzinfo=timezone.utc).astimezone(zone).date()
        first, last = filters.dates(today)
        options = history_queries.options(cur, channel)
        live_id = next((s["session_id"] for s in options["sessions"] if s.get("live")), None)
        if filters.session_id and not any(s["session_id"] == filters.session_id for s in options["sessions"]):
            raise HTTPException(status_code=422, detail="Choose a recorded stream.")

        start = end = previous = None
        if first and last:
            start, end = utc_bounds(first, last, zone)
            # Shift calendar days before converting to UTC, including across DST.
            # Extremely early custom ranges can precede MySQL's DATETIME limits.
            span = last - first + timedelta(days=1)
            if first - date(1001, 1, 1) >= span:
                prior_start, prior_end = utc_bounds(first - span, last - span, zone)
                previous = analytics_queries.metrics(
                    cur, channel, start=prior_start, end=prior_end, session_id=None, snapshot=snapshot, live_id=live_id,
                )

        report = analytics_queries.breakdown(
            cur, channel, start=start, end=end, session_id=filters.session_id, snapshot=snapshot, live_id=live_id,
        )
        audience = analytics_queries.audience_and_spend(
            cur, channel, report, start=start, end=end, session_id=filters.session_id, snapshot=snapshot, live_id=live_id,
        )
        completed = analytics_queries.completed(cur, channel, snapshot)

    rewards = {r["reward_id"]: r for r in options["rewards"]}
    return {
        "timezone": zone.key, "timezone_source": source,
        "snapshot": snapshot.isoformat(timespec="microseconds") + "Z",
        "from_date": first.isoformat() if first else None,
        "to_date": last.isoformat() if last else None,
        "sessions": [_stream(session) for session in options["sessions"]],
        "summary": report["summary"], "previous": previous,
        "streams": [_stream({**row, "live": row["session_id"] == live_id}) for row in report["streams"]],
        "rewards": [{**rewards[row["reward_id"]], **row} for row in report["rewards"]],
        "community": report["community"],
        **audience,
        "recap": _recap(completed),
    }
