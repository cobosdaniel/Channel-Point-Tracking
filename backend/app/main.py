from dotenv import load_dotenv
load_dotenv("user_oauth.env")

from fastapi import FastAPI, Request, Response, HTTPException, Depends, status
from fastapi.responses import RedirectResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi import WebSocket, WebSocketDisconnect, Query
from pydantic import BaseModel, Field
from requests import RequestException
from starlette.concurrency import run_in_threadpool
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from db import (
    get_connection, upsert_streamer, save_tokens,
    get_streak_schedule, save_streak_schedule,
    get_viewer_streaks,
    save_session, get_session, delete_session,
    get_user_token_data, load_all_user_tokens,
    refresh_access_token,
    get_streak_reward, save_streak_reward,
    get_point_config, save_point_config, get_points_leaderboard,
    get_streamer_by_login, search_streamer_logins, get_active_session,
    get_redeemed_rewards,
    delete_streamer_account, delete_viewer_data,
    get_redemptions_per_stream, count_stream_sessions,
    get_redemption_counts_by_reward,
    touch_streamer_activity, is_tracking_enabled, set_tracking_enabled,
    disable_inactive_streamers,
)
import os
import logging
import secrets
import threading
import time

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
)
logger = logging.getLogger(__name__)
import httpx
from tracker_manager import start_tracker, stop_all_trackers, stop_tracker
from track_redemption import notify_backend
import analytics_summary
from live_status import prepare_report
import redemption_history
from stream_corrections import CorrectionConflict, CorrectionReport, list_reports, submit_report
from streak_recovery import (
    MANAGE_SCOPE, TwitchRecoveryError, configure_recovery_reward, disable_recovery_reward,
    get_recovery_reward_id, recovery_settings, run_recovery_worker,
)
from typing import Optional

for _var in ("TWITCH_CLIENT_ID", "TWITCH_CLIENT_SECRET", "TWITCH_REDIRECT_URI",
             "FRONTEND_BASE_URL", "INTERNAL_API_KEY"):
    assert os.getenv(_var), f"Missing required environment variable: {_var}"

app = FastAPI()
limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

TWITCH_CLIENT_ID     = os.environ["TWITCH_CLIENT_ID"]
TWITCH_CLIENT_SECRET = os.environ["TWITCH_CLIENT_SECRET"]
TWITCH_REDIRECT_URI  = os.environ["TWITCH_REDIRECT_URI"]
FRONTEND_BASE_URL    = os.getenv("FRONTEND_BASE_URL")
INTERNAL_API_KEY     = os.environ["INTERNAL_API_KEY"]

pending_states   = {}
exchange_tokens  = {}  # short-lived one-time tokens for iOS ITP cookie handoff
user_tokens      = {}  # in-memory cache; populated from DB on startup and on login


def get_user_tokens(twitch_user_id: str) -> dict | None:
    data = user_tokens.get(twitch_user_id)
    if data:
        return data
    data = get_user_token_data(twitch_user_id)
    if data:
        user_tokens[twitch_user_id] = data
    return data

AUTH_URL     = "https://id.twitch.tv/oauth2/authorize"
TOKEN_URL    = "https://id.twitch.tv/oauth2/token"
VALIDATE_URL = "https://id.twitch.tv/oauth2/validate"
REVOKE_URL   = "https://id.twitch.tv/oauth2/revoke"


class ConnectionManager:
    def __init__(self):
        self.active_connections = {}

    async def connect(self, websocket: WebSocket, user_id: str):
        await websocket.accept()
        if user_id not in self.active_connections:
            self.active_connections[user_id] = []
        self.active_connections[user_id].append(websocket)

    def disconnect(self, websocket: WebSocket, user_id: str):
        if user_id in self.active_connections:
            self.active_connections[user_id].remove(websocket)

    async def send_to_user(self, user_id: str, data: dict):
        user_id = str(user_id)
        if user_id not in self.active_connections:
            return
        for connection in self.active_connections[user_id][:]:
            try:
                await connection.send_json(data)
            except:
                self.active_connections[user_id].remove(connection)


manager = ConnectionManager()

