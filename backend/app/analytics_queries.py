"""Channel-scoped MySQL aggregates for the private dashboard."""
from analytics_audience import audience_report, spend_report


def _event_scope(channel, start, end, session_id, snapshot):
    # Calendar ranges count by redemption time, including events with no valid
    # stream link. A whole-stream selection must verify both owners instead.
    events = "FROM redemptions r"
    conditions = ["r.twitch_user_id = %s", "r.recorded_at <= %s"]
    args = [channel, snapshot]
    if session_id is not None:
        events += " JOIN stream_sessions owner ON owner.id = r.session_id AND owner.twitch_user_id = r.twitch_user_id"
        conditions.append("r.session_id = %s")
        args.append(session_id)
    elif start is not None:
        conditions.extend(["r.redeemed_at >= %s", "r.redeemed_at < %s"])
        args.extend([start, end])
    return events + " WHERE " + " AND ".join(conditions), args


def audience_and_spend(cur, channel, report, *, start, end, session_id, snapshot, live_id):
    events, args = _event_scope(channel, start, end, session_id, snapshot)
    return {
        "audience": audience_report(cur, channel, report, events, args, start, end, session_id, snapshot, live_id),
        "spend": spend_report(cur, report, events, args),
    }


def _report(cur, channel, *, start, end, session_id, snapshot, details, live_id):
    events, args = _event_scope(channel, start, end, session_id, snapshot)
    sessions = "s.twitch_user_id = %s"
    session_args = [channel]
    if session_id is not None:
        sessions += " AND s.id = %s"
        session_args.append(session_id)
    elif start is not None:
        # Include quiet overlapping streams as well as links whose event time
        # falls outside the recorded broadcast (e.g. a delayed offline notice).
        # An incomplete recording counts on its start date and dates with
        # activity. Only a verified live session extends through the present.
        sessions += """ AND (counts.session_id IS NOT NULL
                         OR (s.started_at < %s AND (s.ended_at > %s OR
                             (s.ended_at IS NULL AND (s.started_at >= %s OR
                                (s.id = %s AND s.accounting_uncertain = 0 AND %s > %s))))))"""
        session_args.extend([end, start, start, live_id, snapshot, start])

    cur.execute(f"""
        SELECT COUNT(*) AS total_events,
               COUNT(DISTINCT NULLIF(r.user_id, '')) AS unique_viewers,
               COUNT(*) - COUNT(NULLIF(r.user_id, '')) AS events_without_viewer_id
        {events}
    """, args)
    summary = cur.fetchone()

    # Restrict events by channel and time before grouping, so a short report
    # doesn't need to visit every redemption in every historical session.
    cur.execute(f"""
        SELECT s.id AS session_id, s.started_at, s.ended_at,
               COALESCE(counts.total_events, 0) AS total_events,
               COALESCE(counts.unique_viewers, 0) AS unique_viewers
        FROM stream_sessions s
        LEFT JOIN (
            SELECT r.session_id, COUNT(*) AS total_events,
                   COUNT(DISTINCT NULLIF(r.user_id, '')) AS unique_viewers
            {events} AND r.session_id IS NOT NULL
            GROUP BY r.session_id
        ) counts ON counts.session_id = s.id
        WHERE {sessions}
        ORDER BY s.started_at DESC, s.id DESC
    """, args + session_args)
    streams = cur.fetchall()
    linked = sum(row["total_events"] for row in streams)
    summary.update(stream_count=len(streams), linked_events=linked,
                   unlinked_events=summary["total_events"] - linked)
    if not details:
        return summary

    # Aggregate twice so a viewer counts at most once per reward. Anonymous
    # redemptions still contribute to volume, never to unique or repeat counts.
    cur.execute(f"""
        SELECT reward_id, CAST(SUM(uses_count) AS UNSIGNED) AS total_events,
               COUNT(viewer) AS unique_viewers,
               COUNT(CASE WHEN uses_count >= 2 THEN viewer END) AS repeat_viewers
        FROM (
            SELECT r.reward_id, NULLIF(r.user_id, '') AS viewer, COUNT(*) AS uses_count
            {events}
            GROUP BY r.reward_id, r.user_id
        ) per_viewer
        GROUP BY reward_id
        ORDER BY total_events DESC, reward_id
    """, args)
    rewards = cur.fetchall()
    # Use exactly the report's channel, snapshot and time filters for every
    # community measure. Only historical lookups intentionally look further back.
    selected = f"""WITH selected AS (
        SELECT r.session_id, r.user_id, r.reward_id, r.redeemed_at {events}
    )"""
    cutoff = streams[0]["started_at"] if session_id is not None and streams else start
    known = summary["unique_viewers"]
    returning = _returning(cur, selected, args, channel, snapshot, cutoff) if known and cutoff else 0
    checkins = _checkins(cur, selected, args, channel, snapshot)
    overlap = _overlap(cur, selected, args) if known and len(rewards) > 1 else []
    activity = _activity(cur, selected, args, channel, snapshot, live_id) if linked else []
    community = {
        "first_time": known - returning, "returning": returning,
        "checkins": checkins, "overlap": overlap, "activity": activity,
        "excluded_from_activity": summary["total_events"] - sum(row["total_events"] for row in activity),
    }
    return {"summary": summary, "streams": streams, "rewards": rewards, "community": community}


