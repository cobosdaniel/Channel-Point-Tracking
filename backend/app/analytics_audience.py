"""Minute-aligned audience exposure and historical redemption prices.

A stored sample describes only its UTC minute. Missing minutes, reconnect
gaps and uncertainty about a stream end never get filled with the last value.
"""
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass
class Spend:
    points: int = 0
    priced: int = 0

    def add(self, row):
        self.points += int(row["points"] or 0)
        self.priced += row["priced"]

    def result(self, count):
        return {"known_points": self.points if self.priced else None,
                "priced_events": self.priced, "unknown_events": count - self.priced}


def spend_report(cur, report, events, args):
    # Only the price captured on the original event is evidence of spend.
    # Keep all selected events for the overall and reward totals, including
    # those without a valid session. Never expose a foreign session ID.
    cur.execute(f"""
        SELECT r.session_id, r.reward_id, SUM(r.reward_cost) AS points, COUNT(*) AS priced
        {events} AND r.reward_cost IS NOT NULL
        GROUP BY r.session_id, r.reward_id
    """, args)
    total = Spend()
    rewards = {r["reward_id"]: Spend() for r in report["rewards"]}
    streams = {s["session_id"]: Spend() for s in report["streams"]}
    for row in cur.fetchall():
        total.add(row)
        rewards[row["reward_id"]].add(row)
        if row["session_id"] in streams:
            streams[row["session_id"]].add(row)

    def rows(field, key, groups):
        return [{key: r[key], **groups[r[key]].result(r["total_events"])} for r in report[field]]

    return {
        **total.result(report["summary"]["total_events"]),
        "rewards": rows("rewards", "reward_id", rewards),
        "streams": rows("streams", "session_id", streams),
    }


@dataclass
class Audience:
    live: float = 0
    observed: float = 0
    viewer_seconds: float = 0
    peak: int | None = None
    events: int = 0

    def add(self, row):
        self.observed += float(row["observed"])
        self.viewer_seconds += float(row["viewer_seconds"])
        self.peak = max(self.peak or 0, row["peak"])
        self.events += int(row["events"])

    def result(self, coverage=True):
        # Aggregate numerators and denominators before dividing. An observed
        # zero contributes exposure time, but cannot by itself establish a rate.
        result = {
            "observed_seconds": self.observed,
            "viewer_hours": self.viewer_seconds / 3600,
            "average_viewers": self.viewer_seconds / self.observed if self.observed else None,
            "peak_viewers": self.peak,
            "observed_events": self.events,
            "events_per_100_viewer_hours": self.events * 360000 / self.viewer_seconds if self.viewer_seconds else None,
        }
        if coverage:
            result.update(live_seconds=self.live, coverage_pct=self.observed * 100 / self.live if self.live else None)
        return result


def _intervals(channel, start, end, session_id, snapshot, live_id):
    # Use closed segments where possible, including earlier known segments of
    # an incomplete session. Extend only the current verified segment to now.
    # Clip overlaps to keep a malformed legacy segment from doubling totals.
    lower = start or datetime(1000, 1, 1)
    upper = min(snapshot, end) if end else snapshot
    params = [lower, upper, upper, upper, channel, upper, lower, live_id]
    session_filter = ""
    if session_id is not None:
        session_filter = " AND s.id = %s"
        params.append(session_id)
    return f"""
        WITH bounds AS (
            SELECT s.id AS sid,
                   CAST(GREATEST(s.started_at, COALESCE(seg.started_at, s.started_at), %s) AS DATETIME(6)) AS begins,
                   CAST(LEAST(COALESCE(s.ended_at, %s), COALESCE(seg.ended_at, %s), %s) AS DATETIME(6)) AS ends
            FROM stream_sessions s LEFT JOIN stream_segments seg ON seg.session_id = s.id
            WHERE s.twitch_user_id = %s AND s.started_at < %s
              AND (s.ended_at IS NULL OR s.ended_at > %s)
              AND (s.ended_at IS NOT NULL OR seg.ended_at IS NOT NULL
                   OR (s.id = %s AND s.accounting_uncertain = 0))
              {session_filter}
        ), clipped AS (
            SELECT sid, begins, ends, MAX(ends) OVER (
                PARTITION BY sid ORDER BY begins, ends
                ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
            ) AS prior_end
            FROM bounds WHERE begins < ends
        ), valid AS (
            SELECT sid, GREATEST(begins, COALESCE(prior_end, begins)) AS begins, ends
            FROM clipped WHERE prior_end IS NULL OR prior_end < ends
        )
    """, params


