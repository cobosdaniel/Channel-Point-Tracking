"""Current Twitch status is independent of historical broadcast accounting.

Only the broadcaster's user token can authoritatively distinguish offline from
restricted-discovery streams. Failures are unknown, never a cached LIVE badge.
"""
from datetime import datetime, timedelta, timezone
import logging
import threading

import requests

from broadcast_policy import utc

log = logging.getLogger(__name__)
SUCCESS_TTL = timedelta(seconds=30)
ERROR_TTL = timedelta(seconds=5)
EVENT_GRACE = timedelta(seconds=90)
_cache = {}
_locks = {}
_guard = threading.Lock()
_mismatches = {}
_generations = {}
_pending_online = {}


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _lock_for(channel):
    with _guard:
        return _locks.setdefault(channel, threading.RLock())


def invalidate(channel):
    with _guard:
        _cache.pop(channel, None)
        _generations[channel] = _generations.get(channel, 0) + 1


def clear_cache():
    """Reset process-local observations (used by isolated test fixtures)."""
    with _guard:
        _cache.clear()
        _mismatches.clear()
        _generations.clear()
        _pending_online.clear()


def defer_online(channel, at, day, counts, required):
    with _guard:
        _pending_online[channel] = (at, day, counts, required)


def resume_pending(channel, ended_at=None):
    with _guard:
        pending = _pending_online.get(channel)
        state = _cache.get(channel)
    if not pending:
        return None
    if ended_at is not None:
        if utc(ended_at) > pending[0]:
            return None
    elif not state or state['live'] is not True or state['started_at'] != pending[0]:
        return None
    from broadcast_streaks import start
    sid = start(channel, *pending)
    if sid is not None:
        with _guard:
            if _pending_online.get(channel) == pending:
                _pending_online.pop(channel, None)
    return sid


def pending_online(channel, consume=False):
    with _guard:
        return _pending_online.pop(channel, None) if consume else _pending_online.get(channel)


def fetch_stream(channel):
    from db import get_user_token_data, refresh_access_token
    token = get_user_token_data(channel)
    if not token or not token.get('access_token') or not token.get('client_id'):
        raise ValueError('No broadcaster authorization available')
    headers = {'Client-Id': token['client_id'], 'Authorization': 'Bearer ' + token['access_token']}
    response = requests.get('https://api.twitch.tv/helix/streams', params={'user_id': channel}, headers=headers, timeout=5)
    if response.status_code == 401:
        refreshed = refresh_access_token(channel)
        if not refreshed:
            raise ValueError('Broadcaster authorization could not be refreshed')
        headers['Authorization'] = 'Bearer ' + refreshed
        response = requests.get('https://api.twitch.tv/helix/streams', params={'user_id': channel}, headers=headers, timeout=5)
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict) or not isinstance(data.get('data'), list):
        raise ValueError('Malformed Twitch stream response')
    if not data['data']:
        return None
    if not all(isinstance(item, dict) for item in data['data']):
        raise ValueError('Malformed Twitch stream entries')
    row = next((item for item in data['data'] if str(item.get('user_id')) == str(channel)), None)
    if (not row or not isinstance(row.get('id'), str) or not row['id']
            or not isinstance(row.get('started_at'), str) or not row['started_at']):
        raise ValueError('Twitch returned an unexpected stream')
    started = utc(row['started_at'])
    if started > _now() + timedelta(seconds=30):
        raise ValueError('Twitch returned a future stream start')
    return dict(stream_id=row['id'], started_at=started, user_id=str(channel),
                viewer_count=row.get('viewer_count'), game_id=row.get('game_id'), game_name=row.get('game_name'))


def mark_sessions(channel, sessions):
    """Annotate newest-first history from the verified cache, without a second Helix request."""
    for index, row in enumerate(sessions):
        uncertain = row.pop('accounting_uncertain', False)
        started = row.pop('segment_started_at', None) or row['started_at']
        if row['ended_at'] is None:
            row['live'] = index == 0 and not uncertain and accounting_allowed(
                channel, [{'started_at': started, 'ended_at': None}], _now())


def note_event(channel, live, at, started_at=None):
    """Fresh EventSub observations update the cache; delayed retries cannot."""
    now = _now()
    at = utc(at)
    if at > now + timedelta(seconds=30) or now - at > SUCCESS_TTL:
        invalidate(channel)
        return
    with _guard:
        previous = _cache.get(channel)
        if previous and previous['live'] is not None and previous['checked_at'] > at:
            return
        _generations[channel] = _generations.get(channel, 0) + 1
        _cache[channel] = dict(live=live, status='live' if live else 'offline', checked_at=now,
                               started_at=utc(started_at) if live and started_at else None, stream_id=None)
        _mismatches.pop(channel, None)


def accounting_allowed(channel, segments, now):
    """Never extend an open interval using stale DB rows or unknown status."""
    open_segments = [segment for segment in segments if segment.get('ended_at') is None]
    if not open_segments:
        return True
    with _guard:
        state = _cache.get(channel)
        return bool(state and state['live'] is True
                    and timedelta(0) <= utc(now) - state['checked_at'] < SUCCESS_TTL
                    and state['started_at'] == utc(open_segments[-1]['started_at']))


def offline_between(channel, started_at, redeemed_at):
    """An observed break disqualifies the old session link even after badge expiry.

    This does not assert a current status or invent a stream end. An offline
    observation made after a delayed redemption cannot change its association.
    """
    with _guard:
        state = _cache.get(channel)
        return bool(state and state['live'] is False
                    and utc(started_at) <= state['checked_at'] <= utc(redeemed_at))