app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_BASE_URL],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_current_user(request: Request):
    # Authorization header takes priority — iOS Safari blocks cross-origin Set-Cookie
    # so the frontend stores the token in localStorage and sends it here as a Bearer token.
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[len("Bearer "):]
    else:
        token = request.cookies.get("session_token")
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    row = get_session(token)
    if not row:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return row["twitch_user_id"]


# ── Redemptions ────────────────────────────────────────────────────────────────

@app.get("/api/redemptions")
@limiter.limit("60/minute")
async def get_redemptions(request: Request, user_id: str = Depends(get_current_user)):
    conn   = get_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT user_id, user_name, reward_title, redeemed_at, status
        FROM redemptions
        WHERE twitch_user_id = %s
        ORDER BY redeemed_at DESC
        LIMIT 50
    """, (user_id,))
    rows = cursor.fetchall()
    cursor.close()
    conn.close()
    return [
        {**r, "redeemed_at": r["redeemed_at"].isoformat() + "Z" if r["redeemed_at"] else None}
        for r in rows
    ]


def history_channel(response: Response, user_id: str = Depends(get_current_user)):
    response.headers["Cache-Control"] = "private, no-store"
    return user_id


@app.get("/api/redemptions/history")
@limiter.limit("60/minute")
def search_redemptions(
    request: Request,
    filters: redemption_history.HistoryFilter = Query(),
    user_id: str = Depends(history_channel),
):
    return redemption_history.search(user_id, filters)


@app.get("/api/redemptions/history/options")
@limiter.limit("60/minute")
def redemption_options(
    request: Request,
    browser_timezone: str | None = Query(default=None, max_length=128),
    user_id: str = Depends(history_channel),
):
    prepare_report(user_id)
    return redemption_history.options(user_id, browser_timezone)


@app.get("/api/redemptions/history/viewers")
@limiter.limit("120/minute")
def redemption_viewers(
    request: Request,
    q: redemption_history.ViewerText,
    user_id: str = Depends(history_channel),
):
    return redemption_history.viewers(user_id, q)


# ── Leaderboard ────────────────────────────────────────────────────────────────

@app.get("/api/leaderboard")
@limiter.limit("60/minute")
async def get_leaderboard(
    request: Request,
    reward_id: str,
    from_date: str | None = None,
    to_date:   str | None = None,
    user_id: str = Depends(get_current_user),
):
    conn   = get_connection()
    cursor = conn.cursor(dictionary=True)

    query  = "SELECT user_name, COUNT(*) AS count FROM redemptions WHERE twitch_user_id = %s AND reward_id = %s"
    params: list = [user_id, reward_id]

    if from_date:
        query += " AND redeemed_at >= %s"
        params.append(from_date)
    if to_date:
        query += " AND redeemed_at < DATE_ADD(%s, INTERVAL 1 DAY)"
        params.append(to_date)

    query += " GROUP BY user_name ORDER BY count DESC LIMIT 20"

    cursor.execute(query, params)
    rows = cursor.fetchall()
    cursor.close()
    conn.close()
    return rows


# ── Analytics ──────────────────────────────────────────────────────────────────

@app.get("/api/analytics/summary")
@limiter.limit("60/minute")
def analytics_report(
    request: Request,
    filters: analytics_summary.AnalyticsFilter = Query(),
    user_id: str = Depends(history_channel),
):
    prepare_report(user_id)
    return analytics_summary.summary(user_id, filters)


@app.get("/api/analytics/recap")
@limiter.limit("60/minute")
def overview_recap(request: Request, user_id: str = Depends(history_channel)):
    return analytics_summary.latest(user_id)


@app.get("/api/analytics/redemptions-per-stream")
@limiter.limit("60/minute")
async def redemptions_per_stream_endpoint(
    request: Request,
    limit: int = 20,
    offset: int = 0,
    from_date: str | None = None,
    to_date:   str | None = None,
    user_id: str = Depends(get_current_user),
):
    limit = max(1, min(limit, 100))
    offset = max(0, offset)
    rows = get_redemptions_per_stream(user_id, limit=limit, offset=offset, from_date=from_date, to_date=to_date)
    return {
        "streams": [
            {
                "session_id":       r["session_id"],
                "started_at":       r["started_at"].isoformat() + "Z" if r["started_at"] else None,
                "ended_at":         r["ended_at"].isoformat() + "Z" if r["ended_at"] else None,
                "redemption_count": int(r["redemption_count"]),
            }
            for r in rows
        ],
        "total":  count_stream_sessions(user_id, from_date=from_date, to_date=to_date),
        "offset": offset,
        "limit":  limit,
    }


@app.get("/api/analytics/reward-popularity")
@limiter.limit("60/minute")
async def reward_popularity_endpoint(
    request: Request,
    from_date: str | None = None,
    to_date:   str | None = None,
    user_id: str = Depends(get_current_user),
):
    rewards = await fetch_custom_rewards(user_id)
    counts = get_redemption_counts_by_reward(user_id, from_date=from_date, to_date=to_date)

    rows = [
        {
            "id":               r["id"],
            "title":            r["title"],
            "cost":             r.get("cost"),
            "is_enabled":       r.get("is_enabled"),
            "redemption_count": counts.get(r["id"], 0),
        }
        for r in rewards
    ]
    rows.sort(key=lambda r: r["redemption_count"], reverse=True)
    return rows


# ── Streaks — fast cached read ─────────────────────────────────────────────────

@app.get("/api/streaks")
@limiter.limit("60/minute")
async def get_streaks(
    request: Request,
    from_date: str | None = None,
    to_date:   str | None = None,
    user_id: str = Depends(get_current_user),
):
    rows = get_viewer_streaks(user_id, limit=20, from_date=from_date, to_date=to_date)

    return [
        {
            "user_name":      r["user_name"],
            "streak":         r["current_streak"],
            "longest_streak": r["longest_streak"],
            "updated_at":     r["updated_at"].isoformat() + "Z" if r["updated_at"] else None,
        }
        for r in rows
    ]


@app.delete("/api/viewers/{viewer_id}")
@limiter.limit("20/minute")
async def delete_viewer(request: Request, viewer_id: str, user_id: str = Depends(get_current_user)):
    """Erase a single viewer's redemption/streak history on this streamer's
    channel — for handling a viewer's own deletion request."""
    delete_viewer_data(user_id, viewer_id)
    return {"message": "Viewer data deleted"}