def _returning(cur, selected, args, channel, snapshot, cutoff):
    # Distinct people before probing the channel/viewer/time index. A second
    # redemption within the report is not evidence of a previous visit.
    cur.execute(f"""
        {selected}
        SELECT COUNT(*) AS prior_viewers
        FROM (SELECT DISTINCT user_id FROM selected WHERE user_id <> '') people
        WHERE EXISTS (
            SELECT 1 FROM redemptions prior
            WHERE prior.twitch_user_id = %s AND prior.user_id = people.user_id
              AND prior.redeemed_at < %s AND prior.recorded_at <= %s
        )
    """, args + [channel, cutoff, snapshot])
    return cur.fetchone()["prior_viewers"]


def _checkins(cur, selected, args, channel, snapshot):
    cur.execute("SELECT reward_title FROM streak_schedules WHERE twitch_user_id = %s", (channel,))
    config = cur.fetchone()
    if not config or not config["reward_title"]:
        return None
    reward = config["reward_title"]  # The legacy column stores the configured ID.
    # Find each participant's latest selected check-in broadcast. An earlier
    # check-in may be inside or outside this period, but must be on this channel.
    # Aggregate the first visits once instead of searching history per person.
    cur.execute(f"""
        {selected}, visits AS (
            SELECT e.user_id, s.started_at, MAX(e.reward_id <> %s) AS used_other
            FROM selected e JOIN stream_sessions s ON s.id = e.session_id
            WHERE s.twitch_user_id = %s AND e.user_id <> ''
            GROUP BY e.user_id, s.id, s.started_at
            HAVING MAX(e.reward_id = %s) = 1
        ), people AS (
            SELECT user_id, MAX(started_at) AS latest_start, MAX(used_other) AS used_other
            FROM visits GROUP BY user_id
        ), first_visits AS (
            SELECT prior.user_id, MIN(s.started_at) AS first_start
            FROM redemptions prior
            JOIN stream_sessions s ON s.id = prior.session_id AND s.twitch_user_id = prior.twitch_user_id
            WHERE prior.twitch_user_id = %s AND prior.reward_id = %s AND prior.recorded_at <= %s
              AND prior.user_id <> ''
            GROUP BY prior.user_id
        )
        SELECT COUNT(*) AS participants,
               COUNT(CASE WHEN used_other THEN 1 END) AS also_redeemed,
               COUNT(CASE WHEN first_start < latest_start THEN 1 END) AS repeat_participants
        FROM people LEFT JOIN first_visits USING (user_id)
    """, args + [reward, channel, reward, channel, reward, snapshot])
    return {"reward_id": reward, **cur.fetchone()}


def _overlap(cur, selected, args):
    # Deduplicate before the self join to avoid multiplying repeated uses.
    cur.execute(f"""
        {selected}, uses_by_person AS (
            SELECT DISTINCT user_id, reward_id FROM selected WHERE user_id <> ''
        )
        SELECT a.reward_id AS reward_a, b.reward_id AS reward_b, COUNT(*) AS unique_viewers
        FROM uses_by_person a JOIN uses_by_person b
          ON a.user_id = b.user_id AND a.reward_id < b.reward_id
        GROUP BY a.reward_id, b.reward_id
        ORDER BY unique_viewers DESC, reward_a, reward_b LIMIT 10
    """, args)
    return cur.fetchall()


