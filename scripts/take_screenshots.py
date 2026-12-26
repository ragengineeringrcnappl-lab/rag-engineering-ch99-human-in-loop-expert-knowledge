"""Takes the README screenshots with Playwright against the running UI (http://localhost:8208). SYNTHETIC data only.

Run after scripts/run_review_eval.py so the queue, publications and metrics have content:
    python scripts/take_screenshots.py
Writes PNG files to docs/screenshots/.
"""

from __future__ import annotations

import os
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "screenshots"
BASE = os.getenv("UI_URL", "http://localhost:8208")
SIGN_IN = 'select[aria-label="demo identity"]'


def sign_in(page: Page, user: str) -> None:
    page.select_option(SIGN_IN, user)
    page.wait_for_timeout(700)


def menu(page: Page, label: str) -> None:
    page.get_by_role("button", name=label, exact=False).first.click()
    page.wait_for_timeout(600)


def shot(page: Page, name: str) -> None:
    page.wait_for_timeout(500)
    page.screenshot(path=str(OUT / name), full_page=True)
    print("saved", OUT / name)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(BASE, wait_until="networkidle")
        page.wait_for_timeout(800)

        sign_in(page, "req-amara")
        menu(page, "Ask (requester)")
        page.get_by_role("button", name="Ask", exact=True).click()
        page.wait_for_timeout(1200)
        shot(page, "01-ask-answered.png")

        page.get_by_role("button", name="Is Nerolin safe for an infant?").click()
        page.get_by_role("button", name="Ask", exact=True).click()
        page.wait_for_timeout(1200)
        shot(page, "02-ask-routed-to-review.png")

        sign_in(page, "rev-okafor")
        menu(page, "Review queue")
        page.locator("tr.row").first.click()
        page.wait_for_timeout(900)
        shot(page, "03-review-queue.png")

        sign_in(page, "comp-diaz")
        menu(page, "Publications")
        page.locator("tr.row").first.click()
        page.wait_for_timeout(900)
        shot(page, "04-publications-versions.png")

        sign_in(page, "aud-park")
        menu(page, "Metrics")
        page.wait_for_timeout(1000)
        shot(page, "05-metrics.png")
        menu(page, "Audit trail")
        page.wait_for_timeout(900)
        shot(page, "06-audit-trail.png")

        menu(page, "API reference")
        page.wait_for_timeout(900)
        shot(page, "07-api-reference.png")

        menu(page, "About this Project")
        page.wait_for_timeout(900)
        shot(page, "08-kb-about.png")

        menu(page, "Check My Understanding")
        page.wait_for_timeout(600)
        page.locator(".option").first.click()
        page.wait_for_timeout(900)
        shot(page, "09-check-my-understanding.png")
        browser.close()


if __name__ == "__main__":
    main()
