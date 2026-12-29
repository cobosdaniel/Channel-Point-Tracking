# Channel Points Tracker

A Twitch channel points redemption tracker and analytics dashboard for streamers. Monitor viewer redemptions in real time, track engagement streaks, and view leaderboards — all in one place.

## Features

- **Live Redemption Feed** — real-time feed of channel point redemptions via Twitch EventSub WebSocket
- **Private redemption history** — search all saved redemptions by viewer, reward, calendar date or stream from the dashboard
- **Leaderboards** — top 20 viewers ranked by redemption count per reward
- **Watch Streaks** — one check-in per qualifying broadcast, with free or Channel Points recovery for a tracked loss
- **Stream Schedule** — configure scheduled streaming days and time windows; bonus broadcasts count without penalizing absent viewers
- **Twitch OAuth** — login with your Twitch account, no passwords
- **Public Streamer Pages** — every streamer gets a public page at `/:login` (e.g. `/fwitz`) showing their leaderboard, redemption tracker, and watch streaks — no login required to view. Use the "Look up a streamer" search on the home page, or link directly.

## Tech Stack

| Layer | Technology |
|---|---|
| Frontend | React 18 + TypeScript, Vite, Material UI |
| Backend | FastAPI (Python), Uvicorn |
| Database | MySQL |
| Realtime | Twitch EventSub WebSocket |
| Hosting | Railway (backend + DB), Vercel (frontend) |

## How It Works

1. Streamer logs in via Twitch OAuth
2. A tracker thread connects to Twitch EventSub and listens for redemptions, stream online, and stream offline events
3. Redemptions are saved to the database and pushed to the frontend via WebSocket
4. Check-ins count once a broadcast reaches ten minutes of actual live time. Scheduled absences are settled after the thirty-minute reconnect window closes.

## Private dashboard

Home, About, Contact and Dashboard stay in the header while you’re signed in. Use the sidebar to switch dashboard pages. On screens narrower than 1200 pixels, those links appear in a row above the report.

| Page | What you can do |
|---|---|
| Overview <code>/dashboard</code> | Review the current or latest stream, the latest 50 redemptions and the reward tracker. Expand rankings to see up to 20 viewers. |
| Analytics <code>/dashboard/analytics</code> | Compare activity over time, switch between a stream chart and a list, open filtered History, and download a CSV. |
| History <code>/dashboard/history</code> | Search saved events, group by viewer and copy the full set of matching names. |
| Settings <code>/dashboard/settings</code> | Configure points, the streak reward and the stream schedule. |

Analytics defaults to the last 30 calendar days including today. Calendar reports compare with the preceding period of equal length in the displayed timezone. **All time** and **Stream** show totals without a calendar comparison. The latest completed stream card always compares against up to five earlier completed streams, regardless of the filter.

Date ranges include events without a stream. Per-stream averages use only linked events and include quiet streams. Events without a Twitch viewer ID contribute to redemption counts only. Select a stream to review its whole broadcast, including activity across midnight. Select a reward to keep the report's period and reward ID. **Back to Analytics** preserves the report during navigation. **Export CSV** includes the summary and every stream and reward in the report, including rows outside the current chart page.

### Community insights

**Analytics → Community** uses the selected period and the channel's recorded history. The four views cover the following questions.

- **Redeemers** counts each known Twitch ID once. Returning redeemers had a recorded event before the selected period or stream started. All time has no earlier baseline. The highlights summarize recorded activity without estimating audience size.
- **Check-ins** use the currently configured reward ID. Repeat participants checked in on an earlier distinct broadcast. Beyond check-in counts participants who used another reward on the same broadcast. These measure recorded participation, independent of streak eligibility.
- **Reward overlap** ranks up to ten reward pairs by distinct shared redeemers in the selection. The reward breakdown also counts viewers who used each reward more than once.
- **Activity heatmap** groups events by elapsed live time in 15-minute intervals. Recorded reconnect gaps are removed. Events without an identifiable interval stay in totals and History. The heatmap lists how many it excluded.
- **Compare streams** loads any two full broadcasts side by side across all dates. The main filter still controls the rest of the report and its CSV. Exports include participation counts, repeated use, the displayed overlap ranking and all available activity intervals.

