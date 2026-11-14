"""Real installed browser -> loopback Flask -> wholly synthetic DBAPI provider."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
import threading
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from webapp import create_app
from conftest import Block, SENTINEL, Result, full_results


@pytest.fixture
def served(settings, provider, offline_only):
    offline_only.add(("127.0.0.1", 0))  # only for the test server's ephemeral bind
    server = make_server("127.0.0.1", 0, lambda environ, start: [], threaded=True)
    offline_only.discard(("127.0.0.1", 0))
    origin = f"http://127.0.0.1:{server.server_port}"
    offline_only.add(("127.0.0.1", server.server_port))
    app = create_app(replace(settings, origin=origin), connect=provider)
    requests = []

    server.app = app
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield origin, requests, app
    server.shutdown()
    server.server_close()
    thread.join(3)
    assert not thread.is_alive()


@pytest.fixture
def browser_page(tmp_path):
    candidates = [
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    ]
    executable = next((path for path in candidates if path.is_file()), None)
    if executable is None:
        pytest.skip("No installed Edge/Chrome; browser download is not authorized")
    with sync_playwright() as playwright:
        # A brand-new test-owned profile, never a personal browser profile.
        context = playwright.chromium.launch_persistent_context(
            str(tmp_path / "browser-profile"), executable_path=str(executable), headless=True,
            viewport={"width": 1280, "height": 960}, timezone_id="America/Los_Angeles",
            reduced_motion="reduce",
            env={"SystemRoot": r"C:\Windows", "TEMP": str(tmp_path), "TMP": str(tmp_path)},
            args=["--disable-background-networking", "--disable-component-update", "--disable-sync",
                  "--no-first-run", "--no-default-browser-check", "--disable-extensions",
                  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"],
        )
        page = context.pages[0]
        page.set_default_timeout(5000)
        yield page, context.browser.version
        context.close()


def open_page(browser_page, served):
    page, _ = browser_page
    origin, requests, _ = served
    unintended = []

    def local_only(route):
        if urlsplit(route.request.url).netloc != urlsplit(origin).netloc:
            unintended.append(route.request.url)
            route.abort()
        else:
            route.continue_()

    page.context.route("**/*", local_only)

    def record(request):
        if urlsplit(request.url).path == "/api/kpis":
            requests.append((request.method, request.post_data_buffer, request.headers.get("origin")))

    page.on("request", record)
    page.goto(origin)
    return page, requests, unintended


def ready(page):
    expect(page.locator("#results")).to_have_attribute("aria-busy", "false")


def test_default_load_apply_and_full_history_refresh(browser_page, served, provider):
    page, requests, unintended = open_page(browser_page, served)
    ready(page)
    expect(page.locator("#revenue")).to_have_text("1,250.00")
    expect(page.locator("#orders")).to_have_text("10")
    expect(page.locator("#aov")).to_have_text("125.00")
    expect(page.locator("#unique-customers")).to_have_text("8")
    expect(page.locator("#effective-range")).to_have_text("2020-01-01 — 2020-12-31 · Full history")
    expect(page.locator("#start-date")).to_have_value("2020-01-01")
    expect(page.locator("#end-date")).to_have_value("2020-12-31")
    for selector in ("#start-date", "#end-date", "#apply", "#retry"):
        expect(page.locator(selector)).to_be_enabled()
    assert requests == [("POST", b"{}", served[0])]
    assert provider.connects == 1
    page.evaluate("window.dashboardSmoke = 'same page'")

    page.locator("#start-date").fill("2020-04-01")
    page.locator("#end-date").fill("2020-04-30")
    page.locator("#end-date").press("Tab")
    expect(page.locator("#effective-range")).to_have_text("2020-01-01 — 2020-12-31 · Full history")
    expect(page.locator("#revenue")).to_have_text("1,250.00")
    assert len(requests) == 1 and provider.connects == 1

    provider.results = [
        Result(("total_revenue", "order_count", "aov"), [(Decimal("360"), 3, Decimal("120"))]),
        Result(("unique_customers",), [(2,)]),
    ]
    page.locator("#apply").click()
    ready(page)
    expect(page.locator("#effective-range")).to_have_text("2020-04-01 — 2020-04-30 · Custom period")
    expect(page.locator("#start-date")).to_have_value("2020-04-01")
    expect(page.locator("#end-date")).to_have_value("2020-04-30")
    expect(page.locator("#revenue")).to_have_text("360.00")
    expect(page.locator("#orders")).to_have_text("3")
    expect(page.locator("#aov")).to_have_text("120.00")
    expect(page.locator("#unique-customers")).to_have_text("2")
    assert requests[-1] == ("POST", b'{"start_date":"2020-04-01","end_date":"2020-04-30"}', served[0])
    assert len(requests) == 2 and provider.connects == 2 and len(provider.calls) == 5

    provider.results = full_results()
    provider.results[0].rows = [(date(2019, 1, 1), date(2021, 12, 31))]
    expect(page.locator("#retry")).to_have_text("Refresh full history")
    page.locator("#retry").click()
    ready(page)
    expect(page.locator("#effective-range")).to_have_text("2019-01-01 — 2021-12-31 · Full history")
    expect(page.locator("#start-date")).to_have_value("2019-01-01")
    expect(page.locator("#end-date")).to_have_value("2021-12-31")
    expect(page.locator("#revenue")).to_have_text("1,250.00")
    expect(page.locator("#orders")).to_have_text("10")
    expect(page.locator("#aov")).to_have_text("125.00")
    expect(page.locator("#unique-customers")).to_have_text("8")
    assert requests[-1] == ("POST", b"{}", served[0])
    assert len(requests) == 3 and provider.connects == 3 and len(provider.calls) == 8
    assert page.evaluate("window.dashboardSmoke") == "same page"
    assert not unintended

    artifacts = Path(".test-artifacts")
    artifacts.mkdir(exist_ok=True)
    page.screenshot(path=str(artifacts / "dashboard-desktop.png"), full_page=True)
    page.set_viewport_size({"width": 375, "height": 1000})
    page.screenshot(path=str(artifacts / "dashboard-mobile.png"), full_page=True)
    print("Installed browser version:", browser_page[1])


def test_visible_loading_clears_all_results(browser_page, served, provider):
    block = Block()
    provider.on_connect = block
    try:
        page, requests, unintended = open_page(browser_page, served)
        assert block.entered.wait(1)
        expect(page.locator("#status-title")).to_have_text("Loading full history")
        expect(page.locator("#retry")).to_be_disabled()
        expect(page.locator("#results")).to_have_attribute("aria-busy", "true")
        for selector in ("#revenue", "#orders", "#aov", "#unique-customers"):
            expect(page.locator(selector)).to_have_text("—")
        assert len(requests) == 1
    finally:
        block.release.set()
    ready(page)
    expect(page.locator("#status-title")).to_have_text("Full history loaded")
    assert not unintended


def test_sanitized_failure_deliberate_retry_and_no_auto_retry(browser_page, served, provider):
    provider.connect_error = RuntimeError(SENTINEL)
    page, requests, unintended = open_page(browser_page, served)
    ready(page)
    expect(page.locator("#status-title")).to_have_text("KPIs unavailable")
    expect(page.locator("#effective-range")).to_have_text("No current result")
    assert SENTINEL not in page.locator("body").inner_text()
    assert len(requests) == 1 and provider.connects == 1
    expect(page.locator("#retry")).to_have_text("Retry full history")
    provider.connect_error = None
    page.locator("#retry").click()
    ready(page)
    expect(page.locator("#status-title")).to_have_text("Full history loaded")
    assert len(requests) == 2 and provider.connects == 2
    # A refresh failure cannot keep showing previously successful cards/range.
    provider.connect_error = RuntimeError(SENTINEL)
    page.locator("#retry").click()
    ready(page)
    for selector in ("#revenue", "#orders", "#aov", "#unique-customers"):
        expect(page.locator(selector)).to_have_text("—")
    expect(page.locator("#start-date")).to_have_value("")
    assert len(requests) == 3
    assert not unintended


def test_empty_history_and_retry(browser_page, served, provider):
    provider.results = [Result(("min_date", "max_date"), [(None, None)])]
    page, requests, unintended = open_page(browser_page, served)
    ready(page)
    expect(page.locator("#status-title")).to_have_text("No history available")
    expect(page.locator("#effective-range")).to_have_text("No purchase-date history")
    expect(page.locator("#start-date")).to_have_value("")
    expect(page.locator("#end-date")).to_have_value("")
    expect(page.locator("#apply")).to_be_disabled()
    for selector in ("#revenue", "#orders", "#aov", "#unique-customers"):
        expect(page.locator(selector)).to_have_text("—")
    assert len(provider.calls) == 1
    page.locator("#retry").click()
    ready(page)
    assert len(requests) == 2 and len(provider.calls) == 2
    assert not unintended


def test_empty_population_is_not_empty_history(browser_page, served, provider):
    provider.results[1].rows = [(Decimal("0"), 0, None)]
    provider.results[2].rows = [(0,)]
    page, _, unintended = open_page(browser_page, served)
    ready(page)
    expect(page.locator("#status-title")).to_have_text("No orders in this period")
    expect(page.locator("#revenue")).to_have_text("0.00")
    expect(page.locator("#orders")).to_have_text("0")
    expect(page.locator("#aov")).to_have_text("N/A")
    expect(page.locator("#unique-customers")).to_have_text("0")
    assert not unintended


def test_untrusted_strings_never_execute_or_surface_provider_details(browser_page, served):
    _, _, app = served
    markup = '<img src=x onerror="window.pwned=true"><script>window.pwned=true</script>'

    @app.after_request
    def malicious_error(response):
        from flask import request
        if request.path == "/api/kpis":
            response = app.json.response({"status": "error", "data": None,
                "error": {"code": "provider_failure", "message": markup + SENTINEL, "issues": []}})
            response.status_code = 502
        return response

    page, _, unintended = open_page(browser_page, served)
    ready(page)
    expect(page.locator("#status-title")).to_have_text("KPIs unavailable")
    assert page.locator("img").count() == 0
    assert page.evaluate("window.pwned === undefined")
    assert SENTINEL not in page.locator("body").inner_text()
    assert not unintended


def test_visual_layout_focus_and_reduced_motion(browser_page, served):
    page, _, unintended = open_page(browser_page, served)
    ready(page)
    artifacts = Path(".test-artifacts")
    artifacts.mkdir(exist_ok=True)
    page.screenshot(path=str(artifacts / "dashboard-desktop.png"), full_page=True)
    retry = page.locator("#retry")
    retry.focus()
    assert retry.evaluate("el => el.matches(':focus-visible')")
    assert retry.evaluate("el => getComputedStyle(el).outlineStyle") != "none"
    assert page.evaluate("matchMedia('(prefers-reduced-motion: reduce)').matches")
    assert retry.evaluate("el => getComputedStyle(el).transitionDuration") == "0s"
    page.set_viewport_size({"width": 375, "height": 1000})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert page.locator(".metric-card").count() == 4
    assert all(card.is_visible() for card in page.locator(".metric-card").all())
    page.screenshot(path=str(artifacts / "dashboard-mobile.png"), full_page=True)
    print("Installed browser version:", browser_page[1])
    assert not unintended
