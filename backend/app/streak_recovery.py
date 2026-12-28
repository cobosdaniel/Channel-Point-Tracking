"""Restore a verified lost streak using an app-owned Twitch reward."""

import logging
from datetime import datetime, timedelta, timezone

import requests

from broadcast_policy import recovery_open
from db import _STREAK_KEY, get_connection, get_user_token_data, refresh_access_token


logger = logging.getLogger(__name__)
MANAGE_SCOPE = "channel:manage:redemptions"
REWARD_TITLE = "Restore your Fwitz watch streak"
REWARD_PATH = "https://api.twitch.tv/helix/channel_points/custom_rewards"
REDEMPTION_PATH = f"{REWARD_PATH}/redemptions"
RECOVERY_WINDOW = timedelta(days=7)
POLL_INTERVAL = 20


class TwitchRecoveryError(Exception):
    def __init__(self, message, status_code):
        super().__init__(message)
        self.status_code = status_code


def twitch_request(method, url, streamer_id, params=None, body=None):
    token = get_user_token_data(streamer_id)
    if not token or MANAGE_SCOPE not in token["scopes"]:
        raise TwitchRecoveryError("Reconnect Twitch to manage the recovery reward.", 401)
    headers = {"Client-Id": token["client_id"], "Authorization": f"Bearer {token['access_token']}"}
    params = {"broadcaster_id": streamer_id, **(params or {})}
    response = requests.request(method, url, params=params, json=body, headers=headers, timeout=10)
    if response.status_code == 401:
        refreshed = refresh_access_token(streamer_id)
        if refreshed:
            headers["Authorization"] = f"Bearer {refreshed}"
            response = requests.request(method, url, params=params, json=body, headers=headers, timeout=10)
    if not response.ok:
        try:
            message = response.json().get("message", "Twitch rejected the request.")
        except ValueError:
            message = "Twitch rejected the request."
        raise TwitchRecoveryError(message, response.status_code)
    return response.json()


def get_recovery_reward_id(streamer_id):
    with get_connection() as conn, conn.cursor() as cursor:
        cursor.execute("SELECT reward_id FROM streak_recovery_rewards WHERE twitch_user_id = %s", (streamer_id,))
        row = cursor.fetchone()
        return row[0] if row else None


def recovery_settings(streamer_id):
    token = get_user_token_data(streamer_id)
    authorized = bool(token and MANAGE_SCOPE in token["scopes"])
    reward_id = get_recovery_reward_id(streamer_id)
    reward = None
    if authorized and reward_id:
        try:
            rows = twitch_request("GET", REWARD_PATH, streamer_id, {"id": reward_id})["data"]
            reward = rows[0] if rows else None
        except TwitchRecoveryError as error:
            if error.status_code == 401:
                authorized = False
            elif error.status_code != 404:
                raise
    return {
        "authorized": authorized,
        "reward_id": reward["id"] if reward else None,
        "cost": reward["cost"] if reward else None,
        "enabled": bool(reward and reward["is_enabled"] and not reward.get("is_paused")),
        "recovery_days": RECOVERY_WINDOW.days,
    }


def configure_recovery_reward(streamer_id, cost, enabled):
    # Find the app-created reward even if a previous create succeeded remotely
    # but the response or local commit was lost. Keep it disabled until owned locally.
    reward_id = get_recovery_reward_id(streamer_id)
    owned = twitch_request("GET", REWARD_PATH, streamer_id, {"only_manageable_rewards": "true"})["data"]
    reward = next((item for item in owned if item["id"] == reward_id), None)
    if reward is None:
        reward = next((item for item in owned if item["title"] == REWARD_TITLE), None)
    if reward is None:
        reward = twitch_request("POST", REWARD_PATH, streamer_id, body={
            "title": REWARD_TITLE,
            "prompt": "Recover your lost streak within 7 days, live or offline. Free and points recovery share one use. "
                      "Ineligible requests are refunded.",
            "cost": cost,
            "is_enabled": False,
            "should_redemptions_skip_request_queue": False,
        })["data"][0]
    with get_connection() as conn, conn.cursor() as cursor:
        cursor.execute("SELECT twitch_user_id FROM streamers WHERE twitch_user_id = %s FOR UPDATE", (streamer_id,))
        if cursor.fetchone() is None:
            raise TwitchRecoveryError("The streamer account no longer exists.", 404)
        cursor.execute("""
            INSERT INTO streak_recovery_rewards (twitch_user_id, reward_id) VALUES (%s, %s)
            ON DUPLICATE KEY UPDATE reward_id = VALUES(reward_id)
        """, (streamer_id, reward["id"]))
        conn.commit()

    twitch_request("PATCH", REWARD_PATH, streamer_id, {"id": reward["id"]}, {
        "cost": cost,
        "is_enabled": enabled,
        "is_paused": False,
        "should_redemptions_skip_request_queue": False,
    })
    return recovery_settings(streamer_id)


