"""Durable broadcast lifecycle and serialized streak settlement."""
import json
import logging
from datetime import datetime, timezone
from broadcast_policy import utc, reconnects, live_time, scheduled, recovery_open, RECONNECT_WINDOW, MIN_LIVE_TIME

log = logging.getLogger(__name__)
KEY = '__streak__'


def _connection():
    from db import get_connection
    return get_connection()


def _lock(cursor, channel):
    cursor.execute('SELECT twitch_user_id FROM streamers WHERE twitch_user_id = %s FOR UPDATE', (channel,))
    return cursor.fetchone() is not None


def start(channel, at, day, counts, required):
    at = utc(at)
    with _connection() as conn, conn.cursor(dictionary=True) as cur:
        if not _lock(cur, channel):
            return None
        cur.execute('''SELECT s.id FROM stream_sessions s JOIN stream_segments seg ON seg.session_id=s.id
            WHERE s.twitch_user_id=%s AND seg.started_at=%s LIMIT 1''', (channel, at))
        duplicate = cur.fetchone()
        if duplicate:
            conn.commit()
            return duplicate['id']
        # Settle older broadcasts before creating the next one, even if the worker was down.
        _process_channel(cur, channel, at)
        cur.execute('SELECT * FROM stream_sessions WHERE twitch_user_id = %s ORDER BY started_at DESC, id DESC LIMIT 1 FOR UPDATE', (channel,))
        row = cur.fetchone()
        if row and row['accounting_uncertain']:
            row = None
        if row and row['ended_at'] is None:
            cur.execute('SELECT started_at FROM stream_segments WHERE session_id=%s AND ended_at IS NULL ORDER BY started_at DESC LIMIT 1', (row['id'],))
            segment = cur.fetchone()
            if at > (segment['started_at'] if segment else row['started_at']):
                from live_status import defer_online
                defer_online(channel, at, day, counts, required)
                conn.commit()
                return None
            conn.commit()
            return row['id']
        if row and at <= row['started_at']:
            conn.commit()
            return row['id']  # delayed duplicate online notification
        if row and row['rules_version'] == 2 and row['finalized_at'] is None and reconnects(row['ended_at'], at):
            sid = row['id']
            cur.execute('UPDATE stream_sessions SET ended_at = NULL WHERE id = %s', (sid,))
        else:
            cur.execute('''INSERT INTO stream_sessions
                (twitch_user_id, started_at, scheduled_day, counts_toward_streak, required_day, rules_version)
                VALUES (%s, %s, %s, 0, %s, 2)''', (channel, at, day, required))
            sid = cur.lastrowid
        cur.execute('INSERT INTO stream_segments (session_id, started_at) VALUES (%s, %s)', (sid, at))
        conn.commit()
        return sid


def end(channel, at):
    at = utc(at)
    from live_status import pending_online
    split = None
    with _connection() as conn, conn.cursor(dictionary=True) as cur:
        if not _lock(cur, channel):
            return None
        # A later completed broadcast must not expose an older missing offline
        # boundary to a new offline event. Use the same order as get_active_session.
        cur.execute('SELECT * FROM stream_sessions WHERE twitch_user_id = %s ORDER BY started_at DESC, id DESC LIMIT 1 FOR UPDATE', (channel,))
        row = cur.fetchone()
        if not row or row['ended_at'] is not None or row['accounting_uncertain']:
            return None
        pending = pending_online(channel)
        if pending and at >= pending[0]:
            # This offline belongs to the newer known online event. The old
            # stream's missing end cannot be filled with this timestamp.
            cur.execute('UPDATE stream_sessions SET accounting_uncertain=1 WHERE id=%s', (row['id'],))
            split = pending_online(channel, consume=True)
            conn.commit()
        else:
            cur.execute('SELECT id FROM stream_segments WHERE session_id=%s AND ended_at=%s LIMIT 1', (row['id'], at))
            if cur.fetchone():
                return None
            cur.execute('SELECT started_at FROM stream_segments WHERE session_id = %s AND ended_at IS NULL', (row['id'],))
            segment = cur.fetchone()
            if at < (segment['started_at'] if segment else row['started_at']):
                return None
            cur.execute('UPDATE stream_segments SET ended_at = %s WHERE session_id = %s AND ended_at IS NULL', (at, row['id']))
            cur.execute('UPDATE stream_sessions SET ended_at = %s WHERE id = %s', (at, row['id']))
            row['ended_at'] = at
            _process_channel(cur, channel, at)
            conn.commit()
            return row
    # Release the channel lock before replaying a separately verified interval.
    if split:
        start(channel, *split)
        return end(channel, at)


def _schedule(cur, channel):
    cur.execute('SELECT scheduled_days, timezone, reward_title FROM streak_schedules WHERE twitch_user_id = %s', (channel,))
    row = cur.fetchone()
    return ({'days': json.loads(row['scheduled_days'] or '[]'), 'timezone': row['timezone']}, row['reward_title']) if row else ({'days': []}, None)


