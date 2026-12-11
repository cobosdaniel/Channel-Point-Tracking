"""Pure broadcast policy; UTC-naive datetimes match MySQL storage."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

RECONNECT_WINDOW = timedelta(minutes=30)
MIN_LIVE_TIME = timedelta(minutes=10)
RECOVERY_WINDOW = timedelta(days=7)


def utc(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


def reconnects(ended_at, started_at):
    return ended_at is not None and timedelta(0) <= utc(started_at) - utc(ended_at) < RECONNECT_WINDOW


def live_time(segments, now):
    return sum((max(timedelta(0), utc(s.get('ended_at') or now) - utc(s['started_at'])) for s in segments), timedelta())


def scheduled(segments, schedule, now):
    days = schedule.get('days') or []
    if not days:
        return True
    try:
        zone = ZoneInfo(schedule.get('timezone') or 'UTC')
    except Exception:
        zone = timezone.utc
    for segment in segments:
        start = utc(segment['started_at']).replace(tzinfo=timezone.utc)
        end = utc(segment.get('ended_at') or now).replace(tzinfo=timezone.utc)
        day = start.astimezone(zone).date() - timedelta(days=1)
        last = end.astimezone(zone).date()
        while day <= last:
            for entry in days:
                if entry.get('day') != day.strftime('%a'):
                    continue
                try:
                    sh, sm = map(int, entry['start'].split(':')[:2])
                    eh, em = map(int, entry['end'].split(':')[:2])
                    ws = datetime(day.year, day.month, day.day, sh, sm, tzinfo=zone)
                    we = datetime(day.year, day.month, day.day, eh, em, tzinfo=zone)
                    if we <= ws:
                        we += timedelta(days=1)
                except (KeyError, ValueError, TypeError):
                    ws = datetime(day.year, day.month, day.day, tzinfo=zone)
                    we = ws + timedelta(days=1)
                if start < we.astimezone(timezone.utc) and end > ws.astimezone(timezone.utc):
                    return True
            day += timedelta(days=1)
    return False


def recovery_open(streak, at):
    return bool(streak.get('previous_streak') and streak.get('lost_session_id')
                and streak.get('lost_at') and not streak.get('recovery_used')
                and utc(streak['lost_at']) <= utc(at) < utc(streak['lost_at']) + RECOVERY_WINDOW)