### Audience and channel points

In **Analytics → Audience**, use the same date or stream selector as Community. Select a stream bar and **Open timeline** to see its activity in 15-minute UTC intervals. Times display in the report timezone. Very long blank intervals over a week are grouped to keep older reports manageable.

- **Coverage** divides sampled time by confirmed live time. Each viewer count represents its UTC minute, clipped to the selected dates and actual live segments. Disconnects do not count toward live time. Missing samples leave gaps. A measured zero counts toward coverage.
- **Average viewers** weights observations by duration. **Peak viewers** is the highest sampled value. Viewer-hours sum concurrent viewers multiplied by the observed time in hours. Rates per 100 viewer-hours use only redemptions during those same observed intervals. They do not measure unique viewers or conversion.
- **Categories** groups observed activity by category ID, including an unknown group. Compare average viewers, viewer-hours, redemptions per observed hour and redemptions per 100 viewer-hours.
- **Points spent** adds the original recorded price on each redemption. The report includes unlinked events, so its total can exceed the sum of its streams. Missing prices are counted separately. The amounts do not account for later refunds.

**Community → Compare streams** includes these measures for both broadcasts. **Export CSV** includes observed time, known and unknown costs, categories and timeline intervals across the full selection.

## Live status

The dashboard and public page verify current status with Twitch rather than treating an open historical broadcast row as proof that the channel is live. Status refreshes on page load, every thirty seconds, and when the page regains focus. The backend shares a per-channel request within each process and caches successful observations for thirty seconds; failed checks are cached for five seconds. Missing authorization, Twitch errors and browser request timeouts display **Status unavailable**, not a stale LIVE badge or a false offline claim. Leaderboards remain visible.

The background worker checks current status before extending open live-time intervals. An offline or mismatched observation immediately changes display status but gives delayed EventSub events ninety seconds to supply the exact boundary. Normal reconnects still use their actual segment timestamps. When a contradictory observation persists beyond that grace period, the old accounting row is retained as uncertain and excluded from new accounting; no end time, missed-stream penalty or historical live time is invented. Existing streak totals remain intact. Tracker gaps with unknowable boundaries use the correction workflow below. A transient unknown response alone does not quarantine history, and pending check-ins can resume when matching live evidence returns.

The isolated live-status browser checks are in `frontend/tests/e2e_live_status.py`; run them against the local test servers described below. They simulate Twitch status changes and failures and do not contact production.

### Analytics collection

The status worker uses verified Twitch observations to save concurrent viewers, category ID and category name in `stream_samples` at most once per session per UTC minute. Only the latest tracked broadcast with a matching open segment is eligible. Offline periods and missing observations leave gaps. The first delivery of each redemption records its reward price in `redemptions.reward_cost` when available. Older rows remain unknown.

### Private redemption history

Open **Recent Redemptions → View history** on your dashboard. The live feed keeps its latest 50 entries. History searches all events saved for your channel. Use **Refresh** to include new arrivals while reviewing results.

- Type part of a recorded viewer name for a case-insensitive search. An underscore matches an underscore. Select a suggestion to search by Twitch ID across name changes.
- Search by a reward's current or previous recorded title and select its ID. Retired rewards stay available.
- **This stream** and **Past stream** use the broadcast linked to each event, including broadcasts crossing midnight. **Today** and **Custom dates** use the displayed channel timezone or your browser timezone if the channel has none. Both date endpoints are inclusive. Events without a stream link still appear in calendar and all-time searches.
- **Viewers** groups matching events by Twitch ID. **Copy names** includes the most recent matching name per ID across all pages. **Redemptions** lists individual events newest first. The status is the one recorded when the redemption arrived. Later fulfillment changes are not tracked.