# ── Public (viewer-facing, no auth) ─────────────────────────────────────────────

def resolve_streamer(login: str) -> str:
    streamer = get_streamer_by_login(login)
    if not streamer:
        raise HTTPException(status_code=404, detail="Streamer not found")
    return streamer["twitch_user_id"]


@app.get("/api/public/streamers")
@limiter.limit("60/minute")
async def public_streamer_search(request: Request, q: str = ""):
    """Login autocomplete for the public streamer-lookup box. Returns nothing
    for very short queries so we're not just listing every streamer."""
    query = q.strip()
    if len(query) < 2:
        return []
    return search_streamer_logins(query)


@app.get("/api/public/{login}/points-leaderboard")
@limiter.limit("60/minute")
async def public_points_leaderboard(
    request: Request,
    login: str,
    from_date: str | None = None,
    to_date:   str | None = None,
):
    user_id = resolve_streamer(login)
    rows = get_points_leaderboard(user_id, from_date=from_date, to_date=to_date)
    return [
        {
            "user_name":     r["user_name"],
            "total_points":  float(r["total_points"]),
            "count_1st":     int(r["count_1st"]),
            "count_2nd":     int(r["count_2nd"]),
            "count_3rd":     int(r["count_3rd"]),
            "count_lurker":  int(r["count_lurker"]),
            "count_checkin": int(r["count_checkin"]),
        }
        for r in rows
    ]


@app.get("/api/public/{login}/rewards")
@limiter.limit("60/minute")
async def public_rewards(request: Request, login: str):
    user_id = resolve_streamer(login)
    return get_redeemed_rewards(user_id)