def disable_recovery_reward(streamer_id):
    reward_id = get_recovery_reward_id(streamer_id)
    if reward_id:
        twitch_request("PATCH", REWARD_PATH, streamer_id, {"id": reward_id}, {"is_enabled": False})


def _lock_channel(cursor, streamer_id):
    cursor.execute("SELECT twitch_user_id FROM streamers WHERE twitch_user_id = %s FOR UPDATE", (streamer_id,))
    return cursor.fetchone() is not None


def _lock_streak(cursor, streamer_id, viewer_id):
    cursor.execute("""
        SELECT current_streak, longest_streak, previous_streak, lost_at, lost_session_id, user_name, recovery_used, recovery_reserved, free_recovery_closed, free_recovery_pending, free_recovery_baseline
        FROM viewer_streaks
        WHERE twitch_user_id = %s AND viewer_twitch_id = %s AND reward_title = %s
        FOR UPDATE
    """, (streamer_id, viewer_id, _STREAK_KEY))
    return cursor.fetchone()


def queue_attempt(streamer_id, reward_id, redemption):
    redeemed_at = datetime.fromisoformat(redemption["redeemed_at"]).astimezone(timezone.utc).replace(tzinfo=None)
    viewer_id = redemption["user_id"]
    with get_connection() as conn, conn.cursor(dictionary=True) as cursor:
        if not _lock_channel(cursor, streamer_id):
            return
        # Resolve due losses before judging a redemption arriving between worker ticks.
        from broadcast_streaks import _process_channel
        _process_channel(cursor, streamer_id, datetime.now(timezone.utc).replace(tzinfo=None))
        cursor.execute("SELECT event_id FROM streak_recovery_attempts WHERE event_id = %s", (redemption["id"],))
        if cursor.fetchone():
            return
        streak = _lock_streak(cursor, streamer_id, viewer_id)
        loss_id, restore_count = None, 0
        if streak and recovery_open(streak, redeemed_at) and not streak['recovery_reserved']:
            cursor.execute("""
                SELECT event_id FROM streak_recovery_attempts
                WHERE twitch_user_id = %s AND viewer_id = %s AND lost_session_id = %s
                  AND (result IS NULL OR result = 'FULFILLED')
                LIMIT 1
            """, (streamer_id, viewer_id, streak["lost_session_id"]))
            if cursor.fetchone() is None:
                loss_id = streak["lost_session_id"]
                restore_count = streak["previous_streak"]
                cursor.execute("""UPDATE viewer_streaks SET recovery_reserved=%s
                    WHERE twitch_user_id=%s AND viewer_twitch_id=%s AND reward_title=%s""",
                    (redemption['id'], streamer_id, viewer_id, _STREAK_KEY))
        cursor.execute("""
            INSERT INTO streak_recovery_attempts
                (event_id, twitch_user_id, viewer_id, reward_id, lost_session_id, restore_count, redeemed_at, baseline_streak)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """, (redemption["id"], streamer_id, viewer_id, reward_id, loss_id, restore_count, redeemed_at, streak["current_streak"] if streak else 0))
        conn.commit()


def record_recovery_event(streamer_id, event):
    reward_id = event["reward"]["id"]
    if get_recovery_reward_id(streamer_id) != reward_id:
        return False
    if event.get("status", "").lower() == "unfulfilled":
        queue_attempt(streamer_id, reward_id, event)
    return True


def _complete_attempt(cursor, attempt, result):
    streamer_id, viewer_id = attempt["twitch_user_id"], attempt["viewer_id"]
    update = None
    if result == "FULFILLED" and attempt["restore_count"]:
        streak = _lock_streak(cursor, streamer_id, viewer_id)
        if (streak and streak['lost_session_id'] == attempt['lost_session_id']
                and not streak['recovery_used'] and streak['recovery_reserved'] == attempt['event_id']):
            current = min(2147483647, max(streak['current_streak'], attempt['restore_count'] +
                max(0, streak['current_streak'] - attempt.get('baseline_streak', 0))))
            longest = max(streak["longest_streak"], current)
            cursor.execute("""
                UPDATE viewer_streaks SET current_streak = %s, longest_streak = %s, recovery_used=1, recovery_reserved=NULL
                WHERE twitch_user_id = %s AND viewer_twitch_id = %s AND reward_title = %s
            """, (current, longest, streamer_id, viewer_id, _STREAK_KEY))
            update = {"viewer_twitch_id": viewer_id, "user_name": streak["user_name"],
                      "current_streak": current, "longest_streak": longest}
    if result == 'CANCELED':
        streak = _lock_streak(cursor, streamer_id, viewer_id)
        if (streak and streak['recovery_reserved'] == attempt['event_id']
                and streak['free_recovery_pending'] and not streak['recovery_used']):
            current = min(2147483647, max(streak['current_streak'], streak['previous_streak'] + 1 +
                max(0, streak['current_streak'] - streak['free_recovery_baseline'])))
            longest = max(streak['longest_streak'], current)
            cursor.execute('''UPDATE viewer_streaks SET current_streak=%s, longest_streak=%s,
                recovery_used=1, free_recovery_pending=0 WHERE twitch_user_id=%s
                AND viewer_twitch_id=%s AND reward_title=%s''', (current, longest, streamer_id, viewer_id, _STREAK_KEY))
            update = {'viewer_twitch_id': viewer_id, 'user_name': streak['user_name'],
                      'current_streak': current, 'longest_streak': longest}
        cursor.execute("""UPDATE viewer_streaks SET recovery_reserved=NULL
            WHERE twitch_user_id=%s AND viewer_twitch_id=%s AND reward_title=%s AND recovery_reserved=%s""",
            (streamer_id, viewer_id, _STREAK_KEY, attempt['event_id']))
    if viewer_id:
        cursor.execute("""
            UPDATE streak_recovery_attempts SET result = %s, completed_at = UTC_TIMESTAMP() WHERE event_id = %s
        """, (result, attempt["event_id"]))
    else:
        cursor.execute("DELETE FROM streak_recovery_attempts WHERE event_id = %s", (attempt["event_id"],))
    return update


