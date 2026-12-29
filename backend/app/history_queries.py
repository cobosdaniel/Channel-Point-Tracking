"""Read-only queries for one authenticated channel's saved redemptions."""
import live_status


def context(cur, channel):
    # Use the same clock as redemptions.recorded_at, even without a schedule.
    cur.execute("""
        SELECT UTC_TIMESTAMP(6) AS now,
               (SELECT timezone FROM streak_schedules WHERE twitch_user_id = %s) AS timezone
    """, (channel,))
    return cur.fetchone()


def options(cur, channel):
    cur.execute("""
        SELECT s.id AS session_id, s.started_at, s.ended_at, s.accounting_uncertain,
               CASE WHEN s.ended_at IS NULL THEN COALESCE((
                   SELECT seg.started_at FROM stream_segments seg
                   WHERE seg.session_id = s.id AND seg.ended_at IS NULL
                   ORDER BY seg.started_at DESC LIMIT 1
               ), s.started_at) END AS segment_started_at
        FROM stream_sessions s WHERE s.twitch_user_id = %s
        ORDER BY s.started_at DESC, s.id DESC
    """, (channel,))
    sessions = cur.fetchall()
    # Match the latest open segment against the verified status cache. An
    # unknown end stays searchable, without making this a network operation.
    live_status.mark_sessions(channel, sessions)

    # Retain exact historical spellings, including changes in capitalization.
    # Transfer only one row per recorded (reward ID, title) pair to the API.
    cur.execute("""
        SELECT reward_id, reward_title
        FROM (
            SELECT reward_id, reward_title, redeemed_at, event_id,
                   ROW_NUMBER() OVER (
                       PARTITION BY reward_id, CAST(reward_title AS BINARY)
                       ORDER BY redeemed_at DESC, event_id DESC
                   ) AS rn
            FROM redemptions WHERE twitch_user_id = %s
        ) titles
        WHERE rn = 1 ORDER BY redeemed_at DESC, event_id DESC
    """, (channel,))
    rewards = {}
    for row in cur.fetchall():
        reward_id = row["reward_id"]
        if reward_id in rewards:
            rewards[reward_id]["previous_titles"].append(row["reward_title"])
        else:
            rewards[reward_id] = {**row, "previous_titles": []}
    return {"sessions": sessions, "rewards": list(rewards.values())}


# LOCATE treats underscores and percent signs literally, unlike LIKE.
_NAME_MATCH = "LOCATE(LOWER(%s), LOWER(r.user_name)) > 0"


def viewers(cur, channel, q):
    # Keep exact past names discoverable if a newer alias also contains q.
    cur.execute(f"""
        SELECT user_id, user_name
        FROM (
            SELECT user_id, user_name, redeemed_at,
                   ROW_NUMBER() OVER (
                       PARTITION BY user_id
                       ORDER BY (LOWER(user_name) = LOWER(%s)) DESC, redeemed_at DESC, event_id DESC
                   ) AS rn
            FROM redemptions r
            WHERE r.twitch_user_id = %s AND r.user_id <> '' AND {_NAME_MATCH}
        ) matches_by_viewer
        WHERE rn = 1
        ORDER BY (LOWER(user_name) = LOWER(%s)) DESC, redeemed_at DESC, user_id
        LIMIT 10
    """, (q, channel, q, q))
    return cur.fetchall()


def search(cur, channel, *, snapshot, viewer, viewer_id, reward_id, session_id,
           start, end, view, offset, limit):
    # Keep the channel and snapshot predicates identical for totals, pages and copy.
    conditions = ["r.twitch_user_id = %s", "r.recorded_at <= %s"]
    args = [channel, snapshot]
    for clause, value in (
        (_NAME_MATCH, viewer),
        ("r.user_id = %s", viewer_id),
        ("r.reward_id = %s", reward_id),
        ("r.redeemed_at >= %s", start),
        ("r.redeemed_at < %s", end),
    ):
        if value is not None:
            conditions.append(clause)
            args.append(value)

    # A session filter verifies both owners. Unlinked events are otherwise eligible.
    source = "FROM redemptions r"
    if session_id is not None:
        source += " JOIN stream_sessions s ON s.id = r.session_id AND s.twitch_user_id = r.twitch_user_id"
        conditions.append("r.session_id = %s")
        args.append(session_id)
    source += " WHERE " + " AND ".join(conditions)

    cur.execute(f"""
        SELECT COUNT(*) AS total_events,
               COUNT(DISTINCT NULLIF(r.user_id, '')) AS unique_viewers,
               COUNT(*) - COUNT(NULLIF(r.user_id, '')) AS events_without_viewer_id
        {source}
    """, args)
    result = cur.fetchone()
    if not result["total_events"]:
        return {**result, "rows": []}

    if view == "redemptions":
        query = f"""
            SELECT r.event_id, r.user_id, r.user_name, r.reward_id, r.reward_title,
                   r.redeemed_at, r.status
            {source}
            ORDER BY r.redeemed_at DESC, r.event_id DESC
        """
    else:
        # Some early events have only a name. Keep them in event searches but
        # never merge different people into a NULL group or guess their ID.
        source += " AND r.user_id <> ''"
        # Pick the newest matching name per viewer, even across name changes
        # and same-second events. Copy follows the same ordering as Viewers.
        fields = "user_name" if view == "names" else "user_id, user_name, count, last_redeemed_at"
        query = f"""
            SELECT {fields}
            FROM (
                SELECT r.user_id, r.user_name, r.redeemed_at AS last_redeemed_at,
                       COUNT(*) OVER (PARTITION BY r.user_id) AS count,
                       ROW_NUMBER() OVER (
                           PARTITION BY r.user_id ORDER BY r.redeemed_at DESC, r.event_id DESC
                       ) AS rn
                {source}
            ) ranked
            WHERE rn = 1 ORDER BY last_redeemed_at DESC, user_id
        """
    if view != "names":
        query += " LIMIT %s OFFSET %s"
        args.extend((limit, offset))
    cur.execute(query, args)
    rows = cur.fetchall()
    result["rows"] = [row["user_name"] for row in rows] if view == "names" else rows
    return result