@app.get("/api/public/{login}/leaderboard")
@limiter.limit("60/minute")
async def public_leaderboard(
    request: Request,
    login: str,
    reward_id: str,
    from_date: str | None = None,
    to_date:   str | None = None,
):
    user_id = resolve_streamer(login)
    conn   = get_connection()
    cursor = conn.cursor(dictionary=True)

    query  = "SELECT user_name, COUNT(*) AS count FROM redemptions WHERE twitch_user_id = %s AND reward_id = %s"
    params: list = [user_id, reward_id]

    if from_date:
        query += " AND redeemed_at >= %s"
        params.append(from_date)
    if to_date:
        query += " AND redeemed_at < DATE_ADD(%s, INTERVAL 1 DAY)"
        params.append(to_date)

    query += " GROUP BY user_name ORDER BY count DESC LIMIT 20"

    cursor.execute(query, params)
    rows = cursor.fetchall()
    cursor.close()
    conn.close()
    return rows


@app.get("/api/public/{login}/streaks")
@limiter.limit("60/minute")
async def public_streaks(
    request: Request,
    login: str,
    from_date: str | None = None,
    to_date:   str | None = None,
):
    user_id = resolve_streamer(login)
    rows = get_viewer_streaks(user_id, limit=20, from_date=from_date, to_date=to_date)
    return [
        {
            "user_name":      r["user_name"],
            "streak":         r["current_streak"],
            "longest_streak": r["longest_streak"],
            "updated_at":     r["updated_at"].isoformat() + "Z" if r["updated_at"] else None,
        }
        for r in rows
    ]


@app.get("/api/public/{login}/status")
@limiter.limit("60/minute")
async def public_status(request: Request, login: str):
    user_id = resolve_streamer(login)
    from live_status import get_status
    return await run_in_threadpool(get_status, user_id)



# ── Rewards ─────────────────────────────────────────────────

async def fetch_custom_rewards(user_id: str) -> list[dict]:
    """Live custom-reward config from Twitch (id, title, cost, is_enabled),
    sorted by title. Shared by /api/rewards and the analytics endpoints."""
    user_data = get_user_tokens(user_id)

    if not user_data:
        raise HTTPException(status_code=404, detail="User data not found")

    access_token = user_data["access_token"]
    client_id = user_data["client_id"]

    async with httpx.AsyncClient(timeout=20) as client:
        res = await client.get(
            "https://api.twitch.tv/helix/channel_points/custom_rewards",
            params={"broadcaster_id": user_id},
            headers={
                "Client-ID": client_id,
                "Authorization": f"Bearer {access_token}",
            },
        )

        if res.status_code == 401:
            new_token = refresh_access_token(user_id)
            if not new_token:
                raise HTTPException(status_code=401, detail="Token expired and refresh failed")
            user_tokens[user_id] = {**user_data, "access_token": new_token}
            res = await client.get(
                "https://api.twitch.tv/helix/channel_points/custom_rewards",
                params={"broadcaster_id": user_id},
                headers={
                    "Client-ID": client_id,
                    "Authorization": f"Bearer {new_token}",
                },
            )

    if res.status_code != 200:
        raise HTTPException(status_code=res.status_code, detail=res.text)

    data = sorted(res.json().get("data", []), key=lambda r: r["title"].lower())

    return [
        {
            "id": r["id"],
            "title": r["title"],
            "cost": r.get("cost"),
            "is_enabled": r.get("is_enabled"),
        }
        for r in data
    ]


@app.get("/api/rewards")
@limiter.limit("60/minute")
async def get_rewards(request: Request, user_id: str = Depends(get_current_user)):
    recovery_reward = get_recovery_reward_id(user_id)
    return [reward for reward in await fetch_custom_rewards(user_id) if reward["id"] != recovery_reward]


# ── Streak Schedule ────────────────────────────────────────────────────────────

class ScheduleDay(BaseModel):
    day:   str
    start: Optional[str] = None
    end:   Optional[str] = None
    time:  Optional[str] = None  # legacy single-time, kept for back-compat

class StreakSchedulePayload(BaseModel):
    scheduled_days: list[ScheduleDay]
    timezone:       Optional[str] = None

