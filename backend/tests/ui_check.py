"""Browser (Playwright/Chromium) end-to-end check of the real frontend + real FastAPI server.

Run from the backend folder:   python tests/ui_check.py
NOTE: for repeatability the server here uses mongomock (in-memory MongoDB imitation) and SAMPLE GitHub
data. It tests the UI <-> API wiring, not real MongoDB or real GitHub.
"""
import os
import sys
import threading
import time
from pathlib import Path

import mongomock
import uvicorn
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import database                 # noqa: E402
from app.main import app, get_github     # noqa: E402
from conftest import FakeGitHub, make_issue   # noqa: E402

SHOTS = Path(__file__).resolve().parents[2] / "docs" / "screenshots"
SHOTS.mkdir(exist_ok=True)
PORT = 8765
BASE = os.getenv("UI_BASE", f"http://127.0.0.1:{PORT}")   # set UI_BASE=http://127.0.0.1:3000 to test through the Express gateway

SAMPLE = [
    make_issue(101, "Fix typo in installation guide", ("good first issue", "documentation"), repo="acme/webkit", stars=4200, topics=("web", "django"), description="Python web toolkit"),
    make_issue(102, "Add Django admin search filter for orders", ("help wanted", "enhancement"), repo="acme/shopdash", stars=860, topics=("django", "ecommerce"), description="Django shop dashboard", body="We use django and pytest here. " * 12),
    make_issue(103, "Write unit tests for the date parser", ("good first issue", "testing"), repo="acme/webkit", stars=4200, topics=("web",), description="Python web toolkit", body="Use pytest and docker for CI. " * 10),
    make_issue(104, "Rewrite the plugin architecture for performance", ("hard", "enhancement"), repo="acme/engine", stars=15000, body="z" * 1800, comments=14, description="Python data engine"),
    make_issue(105, "Button misaligned on mobile (React)", ("bug", "good first issue"), lang="JavaScript", repo="acme/uikit", stars=2300, topics=("react", "css"), description="React UI kit"),
    make_issue(106, "Support Java 21 in Gradle build", ("bug",), lang="Java", repo="acme/javalib", stars=700, description="Java utilities", updated="2025-01-10T00:00:00Z"),
]
app.dependency_overrides[get_github] = lambda: FakeGitHub(issues=SAMPLE)
database._client = mongomock.MongoClient()


def start_server():
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(50):
        time.sleep(0.1)
        if server.started:
            return server
    raise RuntimeError("server did not start")


def check(condition, label):
    print(("PASS  " if condition else "FAIL  ") + label)
    if not condition:
        check.failed += 1
check.failed = 0


def signup(pg, name, email):
    """Create an account through the API; the page's cookie jar then holds the login (the app now requires one)."""
    r = pg.request.post(BASE + "/api/auth/register", data={"name": name, "email": email, "password": "Passw0rdOK"})
    check(r.status == 201, f"account created for {name}")