def reconcile_attempt(attempt):
    streamer_id = attempt["twitch_user_id"]
    with get_connection() as conn, conn.cursor(dictionary=True) as cursor:
        # Serialize the remote decision against another worker or account/viewer
        # deletion. The viewer streak row is only locked after Twitch replies.
        if not _lock_channel(cursor, streamer_id):
            return None
        cursor.execute("SELECT * FROM streak_recovery_attempts WHERE event_id = %s", (attempt["event_id"],))
        current_attempt = cursor.fetchone()
        if not current_attempt or current_attempt["result"] is not None:
            return None
        status = _resolve_twitch_status(current_attempt)
        if status is None:
            return None
        update = _complete_attempt(cursor, current_attempt, status)
        conn.commit()
        return update


def _resolve_twitch_status(attempt):
    streamer_id = attempt["twitch_user_id"]
    target = "FULFILLED" if attempt["restore_count"] else "CANCELED"
    params = {"reward_id": attempt["reward_id"], "id": attempt["event_id"]}
    try:
        rows = twitch_request("PATCH", REDEMPTION_PATH, streamer_id, params, {"status": target})["data"]
    except (TwitchRecoveryError, requests.RequestException):
        # A timeout or 404 can mean Twitch already committed this change. Read
        # the exact redemption to distinguish a completed charge/refund from a retry.
        rows = twitch_request("GET", REDEMPTION_PATH, streamer_id, params)["data"]
    row = next((item for item in rows if item["id"] == attempt["event_id"]), None)
    if row and row["status"] in ("FULFILLED", "CANCELED"):
        if row["status"] != target:
            logger.warning("Recovery redemption %s was %s outside the requested workflow", attempt["event_id"], row["status"])
        return row["status"]
    return None


def _discover_attempts(streamer_id, reward_id):
    params = {"reward_id": reward_id, "status": "UNFULFILLED", "sort": "OLDEST", "first": 50}
    while True:
        page = twitch_request("GET", REDEMPTION_PATH, streamer_id, params)
        for redemption in page["data"]:
            queue_attempt(streamer_id, reward_id, redemption)
        after = page.get("pagination", {}).get("cursor")
        if not after:
            return
        params["after"] = after


def recovery_cycle(on_restored):
    with get_connection() as conn, conn.cursor(dictionary=True) as cursor:
        cursor.execute("SELECT twitch_user_id, reward_id FROM streak_recovery_rewards")
        channels = cursor.fetchall()
    for channel in channels:
        streamer_id = channel["twitch_user_id"]
        try:
            _discover_attempts(streamer_id, channel["reward_id"])
        except Exception:
            logger.exception("Could not discover Twitch recovery redemptions for %s", streamer_id)
        with get_connection() as conn, conn.cursor(dictionary=True) as cursor:
            cursor.execute("""
                SELECT * FROM streak_recovery_attempts WHERE twitch_user_id = %s AND result IS NULL
                ORDER BY redeemed_at, event_id
            """, (streamer_id,))
            attempts = cursor.fetchall()
        for attempt in attempts:
            try:
                update = reconcile_attempt(attempt)
                if update:
                    on_restored(streamer_id, "streak_update", update)
            except Exception:
                logger.exception("Could not reconcile recovery redemption %s", attempt["event_id"])


def run_recovery_worker(stop_event, on_restored):
    while not stop_event.is_set():
        try:
            from live_status import refresh_cycle
            refresh_cycle()
            from broadcast_streaks import cycle
            cycle(on_restored)
            recovery_cycle(on_restored)
        except Exception:
            logger.exception("Streak recovery poll failed")
        stop_event.wait(POLL_INTERVAL)