def _observations(cur, intervals, params, events, args):
    # Collapse redemptions per minute before joining samples. Both sides use
    # exactly the same clipped live intervals. No viewer-minute is multiplied by
    # a popular reward or extended into an unsampled part of the stream.
    cur.execute(f"""
        {intervals}, actions AS (
            SELECT r.session_id AS sid,
                   r.redeemed_at - INTERVAL (SECOND(r.redeemed_at) * 1000000
                                             + MICROSECOND(r.redeemed_at)) MICROSECOND AS tick,
                   COUNT(*) AS event_count
            {events}
              AND EXISTS (SELECT 1 FROM valid v WHERE v.sid = r.session_id
                          AND r.redeemed_at >= v.begins AND r.redeemed_at < v.ends)
            GROUP BY sid, tick
        ), minutes AS (
            SELECT m.session_id AS sid, m.sampled_at AS tick, m.viewer_count, m.game_id, m.game_name,
                   SUM(TIMESTAMPDIFF(MICROSECOND,
                       GREATEST(v.begins, m.sampled_at),
                       LEAST(v.ends, m.sampled_at + INTERVAL 1 MINUTE))) * 0.000001 AS duration
            FROM valid v JOIN stream_samples m ON m.session_id = v.sid
                AND m.sampled_at > v.begins - INTERVAL 1 MINUTE AND m.sampled_at < v.ends
            GROUP BY m.session_id, m.sampled_at, m.viewer_count, m.game_id, m.game_name
        )
        SELECT m.sid, m.tick - INTERVAL MOD(MINUTE(m.tick), 15) MINUTE AS bucket,
               m.game_id, m.game_name, MAX(m.tick) AS last_seen,
               SUM(m.duration) AS observed, SUM(m.duration * m.viewer_count) AS viewer_seconds,
               MAX(m.viewer_count) AS peak, SUM(COALESCE(a.event_count, 0)) AS events
        FROM minutes m LEFT JOIN actions a ON a.sid = m.sid AND a.tick = m.tick
        GROUP BY m.sid, bucket, m.game_id, m.game_name
        ORDER BY last_seen, m.sid
    """, params + args)
    return cur.fetchall()


@dataclass
class Bucket:
    start: datetime
    end: datetime
    audience: Audience


def _timeline(intervals, streams, observations):
    # Build chart rows from known live time, not from observations. That keeps
    # empty buckets visible without generating points for entirely offline gaps.
    trend = {}
    sampled = defaultdict(list)
    for row in observations:
        sampled[row["sid"]].append(row["bucket"])
    for ticks in sampled.values():
        ticks.sort()
    for interval in intervals:
        sid = interval["sid"]
        if sid not in streams:
            continue
        start, end = interval["begins"], interval["ends"]
        streams[sid].live += (end - start).total_seconds()
        ticks = sampled[sid]
        while start < end:
            tick = start.replace(minute=start.minute // 15 * 15, second=0, microsecond=0)
            # A malformed historical end can be years too late. Collapse long
            # blank runs without losing live duration or any observed bucket.
            index = bisect_left(ticks, tick)
            next_sample = ticks[index] if index < len(ticks) else end
            gap_end = min(next_sample, end)
            stop = gap_end if gap_end - start > timedelta(days=7) else min(tick + timedelta(minutes=15), end)
            bucket = trend.setdefault((sid, tick), Bucket(start, stop, Audience()))
            bucket.end = stop
            bucket.audience.live += (stop - start).total_seconds()
            start = stop
    return trend


def audience_report(cur, channel, report, events, args, start, end, session_id, snapshot, live_id):
    streams = {s["session_id"]: Audience() for s in report["streams"]}
    total = Audience()
    categories = {}
    names = {}
    trend = {}
    if streams:
        intervals, params = _intervals(channel, start, end, session_id, snapshot, live_id)
        cur.execute(intervals + " SELECT * FROM valid ORDER BY begins, sid", params)
        ranges = cur.fetchall()
        observations = _observations(cur, intervals, params, events, args) if ranges else []
        trend = _timeline(ranges, streams, observations)
        total.live = sum(stream.live for stream in streams.values())
        for row in observations:
            sid = row["sid"]
            if sid not in streams:
                continue
            game = row["game_id"] or None
            if game and row["game_name"]:
                names[game] = row["game_name"]
            categories.setdefault(game, Audience()).add(row)
            streams[sid].add(row)
            trend[sid, row["bucket"]].audience.add(row)
            total.add(row)

    return {
        **total.result(),
        "unobserved_events": report["summary"]["total_events"] - total.events,
        "uncertain_streams": sum(1 for s in report["streams"] if s["ended_at"] is None and s["session_id"] != live_id),
        "streams": [{"session_id": sid, **data.result()} for sid, data in streams.items()],
        "categories": [
            {"game_id": game, "game_name": names.get(game), **data.result(coverage=False)}
            for game, data in sorted(categories.items(), key=lambda item: (-item[1].observed, item[0] or ""))
        ],
        "trend": [
            {"session_id": sid, "started_at": bucket.start.isoformat() + "Z",
             "ended_at": bucket.end.isoformat() + "Z", **bucket.audience.result()}
            for (sid, _), bucket in sorted(trend.items(), key=lambda item: (item[1].start, item[0][0]))
        ],
    }
