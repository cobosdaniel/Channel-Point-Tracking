"""Replay synthetic broadcasts into a fresh local e2e_server.Harness.

Run python backend/tests/phase4_simulator.py for a disposable smoke test.
For a preview, call seed(harness) before serving the harness app. The caller
owns the harness and should close it on shutdown. No production app imports.
"""
from datetime import timedelta
import json
import logging
from math import sin, pi
from random import Random

from e2e_server import Harness


# Days ago, live minutes (excluding reconnect), typical audience, main category.
BROADCASTS = (
    (40, 55, 21, "Stardew Valley"),
    (25, 60, 28, "Minecraft"),
    (19, 75, 36, "Stardew Valley"),
    (13, 52, 32, "Hades"),
    (8, 80, 52, "Minecraft"),
    (6, 65, 43, "Hades"),
    (3, 75, 68, "Minecraft"),
    (1, 90, 57, "Stardew Valley"),
)
GAMES = {"Just Chatting": "509658", "Minecraft": "27471", "Stardew Valley": "490744", "Hades": "501323"}
VIEWERS = (
    "MapleSyrup", "pixel_panda", "BiscuitBard", "LunaMoth", "water_lily", "AriPlays",
    "GreenTea", "CozyComet", "NightOwl", "TinyDragon", "echo_echo", "PumpkinPal",
    "Pinecone", "NeonNoodle", "RiverOtter", "PuddleDuck", "MoonRabbit", "Pico",
    "OceanBloom", "BananaBread", "Starling", "sky_writer", "Tangerine", "SaltyMango",
)
REWARDS = {
    "check": ("Check in", 1),
    "water": ("Hydrate", 150),
    "stretch": ("Stretch break", 350),
    "hat": ("Wear the frog hat", 2500),
    "pet": ("Pet cam", 800),
}


def _iso(at):
    return at.isoformat() + "Z"


def _redeem(harness, at, viewer, reward_id, days_ago, missing=False):
    title, cost = REWARDS[reward_id]
    if reward_id == "water" and days_ago >= 8:
        title, cost = "Sip of water", 100
    payload = dict(kind="redeem", at=_iso(at), viewer_id=str(2100 + viewer),
                   user_name=VIEWERS[viewer], reward_id=reward_id, reward_title=title)
    if not missing:
        payload["cost"] = cost
    harness.event(payload)
    return payload.get("cost")