def _accounting_metadata(channel, state):
    """Quarantine only after confirmed contradictions outlast event delivery grace.

    Do not invent ended_at: the missed boundary is unknown. Existing totals and
    history remain available for the correction workflow.
    """
    from db import get_connection
    now = _now()
    with get_connection() as conn, conn.cursor(dictionary=True) as cur:
        cur.execute('SELECT twitch_user_id FROM streamers WHERE twitch_user_id=%s FOR UPDATE', (channel,))
        if not cur.fetchone():
            return {}
        cur.execute('''SELECT s.*, COALESCE((SELECT seg.started_at FROM stream_segments seg
            WHERE seg.session_id=s.id AND seg.ended_at IS NULL ORDER BY seg.started_at DESC LIMIT 1),s.started_at) AS segment_started_at
            FROM stream_sessions s WHERE s.twitch_user_id=%s AND s.ended_at IS NULL
            AND s.accounting_uncertain=0 ORDER BY s.started_at DESC''', (channel,))
        rows = cur.fetchall()
        matching = next((row for row in rows if state['live'] is True and row['segment_started_at'] == state['started_at']), None)
        mismatched = [row for row in rows if row is not matching]
        if mismatched and state['live'] is not None:
            fingerprint = (state['live'], state.get('started_at'), tuple(row['id'] for row in mismatched))
            with _guard:
                previous = _mismatches.get(channel)
                if not previous or previous[0] != fingerprint:
                    previous = (fingerprint, now)
                    _mismatches[channel] = previous
            if now - previous[1] >= EVENT_GRACE:
                for row in mismatched:
                    cur.execute('''UPDATE stream_sessions SET accounting_uncertain=1
                        WHERE id=%s AND ended_at IS NULL''', (row['id'],))
        elif not mismatched and state['live'] is not None:
            with _guard:
                _mismatches.pop(channel, None)
        conn.commit()
        if not matching:
            return {}
        return dict(session_id=matching['id'],required_day=bool(matching['required_day']),
                    scheduled_day=matching['scheduled_day'],counts_toward_streak=bool(matching['counts_toward_streak']))


def _observation(channel, force=False):
    """Read or renew the status cache under the caller's channel lock."""
    now = _now()
    with _guard:
        state = _cache.get(channel)
        generation = _generations.get(channel, 0)
    ttl = ERROR_TTL if state and state['live'] is None else SUCCESS_TTL
    if force or not state or now - state['checked_at'] >= ttl:
        try:
            stream = fetch_stream(channel)
            state = dict(live=stream is not None, status='live' if stream else 'offline',
                         checked_at=now, started_at=stream['started_at'] if stream else None,
                         stream_id=stream['stream_id'] if stream else None,
                         observation=stream)
        except (requests.RequestException, ValueError, KeyError, TypeError):
            log.warning('Current Twitch status unavailable for %s', channel)
            state = dict(live=None,status='unknown',checked_at=now,started_at=None,stream_id=None)
        with _guard:
            if _generations.get(channel, 0) != generation:
                # A newer EventSub observation won while HTTP was in flight.
                state = _cache.get(channel) or dict(live=None,status='unknown',checked_at=now,started_at=None,stream_id=None)
            else:
                _cache[channel] = state
    return state


def prepare_report(channel):
    """Share the dashboard poll even when a private report wins the request race.

    Never hold the report's connection across Twitch HTTP or run streak
    reconciliation from a reporting request. A failed lookup stays unknown.
    """
    from db import get_active_session
    if get_active_session(channel):
        with _lock_for(channel):
            _observation(channel)


def get_status(channel, force=False):
    with _lock_for(channel):
        state = _observation(channel, force)
        metadata = _accounting_metadata(channel, state) if state['live'] is not None else {}
        if state['live'] is True and resume_pending(channel) is not None:
            metadata = _accounting_metadata(channel, state)
        # Only public status fields leave this module. Audience and category
        # observations are consumed by the background worker, never the API.
        return {**metadata, 'live': state['live'], 'status': state['status'], 'stream_id': state['stream_id'],
                'checked_at': state['checked_at'].isoformat()+'Z',
                'started_at': state['started_at'].isoformat()+'Z' if state['started_at'] else None}


def _record_observation(channel, status):
    """Consume a matched Helix result once, even if the public API fetched it."""
    if not status.get('session_id') or status['live'] is not True:
        return
    with _guard:
        state = _cache.get(channel)
        if not state or state['checked_at'].isoformat()+'Z' != status['checked_at']:
            return
        observation = state.pop('observation', None)
    if observation and observation.get('viewer_count') is not None:
        from stream_samples import save_sample
        save_sample(channel, status['session_id'], observation, checked_at=state['checked_at'])


def refresh_cycle(channels=None):
    if channels is None:
        from db import get_connection
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute('SELECT twitch_user_id FROM streamers WHERE tracking_enabled=1')
            channels = [row[0] for row in cur.fetchall()]
    for channel in channels:
        try:
            status = get_status(channel)
        except Exception:
            # A database failure must not leave an old live observation trusted.
            invalidate(channel)
            log.exception('Live status reconciliation failed for %s', channel)
            continue
        try:
            _record_observation(channel, status)
        except Exception as exc:
            # Analytics must never invalidate status or suspend streak processing.
            log.warning('Stream observation skipped for %s (%s)', channel, type(exc).__name__)
