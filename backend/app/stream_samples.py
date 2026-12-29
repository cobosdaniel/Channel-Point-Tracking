"""Persist audience observations from the existing live-status refresh cycle.

No independent Twitch polling. Missing observations stay missing. Each UTC
minute can contribute at most one real sample per stream, including zero.
"""
from datetime import datetime, timezone

from broadcast_policy import utc
from db import get_connection


def save_sample(channel, session_id, live, *, checked_at=None):
    count = live.get("viewer_count")
    if live.get("user_id") != channel or type(count) is not int or not 0 <= count <= 4294967295:
        return False
    started = live.get("started_at")
    if not isinstance(started, (str, datetime)):
        return False
    try:
        started = utc(started)
    except ValueError:
        return False
    minute = utc(checked_at or datetime.now(timezone.utc)).replace(second=0, microsecond=0)
    # Recheck ownership, current tracking and the active segment at write time.
    # A reconnect can keep the same broadcast ID but change the segment start.
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""
            INSERT IGNORE INTO stream_samples (session_id, sampled_at, viewer_count, game_id, game_name)
            SELECT s.id, %s, %s, %s, %s
            FROM stream_sessions s
            JOIN streamers owner ON owner.twitch_user_id = s.twitch_user_id
            WHERE owner.tracking_enabled = 1 AND s.ended_at IS NULL AND s.accounting_uncertain = 0
              AND s.twitch_user_id = %s AND s.id = %s
              AND s.id = (
                  SELECT recent.id FROM stream_sessions recent
                  WHERE recent.twitch_user_id = s.twitch_user_id
                  ORDER BY recent.started_at DESC, recent.id DESC LIMIT 1
              )
              AND COALESCE((
                  SELECT MAX(seg.started_at) FROM stream_segments seg
                  WHERE seg.session_id = s.id AND seg.ended_at IS NULL
              ), s.started_at) = %s
        """, (minute, count, live.get("game_id") or None, live.get("game_name") or None,
              channel, session_id, started))
        inserted = cur.rowcount == 1
        conn.commit()
    return inserted