@app.get("/api/point-config")
@limiter.limit("60/minute")
async def get_point_config_endpoint(request: Request, user_id: str = Depends(get_current_user)):
    return get_point_config(user_id)


class PointConfigPayload(BaseModel):
    reward_1st: Optional[str] = None
    reward_2nd: Optional[str] = None
    reward_3rd: Optional[str] = None
    reward_lurker: Optional[str] = None


@app.post("/api/point-config")
@limiter.limit("20/minute")
async def set_point_config_endpoint(
    request: Request,
    payload: PointConfigPayload,
    user_id: str = Depends(get_current_user),
):
    recovery_reward = get_recovery_reward_id(user_id)
    if recovery_reward and recovery_reward in payload.model_dump().values():
        raise HTTPException(status_code=422, detail="The recovery reward is reserved for streak restoration.")
    save_point_config(user_id, payload.reward_1st, payload.reward_2nd, payload.reward_3rd, payload.reward_lurker)
    return {"ok": True}


@app.get("/api/stream-corrections")
@limiter.limit("60/minute")
def get_stream_corrections(request: Request, user_id: str = Depends(get_current_user)):
    return list_reports(user_id)


@app.post("/api/stream-corrections", status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
def request_stream_correction(
    request: Request, report: CorrectionReport, user_id: str = Depends(get_current_user),
):
    try:
        request_id = submit_report(user_id, report)
    except CorrectionConflict as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"id": request_id, "status": "pending"}


class RecoveryRewardPayload(BaseModel):
    cost: int = Field(strict=True, ge=1, le=2147483647)
    enabled: bool


def recovery_http_error(exc):
    if isinstance(exc, TwitchRecoveryError):
        code = exc.status_code if exc.status_code < 500 else 502
        return HTTPException(status_code=code, detail=str(exc))
    return HTTPException(status_code=502, detail="Twitch could not be reached. Try again.")


@app.get("/api/streak-recovery")
@limiter.limit("30/minute")
def get_recovery_reward(request: Request, user_id: str = Depends(get_current_user)):
    try:
        return recovery_settings(user_id)
    except (TwitchRecoveryError, RequestException) as exc:
        raise recovery_http_error(exc) from exc


@app.put("/api/streak-recovery")
@limiter.limit("10/minute")
def put_recovery_reward(request: Request, payload: RecoveryRewardPayload, user_id: str = Depends(get_current_user)):
    try:
        return configure_recovery_reward(user_id, payload.cost, payload.enabled)
    except (TwitchRecoveryError, RequestException) as exc:
        raise recovery_http_error(exc) from exc


@app.get("/api/points-leaderboard")
@limiter.limit("60/minute")
async def points_leaderboard_endpoint(
    request: Request,
    from_date: str | None = None,
    to_date:   str | None = None,
    user_id: str = Depends(get_current_user),
):
    rows = get_points_leaderboard(user_id, from_date=from_date, to_date=to_date)
    return [
        {
            "user_name":     r["user_name"],
            "total_points":  float(r["total_points"]),
            "count_1st":     int(r["count_1st"]),
            "count_2nd":     int(r["count_2nd"]),
            "count_3rd":     int(r["count_3rd"]),
            "count_lurker":  int(r["count_lurker"]),
            "count_checkin": int(r["count_checkin"]),
        }
        for r in rows
    ]


@app.get("/api/streak-reward")
@limiter.limit("60/minute")
async def get_streak_reward_endpoint(request: Request, user_id: str = Depends(get_current_user)):
    return {"reward_id": get_streak_reward(user_id)}


class StreakRewardPayload(BaseModel):
    reward_id: str


@app.post("/api/streak-reward")
@limiter.limit("20/minute")
async def set_streak_reward_endpoint(
    request: Request,
    payload: StreakRewardPayload,
    user_id: str = Depends(get_current_user),
):
    if payload.reward_id == get_recovery_reward_id(user_id):
        raise HTTPException(status_code=422, detail="The recovery reward is reserved for streak restoration.")
    save_streak_reward(user_id, payload.reward_id)
    return {"ok": True, "reward_id": payload.reward_id}


