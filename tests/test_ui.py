"""Browser smoke test for output/report.html. Skipped unless Playwright, Microsoft Edge and a built report are available.

Run after `build-report`:  pytest tests/test_ui.py
"""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
REPORT = next((p for p in (ROOT / "output-sample" / "report.html", ROOT / "output" / "report.html") if p.exists()), ROOT / "output" / "report.html")
pw = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def browser():
    if not REPORT.exists():
        pytest.skip("build the report first")
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="msedge", headless=True)
        except Exception as e:  # no Edge installed
            pytest.skip(f"Edge unavailable: {e}")
        yield b
        b.close()


@pytest.fixture(scope="module")
def page(browser):
    pg = browser.new_page(viewport={"width": 1440, "height": 900})
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.on("console", lambda m: pg.errors.append(m.text) if m.type == "error" else None)
    pg.goto(REPORT.as_uri())
    pg.wait_for_selector("#kpis .kpi")
    yield pg
    pg.close()


def test_tag_filter_chip_and_clear(page):
    page.select_option("#ftag", index=1)
    assert "×" in page.inner_text("#active")
    page.click("#active .chip")
    assert page.input_value("#ftag") == ""
    assert not page.errors


def test_more_filters_and_skill_browser(page):
    page.click("#mf-toggle")
    assert page.get_attribute("#more-filters", "hidden") is None
    page.select_option("#fc", "skills")
    page.wait_for_timeout(200)
    assert "skills in" in page.inner_text("#scount")
    page.click("#clear")
    assert not page.errors


def test_local_tag_roundtrip(page):
    page.evaluate("document.getElementById('tagpanel').open = true")
    page.click("text=New local tag")
    page.fill(".tp-form input >> nth=0", "ui-smoke-tag")
    page.fill(".tp-form input >> nth=2", "outlook")
    page.click("text=Add local tag")
    assert page.eval_on_selector("#ftag", "s => [...s.options].some(o => o.value.endsWith('/ui-smoke-tag'))")
    assert not page.errors


def test_guided_tour_controls(page):
    steps = page.evaluate("window.__tour.steps().length")
    assert steps >= 8
    page.evaluate("window.__tour.start(false)")
    assert page.is_visible("#tour-card") and "Step 1 of" in page.inner_text("#tour-card")
    page.click("#tour-card >> text=Next")
    assert "Step 2 of" in page.inner_text("#tour-card")
    page.keyboard.press("ArrowLeft")
    assert "Step 1 of" in page.inner_text("#tour-card")
    page.click("#tour-card >> text=CC on")
    assert page.locator("#tour-caption").count() == 0
    page.click("#tour-card >> text=CC off")
    page.keyboard.press("Escape")
    assert page.is_hidden("#tour-card")
    assert not page.errors


def test_every_tour_step_has_a_visible_target(page):
    page.evaluate("window.__tour.start(false)")
    for i in range(page.evaluate("window.__tour.steps().length")):
        page.evaluate(f"window.__tour.go({i})")
        page.wait_for_timeout(60)
        assert page.evaluate("getComputedStyle(document.getElementById('tour-hl')).display") == "block", f"step {i} has no highlight"
    page.evaluate("window.__tour.stop()")
    assert not page.errors


def test_tour_highlight_covers_its_target(page):
    """The outline must sit on the element the caption talks about (it once clipped bar targets to a sliver)."""
    page.evaluate("window.__tour.start(false)")
    for i, step in enumerate(page.evaluate("window.__tour.steps()")):
        page.evaluate(f"window.__tour.go({i})")
        page.wait_for_timeout(400)  # the outline animates between steps (250 ms)
        r = page.evaluate("""(sel) => { const t = document.querySelector(sel).getBoundingClientRect(), h = document.getElementById('tour-hl').getBoundingClientRect();
            const w = Math.max(0, Math.min(t.right, h.right) - Math.max(t.left, h.left)), v = Math.max(0, Math.min(t.bottom, h.bottom) - Math.max(t.top, h.top));
            return { overlap: w * v, target: t.width * t.height, hl: h.width * h.height }; }""", step["target"])
        assert r["overlap"] >= 0.5 * min(r["target"], r["hl"]), f"step {i} ({step['id']}): outline is not on its target {r}"
    page.evaluate("window.__tour.stop()")


def test_no_horizontal_overflow_on_a_phone(browser):
    pg = browser.new_page(viewport={"width": 390, "height": 844})
    pg.goto(REPORT.as_uri())
    pg.wait_for_selector("#kpis .kpi")
    assert pg.evaluate("document.documentElement.scrollWidth") <= 390
    pg.close()