## Broadcast and streak rules

Reconnects less than thirty minutes apart form one broadcast. A gap of exactly thirty minutes starts a separate broadcast. Only actual live intervals contribute to the ten-minute minimum; reconnect downtime does not count. Check-ins made before qualification are retained and count once that broadcast qualifies. Two separate qualifying broadcasts can both count on the same calendar day.

A qualifying broadcast is scheduled when its live time overlaps the streamer's configured schedule. Missing it can break a viewer's streak only after its reconnect window closes. Bonus broadcasts add one check-in without penalizing viewers who miss them. A canceled schedule slot or a broadcaster who never goes live does not break viewer streaks. For compatibility, a channel with no configured schedule treats every qualifying broadcast as scheduled.

Existing streak totals carry forward when these rules are enabled; historical sessions are not replayed. A legacy broadcast already open during the change keeps its attendance credits without retrospective penalties; the new rules begin with the next fresh broadcast. If a tracker outage or a very late event leaves an already-finalized broadcast incomplete, use the correction request flow below rather than replaying historical streaks automatically.

## Stream corrections

Streamers can open **Watch Streaks → Request a correction** on their dashboard. They can report a missed stream or a streak error and see the review decision in the same dialog.

Reviewers use the backend's configured database access. Run these commands from `backend/app`.

```sh
python review_stream_corrections.py list
python review_stream_corrections.py show 42 --viewer example_viewer
python review_stream_corrections.py approve 42 --reviewer operator-name --note "Restored verified streaks." --changes correction.json
python review_stream_corrections.py reject 43 --reviewer operator-name --note "Could not verify the stream from the supplied details."
```

Use a verified `stream` interval for a missing session and a `streaks` list for viewers whose current streaks need correcting. An approval accepts either or both. For each viewer, use the ID, current streak and last session ID from `show`. A viewer with no last session uses `null`.

```json
{
  "stream": { "started_at": "2026-12-01T21:00:00Z", "ended_at": "2026-12-01T23:00:00Z" },
  "streaks": [
    { "viewer_id": "123", "expected_current": 0, "expected_last_session_id": 87, "corrected_current": 7 }
  ]
}
```

A verified historical session appears in stream analytics. Streaks change only for the viewers included in the approval, since a missed stream has incomplete attendance data. Approvals preserve each viewer's existing longest streak unless the corrected current streak exceeds it. If a viewer's recorded current streak or last session changed during review, the entire approval stays pending for re-verification. The audit record contains the reviewer, decision time, note and applied changes.

## Viewer streak restoration

Open **Watch Streaks → Streak restoration** to create or manage the Twitch Channel Points reward. Reconnect Twitch if the app needs reward management permission. Set a fixed point cost per redemption. The dashboard suggests 1,000 points and the reward starts disabled until enabled.

A viewer can recover for free by checking in at the next qualifying scheduled broadcast within seven days of the original loss. A lost streak of eight becomes nine, including that broadcast's check-in. Missing that next scheduled broadcast closes the free option. Bonus broadcasts do not consume the next scheduled opportunity.

Alternatively, the viewer can redeem the Channel Points reward while the broadcaster is live or offline within seven days of the original loss. This restores eight to eight and does not add another check-in. Already-earned progress is not reduced, and check-ins earned while a points restoration is pending still count. Free and points recovery share one opportunity for the same loss; neither retries nor later missed broadcasts extend its original seven-day clock. Earlier losses without a recorded timestamp are ineligible. Ineligible points requests are canceled through Twitch to refund the points.

Leave the reward in Twitch's request queue and let Fwitz process it. Fwitz listens for redemptions and polls the queue for any missed events. The restoration reward is independent of check-in and placement rewards. Turn off the Twitch reward and let pending requests finish before deleting your Fwitz account.

## Project Structure