@app.get("/api/streak-schedule")
@limiter.limit("60/minute")
async def get_schedule(request: Request, user_id: str = Depends(get_current_user)):
    sched = get_streak_schedule(user_id)
    return {"scheduled_days": sched["days"], "timezone": sched["timezone"]}

@app.post("/api/streak-schedule")
@limiter.limit("20/minute")
async def update_schedule(
    request: Request,
    payload: StreakSchedulePayload,
    user_id: str = Depends(get_current_user),
):
    # Normalise to either an all-day {day} entry or a full window {day, start, end}.
    # A half-filled window (only one time) is coerced to all-day.
    days = []
    for d in payload.scheduled_days:
        start = d.start or d.time  # accept legacy `time` as a start value
        if start and d.end:
            days.append({"day": d.day, "start": start, "end": d.end})
        else:
            days.append({"day": d.day})

    save_streak_schedule(user_id, days, payload.timezone)
    return {"ok": True, "scheduled_days": days, "timezone": payload.timezone}


# ── Auth ───────────────────────────────────────────────────────────────────────

def build_auth_url(scopes: list[str]) -> str:
    now = time.time()
    expired = [k for k, v in pending_states.items() if now - v["created"] > 600]
    for k in expired:
        del pending_states[k]

    state = secrets.token_urlsafe(32)
    pending_states[state] = {"created": now}
    scope_str = "%20".join(scopes)
    return (
        f"{AUTH_URL}?client_id={TWITCH_CLIENT_ID}"
        f"&redirect_uri={TWITCH_REDIRECT_URI}"
        f"&response_type=code"
        f"&scope={scope_str}"
        f"&state={state}"
    )

@app.get("/")
def root():
    return {"message": "FastAPI Twitch auth server is running"}

@app.get("/auth/twitch/login")
@limiter.limit("20/minute")
def twitch_login(request: Request):
    return RedirectResponse(build_auth_url(["channel:read:redemptions", MANAGE_SCOPE]))

@app.get("/auth/twitch/login-url")
@limiter.limit("20/minute")
def twitch_login_url(request: Request):
    # Returns the Twitch OAuth URL as JSON instead of redirecting.
    # The frontend navigates directly to Twitch, bypassing Safari's
    # bounce-tracking mitigation which blocks cross-site redirect chains.
    return JSONResponse({"auth_url": build_auth_url(["channel:read:redemptions", MANAGE_SCOPE])})

@app.post("/auth/logout")
@limiter.limit("20/minute")
def logout(request: Request):
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[len("Bearer "):]
    else:
        token = request.cookies.get("session_token")
    if token:
        row = get_session(token)
        if row:
            user_tokens.pop(row["twitch_user_id"], None)
        delete_session(token)
    response = JSONResponse({"message": "Logged out successfully"})
    response.delete_cookie(key="session_token", httponly=True, samesite="lax")
    return response

@app.get("/api/me")
@limiter.limit("60/minute")
async def me(request: Request, user_id: str = Depends(get_current_user)):
    user_data = get_user_tokens(user_id)
    if not user_data:
        raise HTTPException(status_code=404, detail="User data not found")
    return {"login": user_data.get("login"), "broadcaster_id": user_id}


@app.delete("/api/account")
@limiter.limit("5/minute")
async def delete_account(request: Request, user_id: str = Depends(get_current_user)):
    """Permanently delete the streamer's account and every row tied to their
    channel (tokens, redemptions, streaks, sessions, schedule/reward config)."""
    token_data = get_user_tokens(user_id)

    stop_tracker(user_id)
    try:
        await run_in_threadpool(disable_recovery_reward, user_id)
    except (TwitchRecoveryError, RequestException) as exc:
        logger.warning("Twitch recovery reward could not be disabled for %s: %s", user_id, exc)

    if token_data and token_data.get("access_token"):
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                await client.post(REVOKE_URL, params={
                    "client_id": token_data.get("client_id") or TWITCH_CLIENT_ID,
                    "token": token_data["access_token"],
                })
        except Exception as e:
            logger.warning("Twitch token revoke failed for %s: %s", user_id, e)

    delete_streamer_account(user_id)
    user_tokens.pop(user_id, None)

    response = JSONResponse({"message": "Account and all associated data deleted"})
    response.delete_cookie(key="session_token", httponly=True, samesite="lax")
    return response