def _broadcast(harness, start, days, minutes, audience, game):
    rng = Random(days)
    viewers = rng.sample(range(len(VIEWERS)), 5 + audience // 6)
    # The oldest stream predates sampling and price collection. Two later
    # streams have missing audience observations while EventSub keeps working.
    # The 20-minute outage includes a full missing quarter-hour on the chart.
    gap = {40: range(minutes), 19: range(15, 35), 1: range(60, 72)}.get(days, ())
    samples = viewer_minutes = events = observed_events = points = unknown = 0
    at = start
    harness.twitch_stream_id = f"broadcast-{days}"
    harness.event(dict(kind="online", at=_iso(at)))
    session_id = harness.db.get_active_session("9001")["id"]
    for minute in range(minutes):
        if days == 1 and minute == 36:
            # Real EventSub transitions must merge into two distinct segments.
            harness.event(dict(kind="offline", at=_iso(at)))
            at += timedelta(minutes=7)
            harness.twitch_stream_id += "-reconnect"
            harness.event(dict(kind="online", at=_iso(at)))
            if harness.db.get_active_session("9001")["id"] != session_id:
                raise AssertionError("Reconnect created a second broadcast")

        category = "Just Chatting" if minute < 12 else game
        if days == 6 and 22 <= minute < 34:
            category = None
        count = round(audience * (.65 + .55 * sin(pi * minute / minutes))) + rng.randint(-4, 4)
        if days == 25 and minute == 0:
            count = 0  # A measured zero still contributes to coverage.
        harness.twitch_sample = {} if minute in gap else dict(
            viewer_count=count, game_id=GAMES.get(category), game_name=category)
        # Poll after the online event's 30-second cache has expired.
        harness.now = at + timedelta(seconds=35)
        harness.live_status.refresh_cycle(["9001"])
        if minute not in gap:
            samples += 1
            viewer_minutes += count

        if minute < len(viewers):
            viewer, reward = viewers[minute], "check"
        elif minute % 3 == 0:
            viewer = rng.choice(viewers)
            reward = rng.choice(["water", "water", "stretch", "hat", "pet" if days >= 8 else "stretch"])
        else:
            reward = None
        if reward:
            cost = _redeem(harness, at + timedelta(seconds=45), viewer, reward, days,
                           missing=days == 40 or (days in (1, 13) and minute == 18))
            events += 1
            observed_events += minute not in gap
            points += cost or 0
            unknown += cost is None
        at += timedelta(minutes=1)
    harness.event(dict(kind="offline", at=_iso(at)))
    expected = dict(session_id=session_id, started_at=_iso(start), ended_at=_iso(at),
                    segments=2 if days == 1 else 1, live_minutes=minutes, sample_count=samples,
                    viewer_minutes=viewer_minutes, total_events=events, observed_events=observed_events,
                    known_points=points if events > unknown else None, unknown_cost_events=unknown)
    # The worker catches storage errors by design. Check the actual rows so a
    # broken collector cannot silently turn into a convincing empty preview.
    saved, = harness.sql("""
        SELECT (SELECT COUNT(*) FROM stream_segments WHERE session_id=s.id) AS segments,
               (SELECT COUNT(*) FROM stream_samples WHERE session_id=s.id) AS sample_count,
               (SELECT COALESCE(SUM(viewer_count),0) FROM stream_samples WHERE session_id=s.id) AS viewer_minutes,
               COUNT(r.event_id) AS total_events, SUM(r.reward_cost) AS known_points,
               COUNT(r.event_id)-COUNT(r.reward_cost) AS unknown_cost_events
        FROM stream_sessions s LEFT JOIN redemptions r ON r.session_id=s.id AND r.twitch_user_id=s.twitch_user_id
        WHERE s.id=%s AND s.twitch_user_id='9001' AND s.ended_at=%s GROUP BY s.id
    """, (session_id, at))
    if any(expected[key] != value for key, value in saved.items()):
        raise AssertionError(f"Unexpected broadcast data: {expected} vs {saved}")
    return expected


def seed(harness: Harness):
    """Return JSON-friendly fixture expectations, with newest broadcasts first."""
    if harness.settings["host"] != "127.0.0.1" or not harness.database.startswith("streak_e2e_"):
        raise ValueError("Use a disposable local E2E harness")
    if (harness.sql("SELECT id FROM stream_sessions WHERE twitch_user_id='9001' LIMIT 1")
            or harness.sql("SELECT event_id FROM redemptions WHERE twitch_user_id='9001' LIMIT 1")):
        raise ValueError("Seed a fresh or reset harness")
    now = harness.sql("SELECT UTC_TIMESTAMP() AS now")[0]["now"]
    harness.rewards.extend(dict(id=key, title=title, cost=cost)
                           for key, (title, cost) in REWARDS.items() if key not in ("check", "pet"))
    sessions = []
    for days, minutes, audience, game in BROADCASTS:
        # One stream crosses a UTC day boundary for custom calendar reports.
        start = (now - timedelta(days=days)).replace(hour=23 if days == 13 else 19, minute=30, second=0)
        sessions.append(_broadcast(harness, start, days, minutes, audience, game))
    _redeem(harness, harness.now + timedelta(minutes=15), 1, "water", 1)
    unlinked = harness.sql("""
        SELECT reward_cost FROM redemptions WHERE twitch_user_id='9001' AND session_id IS NULL
    """)
    if unlinked != [{"reward_cost": 150}]:
        raise AssertionError("Expected one priced, unlinked offline redemption")
    harness.twitch_sample = {}
    harness.advance(_iso(now))
    if harness.live_status.get_status("9001")["live"] is not False:
        raise AssertionError("Expected an offline channel after replay")
    return dict(broadcaster_id="9001", login="e2e_streamer", token="local-e2e-token", now=harness.iso(),
                sessions=sessions[::-1], unlinked_events=len(unlinked), unlinked_points=150)


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    local = Harness()
    try:
        result = seed(local)
        result.pop("token")
        print(json.dumps(result, indent=2))
    finally:
        local.close()
