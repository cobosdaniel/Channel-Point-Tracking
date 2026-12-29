"""Run with the same isolated backend and Vite servers as e2e_browser.py."""
import csv
import json
import re
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

from e2e_browser import API, UI


def run():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(
            timezone_id="Asia/Tokyo", locale="en-US",
            permissions=["clipboard-read", "clipboard-write"],
        )
        context.route("**/*", lambda route: route.continue_()
                      if urlparse(route.request.url).hostname == "127.0.0.1"
                      else route.fulfill(status=204))
        page = context.new_page()
        failures = []
        page.on("pageerror", lambda err: failures.append(str(err)))
        page.on("response", lambda res: failures.append((res.status, res.url))
                if res.status >= 400 else None)

        def post(path, **data):
            result = context.request.post(API + path, data=data, headers=headers)
            assert result.ok, (path, result.status, result.text())
            return result.json()

        def event(at, viewer_id, name, reward="check", title="Daily Check-In"):
            post("/__test/event", kind="checkin", at=at, viewer_id=viewer_id,
                 user_name=name, reward_id=reward, reward_title=title)

        headers = {}
        seed = post("/__test/reset")
        headers["Authorization"] = "Bearer " + seed["token"]
        page.add_init_script(f"if (location.origin === '{UI}') "
                             f"localStorage.setItem('session_token', {json.dumps(seed['token'])})")
        post("/api/streak-schedule", scheduled_days=[], timezone=None)
        page.goto(UI + "/dashboard")
        open_history = page.get_by_role("button", name="View history")
        page.route("**/api/redemptions/history/options?*", lambda route: route.abort())
        open_history.click()
        dialog = page.get_by_role("dialog", name="Redemption history")
        expect(dialog.get_by_role("alert")).to_be_visible()
        page.unroute("**/api/redemptions/history/options?*")
        dialog.get_by_role("button", name="Retry").click()
        expect(dialog).to_contain_text("Asia/Tokyo")
        expect(dialog).to_contain_text("No redemptions have been recorded yet.")
        dialog.get_by_role("button", name="This stream").click()
        expect(dialog).to_contain_text("No active stream")
        dialog.get_by_role("button", name="Today").click()
        expect(dialog).to_contain_text("No redemptions match these filters.")
        page.goto("about:blank")

        post("/api/streak-schedule", scheduled_days=[], timezone="America/New_York")
        post("/__test/event", kind="online", at="2026-03-06T17:00:00Z")
        event("2026-03-06T17:01:00Z", "1001", "former_name", title="Roll call")
        event("2026-03-06T17:02:00Z", "1002", "wateryXbutter")
        guests = {f"guest_{i:02}" for i in range(52)}
        for i, name in enumerate(sorted(guests)):
            event("2026-03-06T17:05:00Z", str(2000 + i), name)
        post("/__test/event", kind="offline", at="2026-03-06T18:00:00Z")
        post("/__test/advance", at="2026-03-06T19:00:00Z")
        # Unlinked event, then one stream on two different New York dates.
        event("2026-03-07T18:00:00Z", "1001", "watery_butter", "retired", "Hydrate")
        post("/__test/event", kind="online", at="2026-03-08T04:50:00Z")
        event("2026-03-08T04:59:59Z", "1001", "watery_butter")
        event("2026-03-08T05:00:00Z", "1001", "watery_butter")
        event("2026-03-08T07:00:00Z", "1001", "watery_butter", "retired", "Hydrate")

        def button(name):
            return dialog.get_by_role("button", name=name, exact=True)

        def totals(events, viewers):
            summary = dialog.get_by_role("status").filter(has_text="redemption")
            expect(summary).to_contain_text(re.compile(rf"^{events} redemptions? · {viewers} unique viewers?$"))

        page.goto(UI + "/dashboard")
        recent = page.locator(".MuiPaper-root").filter(has=open_history)
        expect(recent.get_by_role("listitem")).to_have_count(50)
        open_history.click()
        expect(dialog).to_contain_text("America/New_York")
        totals(58, 54)
        button("Next").click()
        totals(58, 54)
        expect(button("Next")).to_be_disabled()
        event("2026-03-08T07:01:00Z", "4000", "late_arrival")
        button("Copy names").click()
        expect(dialog).to_contain_text("Copied 54 names.")
        copied = page.evaluate("navigator.clipboard.readText()").splitlines()
        assert len(copied) == 54 and set(copied) == guests | {"watery_butter", "wateryXbutter"}
        totals(58, 54)
        button("Previous").click()
        expect(button("Previous")).to_be_disabled()
        expect(dialog).not_to_contain_text("late_arrival")
        button("Refresh").click()
        totals(59, 55)
        expect(dialog).to_contain_text("late_arrival")
        dialog.get_by_role("tab", name="Redemptions").click()
        events = dialog.get_by_role("table", name="Redemptions")
        expect(events.get_by_role("row")).to_have_count(51)  # Header plus 50 events.
        expect(events.get_by_role("row").nth(1)).to_contain_text("late_arrival")
        expect(events).to_contain_text("Initial status")
        button("Next").click()
        expect(events.get_by_role("row")).to_have_count(10)
        expect(events.get_by_role("row").last).to_contain_text("former_name")
        button("Refresh").click()
        expect(events.get_by_role("row")).to_have_count(10)
        dialog.get_by_role("tab", name="Viewers").click()

        viewer = dialog.get_by_role("combobox", name="Viewer")
        viewer.fill("WATERY_BUTTER")
        totals(4, 1)
        page.get_by_role("option", name=re.compile("watery_butter", re.I)).click()
        totals(5, 1)
        dialog.get_by_role("tab", name="Redemptions").click()
        expect(dialog).to_contain_text("former_name")
        expect(dialog).to_contain_text("Hydrate")
        reward = dialog.get_by_role("combobox", name="Reward")
        reward.fill("Roll call")
        page.get_by_role("option", name=re.compile("Daily Check-In")).click()
        totals(3, 1)
        button("This stream").click()
        totals(2, 1)
        button("Past stream").click()
        dialog.get_by_role("combobox", name="Stream").click()
        page.get_by_role("option", name=re.compile("Mar 6")).click()
        totals(1, 1)
        expect(dialog).to_contain_text("Roll call")

        button("Clear filters").click()
        totals(59, 55)
        button("Custom dates").click()
        dialog.get_by_label("From date").fill("2026-03-07")
        dialog.get_by_label("To date").fill("2026-03-07")
        totals(2, 1)
        expect(dialog).to_contain_text("Hydrate")
        expect(dialog).to_contain_text("Daily Check-In")
        page.set_viewport_size({"width": 375, "height": 812})
        expect(dialog).to_be_visible()
        assert dialog.locator(".MuiDialogContent-root").evaluate("(el) => el.scrollWidth <= el.clientWidth")
        reward.fill("Hydrate")
        page.get_by_role("option", name=re.compile("Hydrate")).click()
        totals(1, 1)
        dialog.get_by_role("tab", name="Viewers").click()
        button("Copy names").click()
        expect(dialog).to_contain_text("Copied 1 name.")
        assert page.evaluate("navigator.clipboard.readText()") == "watery_butter"
        viewer.fill("nobody_here")
        expect(dialog).to_contain_text(re.compile("no match|no redemptions", re.I))
        page.keyboard.press("Escape")
        if dialog.is_visible():
            page.keyboard.press("Escape")
        expect(recent.get_by_role("listitem")).to_have_count(50)
        expect(recent).to_contain_text("late_arrival")
        nav = page.get_by_role("navigation", name="Dashboard pages")

        def visit(name):
            link = nav.get_by_role("link", name=name, exact=True)
            link.click()
            expect(link).to_have_attribute("aria-current", "page")

        def fits():
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), page.url

        fits()
        visit("Settings")
        expect(page.get_by_role("button", name="Configure points")).to_be_visible()
        fits()
        visit("History")
        dialog = page.get_by_role("region", name="Redemption history")
        totals(59, 55)
        fits()
        page.route("**/api/analytics/summary?*", lambda route: route.abort())
        visit("Analytics")
        expect(page.get_by_role("alert")).to_be_visible()
        page.unroute("**/api/analytics/summary?*")
        page.get_by_role("button", name="Retry").click()
        report = page.get_by_role("region", name="Analytics", exact=True)
        expect(report).to_contain_text("compared with")
        expect(report).to_contain_text("America/New_York")
        report.get_by_role("button", name="All time", exact=True).click()
        expect(report).to_contain_text("Previously Roll call")
        expect(report).to_contain_text("1 unlinked event")
        fits()
        with page.expect_download() as download:
            report.get_by_role("button", name="Export CSV").click()
        with download.value.path().open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        assert rows[0]["Redemptions"] == "59" and rows[0]["Unique redeemers"] == "55"
        assert [r["Type"] for r in rows[:6]] == ["Summary", "Stream", "Stream", "Reward", "Reward", "Overlap"]
        assert sum(int(r["Redemptions"]) for r in rows if r["Type"] == "Reward") == 59
        assert sum(int(r["Redemptions"]) for r in rows if r["Type"] == "Activity") == 58
        assert rows[0]["Check-in participants"] == "55"
        assert rows[0]["Repeat check-ins"] == rows[0]["Beyond check-in"] == "1"
        community = report.get_by_role("region", name="Community", exact=True)
        expect(community).to_contain_text("Beyond check-in")
        expect(community).to_contain_text("Highlights")
        community.get_by_role("tab", name="Reward overlap").click()
        overlap = community.get_by_role("table", name="Reward overlap")
        expect(overlap).to_contain_text("Hydrate")
        expect(overlap).to_contain_text("Daily Check-In")
        fits()
        community.get_by_role("tab", name="Activity heatmap").click()
        expect(community.get_by_role("table", name="Live activity heatmap")).to_be_visible()
        fits()
        community.get_by_role("tab", name="Compare streams").click()
        comparison = community.get_by_role("table", name="Stream comparison")
        counts = comparison.get_by_role("row").nth(1).get_by_role("cell")
        expect(counts).to_have_text(["4", "54"])
        expect(comparison.get_by_role("row").nth(4).get_by_role("cell")).to_have_text(["1", "0"])
        community.get_by_role("button", name="Swap").click()
        expect(counts).to_have_text(["54", "4"])
        fits()
        community.get_by_role("tab", name="Redeemers").click()
        page.set_viewport_size({"width": 1366, "height": 900})
        report.get_by_role("button", name=re.compile("View full stream .*54 redemptions")).click()
        totals(54, 54)
        page.get_by_role("button", name="Back to Analytics").click()
        expect(report).to_contain_text("All recorded activity")
        report.get_by_role("button", name="List", exact=True).click()
        expect(report.get_by_role("button", name=re.compile("View full stream"))).to_have_count(2)
        report.get_by_role("button", name="Custom dates").click()
        report.get_by_label("From date").fill("2026-03-07")
        report.get_by_label("To date").fill("2026-03-07")
        expect(report).to_contain_text("1 unlinked event")
        report.get_by_role("button", name=re.compile("Hydrate")).click()
        totals(1, 1)
        expect(dialog.get_by_label("From date")).to_have_value("2026-03-07")
        expect(dialog.get_by_role("combobox", name="Reward")).to_have_value("Hydrate")
        page.go_back()
        expect(report.get_by_label("To date")).to_have_value("2026-03-07")
        report.get_by_role("button", name="Stream", exact=True).click()
        report.get_by_role("combobox", name="Stream").click()
        page.get_by_role("option", name=re.compile("Mar 6")).click()
        expect(report).to_contain_text("Selected stream")
        report.get_by_role("button", name=re.compile("Daily Check-In")).click()
        totals(54, 54)
        visit("Overview")
        expect(recent.get_by_role("listitem")).to_have_count(50)
        expect(page.get_by_role("region", name="Stream summary")).to_contain_text("This stream")
        expect(page.get_by_text("LIVE", exact=True)).to_be_visible()
        post("/__test/event", kind="offline", at="2026-03-08T07:10:00Z")
        expect(page.get_by_text("OFFLINE", exact=True)).to_be_visible()
        expect(page.get_by_role("region", name="Stream summary")).to_contain_text("Last stream")
        page.reload()
        expect(page.get_by_text("OFFLINE", exact=True)).to_be_visible()
        page.goto(UI + "/e2e_streamer")
        expect(page.get_by_text("How watch streaks work", exact=True)).to_be_visible()
        expect(open_history).to_have_count(0)
        assert not failures, failures
        browser.close()
        print("Private dashboard, analytics and history browser checks passed")


if __name__ == "__main__":
    run()
