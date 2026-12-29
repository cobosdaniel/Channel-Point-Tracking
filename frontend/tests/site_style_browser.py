"""Run against the local Vite and e2e_server.py setup described in e2e_browser.py."""
import os
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

from e2e_browser import API, UI


def run():
    output = os.getenv("STYLE_SCREENSHOTS")
    if output:
        Path(output).mkdir(exist_ok=True, parents=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context()
        context.route("**/*", lambda r: r.continue_() if urlparse(r.request.url).hostname == "127.0.0.1"
                      else r.fulfill(status=204))
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.set_default_timeout(6000)
        seed = context.request.post(API + "/__test/reset", data={"current_streak": 8}).json()
        for minute, kind in enumerate(["online", "checkin", "checkin", "offline"]):
            result = context.request.post(API + "/__test/event", data={
                "at": f"2026-12-24T15:{minute * 10:02}:00Z", "kind": kind, "event_id": f"sample-{minute}",
                "user_name": "viewer_with_a_long_login" if minute == 1 else "Viewer",
                "viewer_id": str(1000 + minute), "reward_id": "check", "reward_title": "Daily Check-In",
            })
            assert result.ok, result.status

        def check(name, selector):
            target = page.locator(selector).first
            expect(target).to_be_visible()
            if output and width != 320:
                page.screenshot(path=Path(output) / f"{name}{width}.png", animations="disabled")
            if page.evaluate("document.documentElement.scrollWidth") > width:
                errors.append(f"{name} overflows at {width}px")
            return target

        def card_style(card):
            return card.evaluate("""el => {
              const s = getComputedStyle(el)
              return [s.backgroundColor, s.borderRadius, s.border, s.boxShadow, s.fontFamily]
            }""")

        for width in [1360, 1200, 1024, 375, 320]:
            page.set_viewport_size({"width": width, "height": 900})
            page.goto(UI + "/")
            page.evaluate("localStorage.removeItem('session_token')")
            page.reload()
            login = page.get_by_role("button", name="Login", exact=True)
            expect(login).to_be_visible()
            home = card_style(check("home", ".hero"))
            assert home == card_style(page.locator("#about"))
            expect(page.locator(".hero-eyebrow")).not_to_contain_text("Live on Twitch")
            login.click()
            check("login", ".modal-card")
            page.keyboard.press("Escape")
            expect(page.get_by_role("dialog")).to_have_count(0)
            for section in ("about", "contact"):
                page.locator(f".header a[href='/#{section}']").click()
                target = page.locator("#" + section)
                expect(target).to_be_in_viewport()
                page.wait_for_function("""id => {
                    const top = document.getElementById(id).getBoundingClientRect().top
                    const bottom = document.querySelector(".navbar").getBoundingClientRect().bottom
                    return top > bottom && (top <= 125 || innerHeight + scrollY >= document.body.scrollHeight - 1)
                }""", arg=section)
                check(section, "#" + section)
            page.goto(UI + "/e2e_streamer")
            expect(page.locator(".public-card").first).to_contain_text("Viewer")
            public = card_style(check("public", ".public-card"))
            dates = page.get_by_role("group", name="Date period").first
            assert dates.evaluate("el => new Set([...el.children].map(b => b.offsetTop)).size === 1"), width
            page.get_by_role("button", name="Custom", exact=True).first.click()
            check("dates", "input[type=month]")
            page.evaluate("token => localStorage.setItem('session_token',token)", seed["token"])
            styles = {"public": public, "home": home}
            main = page.get_by_role("navigation", name="Main pages")
            nav = page.get_by_role("navigation", name="Dashboard pages")
            dashboard = main.get_by_role("link", name="Dashboard", exact=True)
            for name, path, selector in [
                ("overview", "/dashboard", ".studio-card"),
                ("analytics", "/dashboard/analytics", ".report-card"),
                ("history", "/dashboard/history", ".report-card"),
                ("settings", "/dashboard/settings", ".studio-card"),
                ("privacy", "/privacy", ".legal-page"),
                ("terms", "/terms", ".legal-page"),
            ]:
                if path.startswith("/dashboard/"):
                    link = nav.get_by_role("link", name=name.title(), exact=True)
                    link.focus()
                    page.keyboard.press("Enter")
                    expect(page).to_have_url(UI + path)
                else:
                    page.goto(UI + path)
                if path.startswith("/dashboard"):
                    expect(main.get_by_role("link")).to_have_text(["Home", "About", "Contact", "Dashboard"])
                    expect(dashboard).to_have_attribute("aria-current", "page")
                    expect(nav.locator('[aria-current="page"]')).to_have_text(name.title())
                    expect(nav.get_by_role("link")).to_have_text(["Overview", "Analytics", "History", "Settings"])
                    for link in main.get_by_role("link").all() + nav.get_by_role("link").all():
                        expect(link).to_be_in_viewport()
                    sidebar = nav.bounding_box()
                    content = page.locator(".studio-main").bounding_box()
                    if width >= 1200:
                        assert sidebar["x"] + sidebar["width"] <= content["x"], width
                    else:
                        assert sidebar["y"] + sidebar["height"] <= content["y"], width
                else:
                    expect(nav).to_have_count(0)
                if name == "overview":
                    expect(page.get_by_text("Last stream", exact=True)).to_be_visible()
                if name == "history":
                    expect(page.get_by_role("status").filter(has_text="2 redemptions")).to_be_visible()
                styles[name] = card_style(check(name, selector))
                if name == "settings":
                    page.get_by_role("button", name="Configure points").click()
                    check("points", ".MuiDialog-paper")
                    page.keyboard.press("Escape")
                    expect(page.get_by_role("dialog")).to_have_count(0)
                    day = page.get_by_role("button", name="Mon", exact=True)
                    if day.get_attribute("aria-pressed") != "true":
                        day.click()
                    page.get_by_role("button", name="Set window", exact=True).first.click()
                    check("schedule", ".schedule-time")
            header_x = dashboard.bounding_box()["x"]
            dashboard.click()
            for section in ("About", "Contact", "Home"):
                expect(nav).to_be_visible()
                assert dashboard.bounding_box()["x"] == header_x, width
                main.get_by_role("link", name=section, exact=True).click()
                expect(nav).to_have_count(0)
                target = ".hero" if section == "Home" else "#" + section.lower()
                expect(page.locator(target)).to_be_in_viewport()
                dashboard.click()
                expect(page).to_have_url(UI + "/dashboard")
                expect(nav.locator('[aria-current="page"]')).to_have_text("Overview")
            for name, style in styles.items():
                if style != styles["analytics"]:
                    errors.append((width, name, style, styles["analytics"]))
        browser.close()
        assert not errors, errors
        print("Desktop and mobile site styles passed")


if __name__ == "__main__":
    run()
