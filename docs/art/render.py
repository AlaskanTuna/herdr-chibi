"""Render the static README cover in Chromium. Run from any directory."""
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

here = Path(__file__).resolve().parent
with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
    page = browser.new_page(viewport={"width": 1800, "height": 600}, reduced_motion="reduce")
    page.goto((here / "banner.html").as_uri())
    page.evaluate("document.fonts.ready")
    assert page.evaluate("""[...document.images].every(i => i.complete && i.naturalWidth)
        && document.fonts.check('175px Jersey') && document.fonts.check('36px Figtree')""")
    page.locator("main").screenshot(path=here.parent / "images/banner.png")
    page.goto((here / "cast.html").as_uri())
    page.evaluate("document.fonts.ready")
    assert page.evaluate("document.images.length === 15 && [...document.images].every(i => i.naturalWidth)")
    for name in ("cast", "poses"):
        page.locator("#" + name).screenshot(path=here.parent / f"images/{name}.png")
    browser.close()
