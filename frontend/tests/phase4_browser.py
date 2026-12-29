"""Run against backend/tests/phase4_preview.py, a loopback-only simulated channel."""
import csv
import math
import os
from pathlib import Path
import re
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright


ORIGIN = "http://127.0.0.1:15177"
REPORT = ORIGIN + "/api/analytics/summary"


def check_csv(page, report, data):
    with page.expect_download() as download:
        report.get_by_role("button", name="Export CSV").click()
    with download.value.path().open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert rows[0]["Type"] == "Summary"
    for col, key in [("Coverage %", "coverage_pct"), ("Average viewers", "average_viewers"),
                     ("Peak viewers", "peak_viewers"), ("Viewer-hours", "viewer_hours"),
                     ("Redemptions per 100 viewer-hours", "events_per_100_viewer_hours")]:
        assert math.isclose(float(rows[0][col]), data["audience"][key]), col
    for col, key in [("Known points spent", "known_points"), ("Known prices", "priced_events"),
                     ("Unknown prices", "unknown_events")]:
        assert int(rows[0][col]) == data["spend"][key]
        assert sum(int(r[col] or 0) for r in rows if r["Type"] == "Reward") == data["spend"][key]
    categories = {r["ID"]: r for r in rows if r["Type"] == "Category"}
    assert len(categories) == len(data["audience"]["categories"])
    for game in data["audience"]["categories"]:
        row = categories[game["game_id"] or ""]
        assert int(row["Observed redemptions"]) == game["observed_events"]
        assert float(row["Observed seconds"]) == game["observed_seconds"]
        rate = 3600 * game["observed_events"] / game["observed_seconds"]
        assert math.isclose(float(row["Redemptions per observed hour"]), rate)
    intervals = [r for r in rows if r["Type"] == "Audience interval"]
    assert len(intervals) == len(data["audience"]["trend"])
    assert sum(float(r["Observed seconds"]) for r in intervals) == data["audience"]["observed_seconds"]
    for r in intervals:
        if not float(r["Observed seconds"]):
            assert not r["Average viewers"] and not r["Peak viewers"]
    streams = {int(r["ID"]): r for r in rows if r["Type"] == "Stream"}
    for row in data["spend"]["streams"]:
        value = streams[row["session_id"]]["Known points spent"]
        assert (int(value) if value else None) == row["known_points"]