@app.get("/auth/twitch/callback")
@limiter.limit("20/minute")
async def twitch_callback(
    request: Request,
    code:  str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    if error:
        raise HTTPException(status_code=400, detail=f"Twitch auth error: {error}")
    if not code or not state or state not in pending_states:
        raise HTTPException(status_code=400, detail="Invalid code or state")

    async with httpx.AsyncClient(timeout=20) as client:
        token_resp = await client.post(TOKEN_URL, params={
            "client_id":     TWITCH_CLIENT_ID,
            "client_secret": TWITCH_CLIENT_SECRET,
            "code":          code,
            "grant_type":    "authorization_code",
            "redirect_uri":  TWITCH_REDIRECT_URI,
        })
        token_resp.raise_for_status()
        token_json = token_resp.json()

        access_token  = token_json["access_token"]
        refresh_token = token_json.get("refresh_token")
        expires_in    = token_json.get("expires_in")

        validate_resp = await client.get(
            VALIDATE_URL,
            headers={"Authorization": f"OAuth {access_token}"},
        )
        validate_resp.raise_for_status()
        v = validate_resp.json()

    twitch_user_id = v.get("user_id")
    login          = v.get("login")
    client_id      = v.get("client_id")
    scopes         = v.get("scopes", [])

    if not twitch_user_id:
        raise HTTPException(status_code=500, detail="Token validated but no user_id returned")

    upsert_streamer(twitch_user_id=twitch_user_id, login=login, client_id=client_id)
    save_tokens(
        twitch_user_id=twitch_user_id, access_token=access_token,
        refresh_token=refresh_token, expires_in=expires_in, scopes=scopes,
    )

    user_tokens[twitch_user_id] = {
        "access_token":  access_token,
        "refresh_token": refresh_token,
        "expires_in":    expires_in,
        "scopes":        scopes,
        "client_id":     client_id,
        "login":         login,
    }

    touch_streamer_activity(twitch_user_id)
    if is_tracking_enabled(twitch_user_id):
        start_tracker({"twitch_user_id": twitch_user_id, "access_token": access_token,
                       "client_id": client_id, "login": login})
    del pending_states[state]

    # Use a short-lived exchange token instead of setting the cookie directly
    # during the redirect chain. iOS WebKit/ITP drops cookies set mid-redirect
    # from a cross-site OAuth flow. The frontend will call /auth/exchange to
    # trade this token for the real session cookie in a first-party fetch context.
    exchange_token = secrets.token_urlsafe(32)
    exchange_tokens[exchange_token] = {
        "twitch_user_id": twitch_user_id,
        "expires_at": time.time() + 120,
    }

    return RedirectResponse(url=f"{FRONTEND_BASE_URL}/dashboard?exchange_token={exchange_token}")

@app.post("/auth/exchange")
@limiter.limit("20/minute")
async def exchange_token_for_session(request: Request, token: str = Query(...)):
    entry = exchange_tokens.pop(token, None)
    if not entry or time.time() > entry["expires_at"]:
        raise HTTPException(status_code=400, detail="Invalid or expired exchange token")

    session_token = secrets.token_urlsafe(32)
    save_session(session_token, entry["twitch_user_id"])

    # Return the token in the body so iOS clients can store it in localStorage
    # and send it as an Authorization header — Safari ITP blocks cross-origin Set-Cookie.
    response = JSONResponse({"ok": True, "session_token": session_token})
    response.set_cookie(
        key="session_token", value=session_token,
        httponly=True, secure=True, samesite="none", max_age=24 * 3600,
    )
    return response


@app.get("/api/dashboard")
@limiter.limit("60/minute")
async def dashboard(request: Request, user_id: str = Depends(get_current_user)):
    user_data = get_user_tokens(user_id)
    if not user_data:
        raise HTTPException(status_code=404, detail="User data not found")

    # Opening the dashboard counts as activity for the inactivity auto-disable,
    # since a stored session can outlive the 3-month window without a fresh OAuth login.
    touch_streamer_activity(user_id)
    tracking_enabled = is_tracking_enabled(user_id)
    if tracking_enabled:
        _start_tracker_for(user_id, user_data)

    return {
        "login":            user_data.get("login"),
        "broadcaster_id":   user_id,
        "client_id":        user_data.get("client_id"),
        "scopes":           user_data.get("scopes", []),
        "tracking_enabled": tracking_enabled,
    }


# ── Tracking toggle ────────────────────────────────────────────────────────────

INACTIVITY_DAYS = 90
INACTIVITY_CHECK_INTERVAL = 24 * 3600

_inactivity_stop = threading.Event()
_recovery_stop = threading.Event()


def _start_tracker_for(user_id: str, user_data: dict):
    start_tracker({
        "twitch_user_id": user_id,
        "access_token":   user_data["access_token"],
        "client_id":      user_data["client_id"],
        "login":          user_data["login"],
    })


class TrackingPayload(BaseModel):
    enabled: bool


# Sync def so FastAPI runs it in a worker thread — stop_tracker joins the
# tracker thread and would otherwise block the event loop.
@app.post("/api/tracking")
@limiter.limit("20/minute")
def set_tracking(request: Request, payload: TrackingPayload, user_id: str = Depends(get_current_user)):
    user_data = get_user_tokens(user_id)
    if not user_data:
        raise HTTPException(status_code=404, detail="User data not found")

    set_tracking_enabled(user_id, payload.enabled)
    if payload.enabled:
        _start_tracker_for(user_id, user_data)
    else:
        stop_tracker(user_id)
    return {"tracking_enabled": payload.enabled}


def _disable_inactive_trackers():
    for uid in disable_inactive_streamers(INACTIVITY_DAYS):
        logger.info("Tracking auto-disabled for %s after %d days inactive", uid, INACTIVITY_DAYS)
        stop_tracker(uid)


def _inactivity_loop():
    while not _inactivity_stop.wait(INACTIVITY_CHECK_INTERVAL):
        try:
            _disable_inactive_trackers()
        except Exception:
            logger.exception("Inactivity check failed")


# ── WebSocket ──────────────────────────────────────────────────────────────────

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket, user_id: str = Query(None)):
    if not user_id:
        await websocket.close()
        return
    user_id = str(user_id)
    await manager.connect(websocket, user_id)
    logger.info("WS connected for user %s", user_id)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket, user_id)
        logger.info("WS disconnected for user %s", user_id)


