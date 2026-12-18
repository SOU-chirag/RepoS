"""Sprint 5 browser check: drives the real /repositories/<id>/assistant page in headless Chromium.

Run from backend/:  python tests/ui_check_assistant.py      (needs `pip install playwright` + a Chromium, and frontend/dist built)
Uses an in-memory MongoDB (mongomock) and the offline embedder, so it needs no services and no network.
"""
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import mongomock                                                   # noqa: E402
import uvicorn                                                     # noqa: E402
from playwright.sync_api import sync_playwright                    # noqa: E402

from app import database                                           # noqa: E402
from app.config import settings                                    # noqa: E402

settings.REPO_STORAGE_DIR = Path(tempfile.mkdtemp())
settings.EMBEDDING_BACKEND = "hashing"
database._client = mongomock.MongoClient()
from app.main import app                                           # noqa: E402
from test_assistant import PROJECT                                 # noqa: E402
from test_repositories import make_zip                             # noqa: E402

PORT = 8011
server = uvicorn.Server(uvicorn.Config(app, port=PORT, log_level="error"))
threading.Thread(target=server.run, daemon=True).start()
time.sleep(1.5)
BASE = f"http://127.0.0.1:{PORT}"
results, errors = [], []


def check(name, ok):
    results.append((name, ok))
    print(("PASS " if ok else "FAIL ") + name)


with sync_playwright() as p:
    browser = p.chromium.launch()
    ctx = browser.new_context(viewport={"width": 1200, "height": 900})
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    r = ctx.request.post(f"{BASE}/api/auth/register", data={"name": "Asha Patel", "email": "asha@example.com", "password": "Passw0rdOK"})
    assert r.ok, r.text()
    up = ctx.request.post(f"{BASE}/api/repositories/upload", multipart={"name": "shop", "file": {"name": "shop.zip", "mimeType": "application/zip", "buffer": make_zip(PROJECT, "shop-main/")}})
    rid = up.json()["repository"]["id"]
    page.goto(f"{BASE}/repositories/{rid}")
    page.wait_for_selector("text=Ask the assistant")
    check("repository page has an 'Ask the assistant' button", True)
    page.click("text=Ask the assistant")
    page.wait_for_selector("text=Try one of these")
    check("assistant page opens with suggestions", page.locator(".chat-suggest button").count() == 6)
    page.click("text=Where is the database connection configured?")
    page.wait_for_selector(".chat-assistant .chat-refs")
    check("answer shows file references", "app/db.py" in page.locator(".chat-refs").first.inner_text())
    check("answer shows the code excerpt", "MongoClient" in page.locator(".chat-code").first.inner_text())
    page.click("button:has-text('Helpful')")
    page.wait_for_selector("text=Marked helpful")
    check("feedback is saved and shown", True)
    page.fill("#chat-q", "Find potential security vulnerabilities.")
    page.click("button:has-text('Ask')")
    page.wait_for_selector("summary:has-text('finding')")
    page.click("summary:has-text('finding')")
    body = page.inner_text("main")
    check("security answer lists findings with file:line", "app/auth.py" in body and "high" in body)
    check("secret value is never displayed", "sk_live_9f8e7d6c5b4a3210" not in page.content())
    check("conversation appears in the sidebar", page.locator(".chat-convos li").count() == 1)
    page.screenshot(path=str(Path(__file__).resolve().parents[2] / "docs" / "screenshots" / "05_assistant.png"), full_page=False)
    page.set_viewport_size({"width": 390, "height": 800})
    fits = page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")      # the page itself must not scroll sideways
    if not fits:
        print("overflowing:", page.evaluate("""[...document.querySelectorAll('body *')].filter(e => !e.closest('pre, .table-wrap') && e.getBoundingClientRect().right > window.innerWidth + 1)
            .slice(0, 6).map(e => e.tagName + '.' + e.className + ' ' + Math.round(e.getBoundingClientRect().right))"""))
    check("mobile layout has no sideways scroll", fits)
    page.reload()
    page.click(".chat-convos li button:first-child")
    page.wait_for_selector(".chat-assistant")
    check("a saved conversation can be reopened after reload", page.locator(".chat-msg").count() == 4)
    browser.close()

check("no JavaScript errors", not errors)
if errors:
    print("errors:", errors[:5])
print(f"{sum(ok for _, ok in results)}/{len(results)} checks passed")
sys.exit(0 if all(ok for _, ok in results) else 1)
