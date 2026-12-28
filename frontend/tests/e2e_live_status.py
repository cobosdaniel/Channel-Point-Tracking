"""Issue #65 real-browser regression suite against the isolated e2e_server.

Run backend/tests/e2e_server.py on18000, Vite on15173 with explicit
VITE_API_URL=http://127.0.0.1:18000, then python frontend/tests/e2e_live_status.py.
Only the Twitch boundary and browser polling clock are simulated.
"""
import json
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright, expect

API = "http://127.0.0.1:18000"
UI = "http://127.0.0.1:15173"
OUT = Path(__file__).resolve().parents[2] / "output" / "e2e-live-status"


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(viewport={"width": 1440, "height": 1000})
        errors, external, responses = [], [], []

        def guard(route):
            if urlparse(route.request.url).hostname in ("127.0.0.1", "localhost"):
                route.continue_()
            else:
                external.append(route.request.url)
                route.fulfill(status=204, body="")

        context.route("**/*", guard)

        def post(path, data):
            response = context.request.post(API + path, data=data)
            assert response.ok, (path, response.status, response.text())
            return response.json()

        seed = post("/__test/reset", {"current_streak": 8})
        context.add_init_script("localStorage.setItem('session_token', " + json.dumps(seed["token"]) + ")")

        def twitch(live):
            return post("/__test/twitch-status", {"live": live, "started_at": "2026-01-05T12:00:00Z", "stream_id": "status-stream"})

        def new_page(path):
            page = context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
            page.on("response", lambda response: responses.append({"url": response.url, "status": response.status}) if response.status >= 400 else None)
            page.clock.install()
            page.goto(UI + path)
            return page

        def badge(page, value):
            expect(page.get_by_text(value, exact=True)).to_be_visible(timeout=10000)
            for other in ("LIVE", "OFFLINE", "Status unavailable"):
                if other != value:
                    expect(page.get_by_text(other, exact=True)).not_to_be_visible()

        def poll(page):
            # Advance the real setInterval, without requiring a 30-second wall wait.
            page.clock.fast_forward(30_001)

        # A tracked online session is deliberately left open; Twitch says offline.
        post("/__test/event", {"kind": "online", "at": "2026-01-05T12:00:00Z"})
        twitch(False)
        dashboard = new_page("/dashboard")
        public = new_page("/e2e_streamer")
        badge(dashboard, "OFFLINE")
        badge(public, "OFFLINE")
        expect(dashboard.get_by_text("current: 8", exact=True)).to_be_visible()
        expect(public.get_by_text("current: 8", exact=True)).to_be_visible()

        # Missed online EventSub still converges on both already-open pages.
        twitch(True)
        poll(dashboard)
        poll(public)
        badge(dashboard, "LIVE")
        badge(public, "LIVE")
        dashboard.reload()
        public.reload()
        badge(dashboard, "LIVE")
        badge(public, "LIVE")
        dashboard.screenshot(path=str(OUT / "dashboard-live.png"), full_page=True)

        # Missed offline EventSub must clear stale LIVE on the next periodic poll.
        twitch(False)
        poll(dashboard)
        poll(public)
        badge(dashboard, "OFFLINE")
        badge(public, "OFFLINE")
        dashboard.reload()
        public.reload()
        badge(dashboard, "OFFLINE")
        badge(public, "OFFLINE")
        dashboard.screenshot(path=str(OUT / "dashboard-offline.png"), full_page=True)

        # Unknown Twitch state removes a previous live indication, without lying offline.
        twitch(True)
        dashboard.evaluate("window.dispatchEvent(new Event('focus'))")
        public.evaluate("window.dispatchEvent(new Event('focus'))")
        badge(dashboard, "LIVE")
        badge(public, "LIVE")
        twitch(None)
        poll(dashboard)
        poll(public)
        badge(dashboard, "Status unavailable")
        badge(public, "Status unavailable")
        expect(dashboard.get_by_text("current: 8", exact=True)).to_be_visible()
        expect(public.get_by_text("current: 8", exact=True)).to_be_visible()
        public.screenshot(path=str(OUT / "public-unknown.png"), full_page=True)
        dashboard.reload()
        public.reload()
        badge(dashboard, "Status unavailable")
        badge(public, "Status unavailable")

        # Focus retries independently of EventSub or a navigation/reload.
        twitch(False)
        dashboard.evaluate("window.dispatchEvent(new Event('focus'))")
        public.evaluate("window.dispatchEvent(new Event('focus'))")
        badge(dashboard, "OFFLINE")
        badge(public, "OFFLINE")
        public.set_viewport_size({"width": 390, "height": 844})
        assert public.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Mobile horizontal overflow"
        public.screenshot(path=str(OUT / "public-mobile-offline.png"), full_page=True)

        # A stalled HTTP request cannot leave LIVE displayed indefinitely.
        twitch(True)
        dashboard.evaluate("window.dispatchEvent(new Event('focus'))")
        badge(dashboard, "LIVE")
        stalled = []
        dashboard.route("**/api/public/e2e_streamer/status", lambda route: stalled.append(route))
        with dashboard.expect_request("**/api/public/e2e_streamer/status"):
            dashboard.evaluate("window.dispatchEvent(new Event('focus'))")
        dashboard.clock.fast_forward(10_001)
        badge(dashboard, "Status unavailable")
        expect(dashboard.get_by_text("current: 8", exact=True)).to_be_visible()
        dashboard.screenshot(path=str(OUT / "dashboard-timeout.png"), full_page=True)
        assert stalled, "Timeout scenario did not stall a status request"
        dashboard.unroute("**/api/public/e2e_streamer/status")
        # AbortController has already handled the intercepted request.
        twitch(False)
        dashboard.evaluate("window.dispatchEvent(new Event('focus'))")
        badge(dashboard, "OFFLINE")

        assert not errors, errors
        assert not responses, responses
        assert not external, external
        report = {"passed": True, "console_errors": errors, "http_errors": responses, "external_requests": external,
                  "scenarios": ["stale open session on initial load", "missed online periodic refresh", "live reload", "missed offline periodic refresh", "offline reload", "unknown after live", "unknown reload preserves totals", "focus recovery", "mobile offline layout", "HTTP timeout clears LIVE and preserves totals"]}
        (OUT / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
        browser.close()


if __name__ == "__main__":
    run()