def _activity(cur, selected, args, channel, snapshot, live_id):
    # A legacy stream without segments becomes one uninterrupted interval.
    # Sum prior live seconds before matching events so a partial calendar range
    # still measures elapsed time from the broadcast's original start.
    cur.execute(f"""
        {selected}, intervals AS (
            SELECT s.id AS session_id,
                   GREATEST(s.started_at, COALESCE(seg.started_at, s.started_at)) AS begins,
                   LEAST(COALESCE(s.ended_at, %s), COALESCE(seg.ended_at, %s), %s) AS ends,
                   COALESCE(SUM(TIMESTAMPDIFF(SECOND, seg.started_at, seg.ended_at)) OVER (
                       PARTITION BY s.id ORDER BY seg.started_at
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                   ), 0) AS prior_seconds
            FROM stream_sessions s LEFT JOIN stream_segments seg ON seg.session_id = s.id
            WHERE s.twitch_user_id = %s AND s.id IN (SELECT session_id FROM selected)
              AND (s.ended_at IS NOT NULL OR seg.ended_at IS NOT NULL
                   OR (s.id = %s AND s.accounting_uncertain = 0))
        )
        SELECT ((i.prior_seconds + TIMESTAMPDIFF(SECOND, i.begins, e.redeemed_at)) DIV 900) * 15 AS minute,
               COUNT(*) AS total_events, COUNT(DISTINCT NULLIF(e.user_id, '')) AS unique_viewers
        FROM selected e JOIN intervals i ON e.session_id = i.session_id
          AND e.redeemed_at >= i.begins AND e.redeemed_at < i.ends
        GROUP BY minute ORDER BY minute
    """, args + [snapshot, snapshot, snapshot, channel, live_id])
    return cur.fetchall()


def metrics(cur, channel, *, start, end, session_id, snapshot, live_id=None):
    return _report(cur, channel, start=start, end=end, session_id=session_id,
                   snapshot=snapshot, details=False, live_id=live_id)


def breakdown(cur, channel, *, start, end, session_id, snapshot, live_id=None):
    return _report(cur, channel, start=start, end=end, session_id=session_id,
                   snapshot=snapshot, details=True, live_id=live_id)


def completed(cur, channel, snapshot):
    # Limit broadcasts before joining events. A recently ended v2 session can
    # still reconnect until finalization, so leave it out of the baseline.
    cur.execute("""
        SELECT s.id AS session_id, s.started_at, s.ended_at,
               COUNT(r.event_id) AS total_events,
               COUNT(DISTINCT NULLIF(r.user_id, '')) AS unique_viewers
        FROM (
            SELECT id, twitch_user_id, started_at, ended_at
            FROM stream_sessions
            WHERE twitch_user_id = %s AND ended_at IS NOT NULL AND accounting_uncertain = 0
              AND (rules_version = 1 OR finalized_at IS NOT NULL)
            ORDER BY started_at DESC, id DESC LIMIT 6
        ) s
        LEFT JOIN redemptions r ON r.session_id = s.id AND r.twitch_user_id = s.twitch_user_id
                               AND r.recorded_at <= %s
        GROUP BY s.id, s.started_at, s.ended_at
        ORDER BY s.started_at DESC, s.id DESC
    """, (channel, snapshot))
    return cur.fetchall()


def latest(cur, channel):
    # The legacy schedule column reward_title holds the configured reward ID.
    cur.execute("""
        SELECT s.id AS session_id, s.started_at, s.ended_at,
               COUNT(r.event_id) AS total_events,
               COUNT(DISTINCT NULLIF(r.user_id, '')) AS unique_viewers,
               CASE WHEN NULLIF(cfg.reward_title, '') IS NOT NULL THEN
                   COUNT(DISTINCT CASE WHEN r.reward_id = cfg.reward_title
                                       THEN NULLIF(r.user_id, '') END)
               END AS unique_checkins
        FROM (
            SELECT id, twitch_user_id, started_at, ended_at
            FROM stream_sessions WHERE twitch_user_id = %s
            ORDER BY started_at DESC, id DESC LIMIT 1
        ) s
        LEFT JOIN streak_schedules cfg ON cfg.twitch_user_id = s.twitch_user_id
        LEFT JOIN redemptions r ON r.session_id = s.id AND r.twitch_user_id = s.twitch_user_id
                               AND r.recorded_at <= UTC_TIMESTAMP(6)
        GROUP BY s.id, s.started_at, s.ended_at, cfg.reward_title
    """, (channel,))
    return cur.fetchone()