def _credit(cur, channel, session, attendance, required):
    sid = session['id']
    viewer, name, at = attendance['user_id'], attendance['user_name'], attendance['redeemed_at']
    cur.execute('SELECT * FROM viewer_streaks WHERE twitch_user_id = %s AND viewer_twitch_id = %s AND reward_title = %s FOR UPDATE', (channel, viewer, KEY))
    streak = cur.fetchone()
    if streak and streak['last_session_id'] == sid:
        # A bonus-started stream may later enter the scheduled window. Recovery
        # must still apply without awarding a second attendance credit.
        counted = True
    else:
        counted = False
    current = streak['current_streak'] if streak else 0
    eligible_free = bool(streak and required and not streak['free_recovery_closed']
                         and recovery_open(streak, at) and streak['lost_session_id'] != sid)
    if eligible_free and streak['recovery_reserved'] and not streak['free_recovery_pending']:
        cur.execute('UPDATE viewer_streaks SET free_recovery_pending=1, free_recovery_baseline=%s WHERE id=%s', (current + (0 if counted else 1), streak['id']))
    recover = bool(streak and required and not streak['free_recovery_closed']
                   and not streak['recovery_reserved'] and recovery_open(streak, at)
                   and streak['lost_session_id'] != sid)
    if counted and not recover:
        return
    value = max(current + (0 if counted else 1), streak['previous_streak'] + 1) if recover else current + 1
    value = min(2147483647, value)
    longest = max(streak['longest_streak'] if streak else 0, value)
    cur.execute('''INSERT INTO viewer_streaks
        (twitch_user_id, viewer_twitch_id, user_name, reward_title, current_streak, longest_streak, last_session_id, recovery_used)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE user_name=VALUES(user_name), current_streak=VALUES(current_streak),
        longest_streak=VALUES(longest_streak), last_session_id=VALUES(last_session_id),
        recovery_used=IF(VALUES(recovery_used)=1,1,recovery_used)''',
        (channel, viewer, name, KEY, value, longest, sid, int(recover)))


def _process_channel(cur, channel, now):
    schedule, reward = _schedule(cur, channel)
    cur.execute('SELECT * FROM stream_sessions WHERE twitch_user_id = %s AND rules_version = 2 AND finalized_at IS NULL AND accounting_uncertain=0 ORDER BY started_at, id FOR UPDATE', (channel,))
    sessions = cur.fetchall()
    for session in sessions:
        sid = session['id']
        cur.execute('SELECT started_at, ended_at FROM stream_segments WHERE session_id = %s ORDER BY started_at', (sid,))
        segments = cur.fetchall()
        from live_status import accounting_allowed
        if not accounting_allowed(channel, segments, now):
            continue
        qualified = live_time(segments, now) >= MIN_LIVE_TIME
        required = scheduled(segments, schedule, now)
        final = bool(session['ended_at'] and now >= session['ended_at'] + RECONNECT_WINDOW)
        cur.execute('UPDATE stream_sessions SET counts_toward_streak=%s, required_day=%s WHERE id=%s', (qualified, required, sid))
        if qualified and reward:
            # Segment containment excludes offline redemptions, even if delivered late.
            cur.execute('''SELECT r.user_id, MAX(r.user_name) AS user_name, MIN(r.redeemed_at) AS redeemed_at
                FROM redemptions r WHERE r.twitch_user_id=%s AND r.reward_id=%s
                AND EXISTS (SELECT 1 FROM stream_segments seg WHERE seg.session_id=%s
                    AND r.redeemed_at >= seg.started_at AND r.redeemed_at <= COALESCE(seg.ended_at,%s))
                GROUP BY r.user_id''', (channel, reward, sid, now))
            attendance = cur.fetchall()
            for item in attendance:
                _credit(cur, channel, session, item, required)
            if required and final:
                attended = {a['user_id'] for a in attendance}
                cur.execute('SELECT * FROM viewer_streaks WHERE twitch_user_id=%s AND reward_title=%s FOR UPDATE', (channel, KEY))
                for streak in cur.fetchall():
                    if streak['viewer_twitch_id'] in attended:
                        continue
                    # The next required broadcast closes free recovery, even when
                    # the viewer is already at zero. Never move the original clock.
                    lost_at = session['ended_at'] + RECONNECT_WINDOW
                    existing = recovery_open(streak, lost_at) or bool(streak['recovery_reserved'])
                    if streak['current_streak'] > 0 and not existing:
                        cur.execute('''UPDATE viewer_streaks SET previous_streak=current_streak,
                            current_streak=0, lost_at=%s, lost_session_id=%s,
                            recovery_used=0, free_recovery_closed=0, recovery_reserved=NULL, free_recovery_pending=0
                            WHERE id=%s''', (lost_at, sid, streak['id']))
                    else:
                        cur.execute('UPDATE viewer_streaks SET current_streak=0, free_recovery_closed=1, free_recovery_pending=0 WHERE id=%s', (streak['id'],))
        if final:
            cur.execute('UPDATE stream_sessions SET finalized_at=%s WHERE id=%s', (now, sid))


def process_channel(channel, now=None):
    now = utc(now or datetime.now(timezone.utc))
    with _connection() as conn, conn.cursor(dictionary=True) as cur:
        if _lock(cur, channel):
            _process_channel(cur, channel, now)
        conn.commit()


def cycle(notify=None):
    with _connection() as conn, conn.cursor(dictionary=True) as cur:
        cur.execute('SELECT DISTINCT twitch_user_id FROM stream_sessions WHERE rules_version=2 AND finalized_at IS NULL AND accounting_uncertain=0')
        channels = cur.fetchall()
    for row in channels:
        try:
            process_channel(row['twitch_user_id'])
            if notify:
                notify(row['twitch_user_id'], 'streaks_changed', {})
        except Exception:
            log.exception('Broadcast settlement failed for %s', row['twitch_user_id'])