```
Channel_Points/
├── docker-compose.yml         # Local MySQL for development
├── backend/
│   ├── schema.sql              # Local-dev schema (see Local Development below)
│   └── app/
│       ├── main.py               # FastAPI app, auth endpoints, WebSocket
│       ├── db.py                 # Database queries
│       ├── track_redemption.py   # Twitch EventSub listener & streak logic
│       └── tracker_manager.py   # Thread manager for per-streamer trackers
└── frontend/
    └── fwitz_channel_points/
        └── src/
            ├── App.tsx
            └── pages/
                └── Dashboard.tsx
```

## Local Development

Run the whole stack locally against a local database, instead of pushing to `main`/`dev` just to test something on Railway.

### 1. Start the local database

```
docker compose up -d
```

This starts a MySQL container on `localhost:3307` (not the default 3306, so it won't collide with a MySQL you already have running) and initializes it from `backend/schema.sql` on first boot.

History requires MySQL 8.0.13 or newer for expression defaults. On an existing database, startup adds a UTC insertion timestamp (`redemptions.recorded_at`) and an index on channel, viewer and redemption time. The first upgrade can rebuild a large redemptions table. Historical event times remain unchanged.

> `schema.sql` is reverse-engineered from the queries in `db.py` — there's no migration file, since the production tables on Railway were created by hand. It's enough to run the app locally; it's not guaranteed to be byte-for-byte identical to production.

### 2. Backend

```
cd backend/app
pip install -r requirements.txt
cp db.env.example db.env                  # fill in TOKEN_ENCRYPTION_KEY (see comments in the file)
cp user_oauth.env.example user_oauth.env  # fill in your Twitch Client ID/Secret
uvicorn main:app --reload --port 8000
```

Before this works you need to add `http://localhost:8000/auth/twitch/callback` as a second OAuth Redirect URL on your Twitch app at [dev.twitch.tv/console/apps](https://dev.twitch.tv/console/apps) — Twitch apps support multiple redirect URLs, so your production one keeps working too.

### 3. Frontend

```
cd frontend/fwitz_channel_points
npm install
npm run dev
```

By default `npm run dev` points at the live Railway backend (`.env.development`, committed). **To cycle into the local backend instead:**

```
cp .env.development.local.example .env.development.local
```

Vite gives `.env.development.local` priority over `.env.development`, and it's gitignored — so switching back to Railway is just deleting that one file. Nothing else changes.

### Notes

- The EventSub tracker runs as a background thread inside the backend process itself — no separate service to start.
- Testing the full Twitch redemption flow requires going live and redeeming channel points on your own channel. The automated tests below verify broadcast and recovery rules without contacting Twitch.
- `BACKEND_INTERNAL_URL` in `user_oauth.env.example` is important: without it, the local tracker thread reports events to the *production* backend instead of your local one.

### Local analytics simulator

Use a local MySQL server as described below and run `npm ci` in `frontend/fwitz_channel_points` first. From the repository root run `python backend/tests/phase4_preview.py` and open [the simulated dashboard](http://127.0.0.1:15177/dashboard/analytics). The preview builds the frontend in a temporary folder, signs in as a fake streamer, serves only local read requests and uses a new disposable schema. Stop with Ctrl+C to remove that schema.

The replay generates eight streams relative to today, including a reconnect, a stream crossing midnight, a legacy stream without samples, missing observations, a measured zero, a retired reward, changed prices and an unlinked redemption. Select **30 days** for the main demo or **All time** to include the legacy stream.

Run `python backend/tests/phase4_e2e.py` against local MySQL to check the API against raw records. With the preview running, use `python frontend/tests/phase4_browser.py` to verify the rendered charts, comparisons, filters and downloaded CSV. Set `STYLE_SCREENSHOTS` to a local folder to save screenshots. Both scripts use the same test dependencies as the checks below.

### Streak rule verification

Run offline backend checks with `python -m unittest discover -s backend/tests -v`. The MySQL integration suite is opt-in: set `STREAK_TEST_MYSQL_PORT`, and optionally `STREAK_TEST_MYSQL_USER` and `STREAK_TEST_MYSQL_PASSWORD`, for your local test database before running the same command. It connects only to `127.0.0.1`, creates a randomly named test database, and removes that database afterward; it does not read `db.env`. Leave the port unset to skip those integration tests. Frontend checks are `npm run build` and `npm run lint` from `frontend/fwitz_channel_points`.

### Check-in and recovery end-to-end checks

With the local Compose MySQL container running, `python backend/tests/api_e2e.py` exercises the real FastAPI routes through ASGI TestClient, EventSub callbacks, database persistence, recovery processing, and WebSocket notifications. Twitch delivery and reward responses are simulated. The harness uses its own disposable schema and reads the local Compose database settings; it does not use production configuration.

For the rendered browser journeys, install Playwright (`python -m pip install playwright` and `python -m playwright install chromium`), then start these in separate terminals:

```powershell
# Repository root: isolated local backend, with simulated Twitch and clock controls.
python backend/tests/e2e_server.py
```

```powershell
# frontend/fwitz_channel_points: explicitly target the isolated backend.
$env:VITE_API_URL = "http://127.0.0.1:18000"
node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 15173 --strictPort
```

Run `python frontend/tests/e2e_browser.py` from the repository root. This uses real browser HTTP and WebSocket connections to the local servers, checks rendered outcomes, blocks external HTTP traffic, and saves evidence under `output/e2e`. Stop the two local servers afterward; the backend harness removes its disposable schema on graceful shutdown. The existing Compose database and container are retained. These checks do not verify live Twitch OAuth, EventSub delivery, or actual Channel Points charges/refunds.

Run `python frontend/tests/history_browser.py` with the same local servers to check dashboard navigation, chart and reward drilldowns, CSV export, history filters, pagination, full-list copying, refresh during live events and the mobile layout. For the standalone analytics, filter and timezone tests, run `node --experimental-strip-types --test tests/*.test.mjs` from `frontend/fwitz_channel_points` with Node 22.6 or newer.

Run `python backend/tests/live_status_e2e.py` for the combined API and live-status regressions. With both local servers running, run `python frontend/tests/e2e_live_status.py` and `python frontend/tests/site_style_browser.py` sequentially. Set `STYLE_SCREENSHOTS` to a local folder to capture the desktop and phone views during the style checks.

## API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| GET | `/auth/twitch/login` | Start Twitch OAuth flow |
| GET | `/auth/twitch/callback` | OAuth callback |
| POST | `/auth/logout` | Clear session |
| GET | `/api/redemptions` | Recent redemptions (last 50) |
| GET | `/api/redemptions/history` | Private filtered viewers, events or complete name list, scoped to the authenticated channel |
| GET | `/api/redemptions/history/options` | Private recorded rewards, stream sessions and effective timezone |
| GET | `/api/redemptions/history/viewers?q=` | Private viewer name and ID suggestions |
| GET | `/api/analytics/summary` | Private date or stream report with comparison, stream counts, historical rewards and community insights |
| GET | `/api/analytics/recap` | Live or latest stream with redemption, unique viewer and check-in counts |
| GET | `/api/leaderboard` | Top viewers by redemption count |
| GET | `/api/streaks` | Top viewers by streak |
| GET | `/api/streak-schedule` | Get streaming schedule |
| POST | `/api/streak-schedule` | Save streaming schedule |
| WS | `/ws` | Real-time event stream |
| GET | `/api/public/streamers?q=` | Public: login autocomplete for the streamer-lookup search (prefix match, min 2 chars) |
| GET | `/api/public/{login}/status` | Public: whether a streamer is currently live |
| GET | `/api/public/{login}/points-leaderboard` | Public: viewer leaderboard by total points |
| GET | `/api/public/{login}/rewards` | Public: list of tracked rewards |
| GET | `/api/public/{login}/leaderboard` | Public: top viewers for a given reward |
| GET | `/api/public/{login}/streaks` | Public: watch streak leaderboard |