def run():
    output = os.getenv("STYLE_SCREENSHOTS")
    if output:
        Path(output).mkdir(exist_ok=True, parents=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(locale="en-US", timezone_id="America/Phoenix",
                                      viewport={"width": 1360, "height": 930})
        context.route("**/*", lambda r: r.continue_() if urlparse(r.request.url).netloc == "127.0.0.1:15177"
                      else r.abort())
        page = context.new_page()
        page.set_default_timeout(7000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("response", lambda r: errors.append((r.url, r.status)) if r.status >= 400 else None)
        page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
        assert context.request.get(REPORT).status == 401
        assert context.request.get(ORIGIN + "/__test/state").status == 404
        assert context.request.post(ORIGIN + "/__test/reset", data={}).status == 405
        with page.expect_response(lambda r: r.url.startswith(REPORT)) as ready:
            page.goto(ORIGIN + "/dashboard/analytics")
        report = page.get_by_role("region", name="Analytics", exact=True)
        audience = report.get_by_role("region", name="Audience", exact=True)
        community = report.get_by_role("region", name="Community", exact=True)
        expect(page.get_by_role("note").first).to_contain_text("Simulated Twitch")
        expect(audience).to_be_visible()
        expect(page.locator(".channel-status")).to_have_text("OFFLINE")

        def picture(name, target=audience):
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), name
            assert target.evaluate("el => el.scrollWidth <= el.clientWidth + 1"), name
            if output:
                page.evaluate("window.scrollTo(0, 0)")
                page.screenshot(path=Path(output) / (name + ".png"), animations="disabled",
                                full_page=True, clip=target.bounding_box())

        def tab(name):
            button = audience.get_by_role("tab", name=name, exact=True)
            button.click()
            expect(button).to_have_attribute("aria-selected", "true")

        def choose(label, period):
            with page.expect_response(lambda r: r.url.startswith(REPORT) and "period=" + period in r.url) as response:
                report.get_by_role("button", name=label, exact=True).click()
            expect(report.get_by_role("button", name="Export CSV")).to_be_enabled()
            return response.value.json()

        data = ready.value.json()
        assert len(data["streams"]) == 7
        check_csv(page, report, data)
        for width in [1360, 900, 375, 320]:
            page.set_viewport_size({"width": width, "height": 930})
            tab("Coverage")
            picture(f"coverage{width}")
            tab("Categories")
            table = audience.get_by_role("table", name="Category performance")
            expect(table).to_contain_text("Minecraft")
            expect(table).to_contain_text("Just Chatting")
            picture(f"games{width}")
            tab("Points spent")
            expect(audience.get_by_role("table", name="Points by reward")).to_contain_text("Hydrate")
            expect(audience).to_contain_text("120,785")
            picture(f"spend{width}")

        tab("Coverage")
        group = audience.get_by_role("group", name="Audience by stream")
        group.get_by_role("button", name="Earlier").click()
        expect(group).to_contain_text("1–2 of 7")
        group.get_by_role("button", name="Later").click()
        expect(group).to_contain_text("3–7 of 7")
        with page.expect_response(lambda r: r.url.startswith(REPORT) and "period=session" in r.url) as detail:
            audience.get_by_role("button", name=re.compile("Open timeline", re.I)).first.click()
        expect(report).to_contain_text("Selected stream")
        stream = detail.value.json()
        assert len(stream["streams"]) == 1
        assert stream["audience"]["live_seconds"] == 5400
        assert stream["audience"]["observed_seconds"] == 4680
        expect(audience.get_by_role("group", name="Audience timeline")).to_be_visible()
        expect(audience.get_by_role("heading", name="Audience", exact=True)).to_be_in_viewport()
        if output:
            page.screenshot(path=Path(output) / "after-open.png")
        check_csv(page, report, stream)
        picture("timeline320")
        page.set_viewport_size({"width": 1360, "height": 930})
        picture("timeline1360")
        audience.get_by_role("button", name="Back to date range").click()
        expect(audience.get_by_role("group", name="Audience by stream")).to_be_visible()
        expect(report.get_by_role("button", name="30 days")).to_have_attribute("aria-pressed", "true")
        short = choose("7 days", "7d")
        assert len(short["streams"]) == 3
        check_csv(page, report, short)
        full = choose("All time", "all")
        assert len(full["streams"]) == 8
        check_csv(page, report, full)
        community.get_by_role("tab", name="Compare streams").click()
        comparison = community.get_by_role("table", name="Stream comparison")
        expect(comparison).to_contain_text("Peak viewers")
        peak = comparison.get_by_role("row").filter(has_text="Peak viewers").get_by_role("cell")
        expected = [str(s["peak_viewers"]) for s in full["audience"]["streams"][:2]]
        expect(peak).to_have_text(expected)
        community.get_by_role("button", name="Swap").click()
        expect(peak).to_have_text(expected[::-1])
        picture("compare1360", community)
        page.set_viewport_size({"width": 375, "height": 930})
        picture("compare375", community)
        community.get_by_role("tab", name="Redeemers").click()
        report.get_by_role("button", name="Stream", exact=True).click()
        report.get_by_role("combobox", name="Stream", exact=True).click()
        with page.expect_response(lambda r: r.url.startswith(REPORT) and "period=session" in r.url) as old:
            page.get_by_role("option").last.click()
        legacy = old.value.json()
        assert legacy["audience"]["peak_viewers"] is None and legacy["spend"]["known_points"] is None
        expect(report.get_by_role("button", name="Export CSV")).to_be_enabled()
        expect(audience).to_contain_text("No viewer samples")
        picture("legacy375")
        tab("Points spent")
        expect(audience).to_contain_text("No saved prices")
        empty = choose("Today", "today")
        assert empty["summary"]["total_events"] == 0
        assert not errors, errors
        browser.close()
        print("Advanced analytics, responsive layouts, comparisons, date filters and CSV passed")


if __name__ == "__main__":
    run()