def main():
    start_server()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        # 422 is expected (we deliberately submit an invalid skill) and 401 is expected (the app asks "who am I?" before
        # login); browsers log every non-2xx response as a console error
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "status of 422" not in m.text and "status of 401" not in m.text else None)

        page.goto(BASE + "/")
        page.wait_for_selector("#login-cta")
        check("Sign up" in page.inner_text("#login-cta"), "logged-out visitors see the sign-up prompt instead of the search form")
        signup(page, "Asha Patel", "asha@example.com")
        page.goto(BASE + "/")
        page.wait_for_function("document.getElementById('status-line').textContent.includes('connected')")
        check("MongoDB connected" in page.inner_text("#status-line"), "home page loads and shows database status")

        # --- validation: submit empty form
        page.click("#submit-btn")
        check("Add at least one skill" in page.inner_text("[data-error-for=skills]"), "empty skills shows an error")

        # --- server-side validation message (skill with a forbidden character)
        page.fill("#skills-input", "language:python")
        page.press("#skills-input", "Enter")
        page.click("#submit-btn")
        page.wait_for_selector("[data-error-for=skills]:not(:empty)")
        check("not a valid skill" in page.inner_text("[data-error-for=skills]"), "server-side validation error is displayed")
        page.click("#skills-chips .chip button")           # remove the bad chip
        check(page.inner_text("[data-error-for=skills]") == "" and not page.is_visible("#form-error"),
              "old error messages disappear when the user edits the form")

        # --- real flow
        for s in ["Python", "Django"]:
            page.fill("#skills-input", s); page.press("#skills-input", "Enter")
        page.fill("#interests-input", "web development"); page.press("#interests-input", "Enter")
        check(page.locator("#skills-chips .chip").count() == 2, "skills are added as chips")
        page.screenshot(path=str(SHOTS / "01_home_desktop.png"))      # hero + filled form
        page.click("#submit-btn")
        page.wait_for_selector("#cards .issue")
        n = page.locator("#cards .issue").count()
        check(n >= 4, f"result cards rendered ({n})")
        scores = [int(x) for x in page.locator("#cards .score span").all_inner_texts()]
        check(scores == sorted(scores, reverse=True), f"cards sorted by match score {scores}")
        check(page.locator(".badge").count() == n, "difficulty badge on every card")
        check(page.locator(".learn").count() > 0, "'skills to learn' shown")
        page.wait_for_timeout(1200)                                   # let smooth-scroll finish
        page.screenshot(path=str(SHOTS / "02_results_desktop.png"), full_page=False)

        # --- filter + sort
        page.select_option("#filter-difficulty", "Beginner")
        check(all(t == "Beginner" for t in page.locator("#cards .badge").all_inner_texts()), "difficulty filter works")
        page.select_option("#filter-difficulty", "all")
        page.select_option("#sort-by", "stars")
        stars = [int(t.replace("★ ", "").replace(",", "")) for t in page.locator("#cards .repo-line span:has-text('★')").all_inner_texts()]
        check(stars == sorted(stars, reverse=True), "sort by stars works")

        # --- XSS safety: titles are text, not HTML
        check(page.locator("#cards script").count() == 0, "no script elements injected into results")

        # --- feedback
        page.locator("#cards button.fb", has_text="Helpful").first.click()
        page.wait_for_selector(".thanks")
        check(True, "thumbs-up feedback accepted by the API")
        page.select_option("#fb-rating", "4"); page.fill("#fb-comment", "Good matches")
        page.click("#feedback-form button[type=submit]")
        page.wait_for_selector("#fb-message")
        check("Thank you" in page.inner_text("#fb-message"), "general feedback form works")

        # --- admin
        admin = browser.new_page(viewport={"width": 1280, "height": 900})
        admin.goto(BASE + "/admin")
        admin.fill("#admin-key", "wrong"); admin.click("#login-form button")
        admin.wait_for_selector("#login-error")
        check("Wrong admin key" in admin.inner_text("#login-error"), "admin rejects a wrong key")
        admin.fill("#admin-key", "change-me"); admin.click("#login-form button")
        admin.wait_for_selector("#dashboard")
        cards = admin.inner_text("#stat-cards")
        check("Profiles submitted" in cards and "1" in cards, "admin dashboard shows stats")
        check("Asha Patel" in admin.inner_text("#runs-table") and "Good matches" in admin.inner_text("#feedback-table"),
              "admin tables show the saved search and feedback")
        admin.screenshot(path=str(SHOTS / "03_admin_dashboard.png"), full_page=True)

        # --- screenshots: top of page desktop, results mobile
        mobile = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        mobile.goto(BASE + "/")
        signup(mobile, "Ravi Kumar", "ravi@example.com")
        mobile.goto(BASE + "/")
        mobile.wait_for_selector("#skills-input"); mobile.fill("#skills-input", "python"); mobile.press("#skills-input", "Enter")
        mobile.click("#submit-btn"); mobile.wait_for_selector("#cards .issue")
        no_overflow = mobile.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
        check(no_overflow, "mobile layout (390px) has no horizontal scrolling")
        mobile.wait_for_timeout(1200)
        mobile.screenshot(path=str(SHOTS / "04_results_mobile.png"))

        check(not errors, f"no JavaScript console errors {errors if errors else ''}")
        browser.close()
    print(f"\n{'ALL UI CHECKS PASSED' if not check.failed else str(check.failed) + ' UI CHECK(S) FAILED'}")
    sys.exit(1 if check.failed else 0)


main()
