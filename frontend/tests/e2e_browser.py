"""Local browser integration against backend/tests/e2e_server.py and Vite.

Install: python -m pip install playwright; python -m playwright install chromium
Run the isolated backend harness on 18000 and Vite on 15173 with
VITE_API_URL=http://127.0.0.1:18000, then python frontend/tests/e2e_browser.py.
No real Twitch credentials or production services are used.
"""
import json
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright, expect

API = "http://127.0.0.1:18000"
UI = "http://127.0.0.1:15173"
OUT = Path(__file__).resolve().parents[2] / "output" / "e2e"


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(viewport={"width": 1440, "height": 1100})
        errors, forbidden, sockets, failures, http_errors = [], [], [], [], []

        def guard(route):
            url = urlparse(route.request.url)
            if url.hostname in ("127.0.0.1", "localhost"):
                route.continue_()
            elif url.scheme in ("data", "blob"):
                route.continue_()
            else:
                forbidden.append(route.request.url)
                route.fulfill(status=204, body="")

        context.route("**/*", guard)
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
        page.on("requestfailed", lambda request: failures.append({"url": request.url, "error": request.failure}))
        page.on("websocket", lambda ws: sockets.append(ws.url))
        page.on("response", lambda response: http_errors.append({"url": response.url, "status": response.status}) if response.status >= 400 else None)

        def post(path, body):
            response = context.request.post(API + path, data=body)
            assert response.ok, (path, response.status, response.text())
            return response.json()

        def event(kind, at, **extra):
            return post("/__test/event", {"kind": kind, "at": at, "viewer_id": "1001", "user_name": "Viewer", **extra})

        def advance(at):
            return post("/__test/advance", {"at": at})

        def streak(value):
            try:
                expect(page.get_by_text(f"current: {value}", exact=True)).to_be_visible(timeout=10000)
            except AssertionError:
                print(json.dumps({"errors": errors, "failures": failures, "forbidden": forbidden}, indent=2))
                raise

        def reset():
            seed = post("/__test/reset", {"current_streak": 8})
            page.add_init_script("localStorage.setItem('session_token', " + json.dumps(seed["token"]) + ")")
            page.goto(UI + "/dashboard")
            streak(8)
            page.wait_for_function("() => document.querySelector('main') !== null")
            # Readiness comes from the actual browser socket, not a timing delay.
            assert any("/ws?user_id=9001" in url for url in sockets), sockets
            return seed

        # Early check-in is pending, then worker notification updates the real UI.
        seed = reset()
        response = context.request.post(API + "/api/streak-schedule", data={
            "scheduled_days": [{"day": "Mon", "start": "12:05", "end": "13:00"}], "timezone": "UTC"
        }, headers={"Authorization": "Bearer " + seed["token"]})
        assert response.ok, response.text()
        event("online", "2026-01-05T12:00:00Z")
        expect(page.get_by_text("bonus stream", exact=False)).to_be_visible()
        page.reload()
        expect(page.get_by_text("LIVE", exact=True)).to_be_visible()
        expect(page.get_by_text("bonus stream", exact=False)).to_be_visible()
        event("checkin", "2026-01-05T12:01:00Z", event_id="browser-pending")
        tracker_card = page.locator(".MuiPaper-root").filter(has=page.get_by_role("heading", name="Redemption Tracker", exact=True))
        points_card = page.locator(".MuiPaper-root").filter(has=page.get_by_role("heading", name="Leaderboard", exact=True))
        expect(tracker_card.get_by_text("Viewer", exact=True)).to_be_visible()
        expect(points_card.get_by_text("Viewer", exact=True)).to_be_visible()
        advance("2026-01-05T12:09:59Z")
        streak(8)
        advance("2026-01-05T12:10:00Z")
        streak(9)
        expect(page.get_by_text("bonus stream", exact=False)).not_to_be_visible()
        event("checkin", "2026-01-05T12:11:00Z", event_id="browser-repeat")
        streak(9)
        page.screenshot(path=str(OUT / "dashboard-qualified.png"), full_page=True)

        # A configured off-schedule broadcast is labeled bonus and cannot break 8.
        seed = reset()
        response = context.request.post(API + "/api/streak-schedule", data={
            "scheduled_days": [{"day": "Tue", "start": "", "end": ""}], "timezone": "UTC"
        }, headers={"Authorization": "Bearer " + seed["token"]})
        assert response.ok, response.text()
        event("online", "2026-01-05T12:00:00Z")
        expect(page.get_by_text("bonus stream", exact=False)).to_be_visible()
        event("offline", "2026-01-05T12:10:00Z")
        advance("2026-01-05T12:40:00Z")
        streak(8)
        event("online", "2026-01-05T13:00:00Z")
        event("checkin", "2026-01-05T13:01:00Z", event_id="browser-bonus")
        advance("2026-01-05T13:10:00Z")
        streak(9)

        # Original 8 is lost only after the reconnect window, then recovered to 9.
        reset()
        event("online", "2026-01-05T12:00:00Z")
        event("offline", "2026-01-05T12:10:00Z")
        advance("2026-01-05T12:39:59Z")
        streak(8)
        advance("2026-01-05T12:40:00Z")
        expect(page.get_by_text("No check-ins yet.", exact=True)).to_be_visible()
        event("online", "2026-01-05T13:00:00Z")
        event("checkin", "2026-01-05T13:01:00Z", event_id="browser-free")
        advance("2026-01-05T13:10:00Z")
        streak(9)
        page.screenshot(path=str(OUT / "dashboard-free-recovery.png"), full_page=True)
        page.goto(UI + "/e2e_streamer")
        streak(9)
        page.get_by_text("How watch streaks work", exact=True).click()
        expect(page.get_by_text("Recover for free by checking in", exact=False)).to_be_visible()
        page.screenshot(path=str(OUT / "public-free-recovery.png"), full_page=True)

        # Real settings API through UI, then offline Channel Points restoration.
        seed = reset()
        page.get_by_role("button", name="Streak restoration", exact=True).click()
        dialog = page.get_by_role("dialog")
        expect(dialog.get_by_label("Enable Twitch reward")).to_be_visible()
        dialog.get_by_label("Enable Twitch reward").check()
        dialog.get_by_label("Channel Points cost").fill("1200")
        dialog.get_by_role("button", name="Save", exact=True).click()
        expect(dialog.get_by_text("Twitch reward settings saved.", exact=True)).to_be_visible()
        page.screenshot(path=str(OUT / "recovery-settings.png"))
        dialog.get_by_role("button", name="Close", exact=True).click()
        event("online", "2026-01-05T12:00:00Z")
        event("offline", "2026-01-05T12:10:00Z")
        advance("2026-01-05T12:40:00Z")
        expect(page.get_by_text("No check-ins yet.", exact=True)).to_be_visible()
        event("recovery", "2026-01-05T12:41:00Z", event_id="browser-paid")
        advance("2026-01-05T12:41:01Z")
        streak(8)
        event("recovery", "2026-01-05T12:42:00Z", event_id="browser-paid-duplicate")
        advance("2026-01-05T12:42:01Z")
        streak(8)

        # Correction form persists through the actual API and survives reopening.
        page.get_by_role("button", name="Request a correction", exact=True).click()
        dialog = page.get_by_role("dialog")
        dialog.get_by_label("Stream start", exact=False).fill("2026-01-05T12:00")
        dialog.get_by_label("What happened?", exact=False).fill("Local browser E2E: tracker missed a qualifying broadcast; please review Viewer.")
        dialog.get_by_role("button", name="Submit for review", exact=True).click()
        expect(dialog.get_by_text("was submitted for review", exact=False)).to_be_visible()
        expect(dialog.get_by_text("Pending review", exact=False)).to_be_visible()
        page.screenshot(path=str(OUT / "correction-request.png"))
        dialog.get_by_role("button", name="Close", exact=True).click()
        page.get_by_role("button", name="Request a correction", exact=True).click()
        expect(page.get_by_role("dialog").get_by_text("Pending review", exact=False)).to_be_visible()
        page.get_by_role("dialog").get_by_role("button", name="Close", exact=True).click()
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(UI + "/e2e_streamer")
        streak(8)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "Mobile horizontal overflow"
        page.screenshot(path=str(OUT / "public-mobile.png"), full_page=True)

        report = {"passed": True, "console_errors": errors, "request_failures": failures,
                  "http_errors": http_errors,
                  "blocked_external_requests": forbidden, "websockets": sockets,
                  "scenarios": ["pending qualification", "live reload", "schedule window crossing", "live redemption aggregates", "check-in deduplication", "bonus no-show and check-in", "delayed loss", "free recovery", "public totals", "recovery settings", "offline paid recovery", "duplicate recovery", "correction submission", "mobile public layout"]}
        (OUT / "browser-results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        assert not errors, errors
        assert not http_errors, http_errors
        assert not [failure for failure in failures if failure["error"] != "net::ERR_ABORTED"], failures
        assert not [url for url in forbidden if "/api/" in url or "railway" in url], forbidden
        print(json.dumps(report, indent=2))
        browser.close()


if __name__ == "__main__":
    run()