# ── Internal push from tracker ─────────────────────────────────────────────────

def verify_internal_key(request: Request):
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer ") or auth[len("Bearer "):] != INTERNAL_API_KEY:
        raise HTTPException(status_code=401, detail="Unauthorized")

@app.post("/internal/event")
async def push_event(payload: dict, _: None = Depends(verify_internal_key)):
    broadcaster_id = str(payload["broadcaster_id"])
    event_type     = payload["event_type"]
    if event_type in ('stream_online', 'stream_offline'):
        from live_status import invalidate
        invalidate(broadcaster_id)
    data           = payload["data"]
    await manager.send_to_user(broadcaster_id, {"type": event_type, **data})
    return {"ok": True}


# ── Startup ────────────────────────────────────────────────────────────────────

@app.on_event("startup")
def startup_event():
    try:
        disable_inactive_streamers(INACTIVITY_DAYS)
    except Exception:
        logger.exception("Startup inactivity check failed")

    user_tokens.update(load_all_user_tokens())
    # The recovery worker reconciles current Twitch status before accounting.

    for uid, data in user_tokens.items():
        if data.pop("tracking_enabled", True):
            _start_tracker_for(uid, data)

    threading.Thread(target=_inactivity_loop, daemon=True).start()
    _recovery_stop.clear()
    threading.Thread(target=run_recovery_worker, args=(_recovery_stop, notify_backend), daemon=True).start()


@app.on_event("shutdown")
def shutdown_event():
    _inactivity_stop.set()
    _recovery_stop.set()
    stop_all_trackers(timeout=10)
