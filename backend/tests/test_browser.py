"""Real Chrome + FastAPI + SQLite, replacing only external provider responses."""

import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import unquote

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.agents import critic, planner, writer
from app.config import settings
from app.main import app
from app.tools import gap_finder, plagiarism_checker

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_BROWSER") != "1", reason="requires built UI and Chromium"
)


@contextmanager
def serve(site, port):
    config = uvicorn.Config(site, host="127.0.0.1", port=port, log_level="error", access_log=False)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started
        yield
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def test_workspace(user, providers, monkeypatch, tmp_path):
    import asyncio
    import sys

    from playwright.sync_api import expect, sync_playwright

    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    frontend = FastAPI()
    dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    frontend.mount("/", StaticFiles(directory=dist, html=True))
    with sync_playwright() as playwright, serve(app, 8000), serve(frontend, 5173):
        browser = playwright.chromium.launch(channel=os.getenv("BROWSER_CHANNEL") or None)
        page = browser.new_page(viewport={"width": 1360, "height": 830})
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.route(
            "**/*",
            lambda r: (
                r.continue_()
                if r.request.url.startswith(("http://localhost:5173/", "http://localhost:8000/"))
                else r.abort()
            ),
        )
        page.set_default_timeout(12000)
        page.goto("http://localhost:5173/")
        expect(page.locator(".guest-login")).to_be_visible()
        page.locator(".idea").first.click()
        assert page.locator(".composer textarea").input_value()
        page.locator(".send-btn").click()
        page.wait_for_selector("dialog.login")
        page.keyboard.press("Escape")
        page.locator(".hero-links button").first.click()
        page.wait_for_selector("dialog.sample")
        page.locator(".source-ref").first.click()
        expect(page.locator("#passage-S1 p")).to_be_visible()
        page.keyboard.press("Escape")
        page.locator(".mode-control").click()
        page.locator(".research-options select").first.select_option("academic")
        expect(page.locator(".research-options select").nth(1)).to_have_value("papers")
        page.keyboard.press("Escape")
        page.goto("http://localhost:5173/?login=1#token=" + user[1]["Authorization"].split()[1])
        page.wait_for_selector(".sidebar-user")
        assert page.url == "http://localhost:5173/"
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.body.scrollWidth <= window.innerWidth")
        page.set_viewport_size({"width": 1360, "height": 830})

        def snapshot(name):
            if os.getenv("UI_CAPTURES"):
                page.wait_for_timeout(900)
                page.screenshot(path=str(Path(os.environ["UI_CAPTURES"]) / (name + ".png")))

        snapshot("workspace")
        writer.call_llm.return_value = writer.call_llm.return_value.replace(
            "## Findings", "## Comparison of solar panel conversion efficiency under laboratory conditions"
        )
        critic.call_llm.return_value = "VERDICT: REVISE\nFEEDBACK: Missing independent replication."
        original = planner.call_llm.return_value

        def slow_plan(*args, **kwargs):
            time.sleep(2.5)
            return original

        planner.call_llm.side_effect = slow_plan
        page.locator("textarea").fill("What did the solar panel comparison find?")
        page.locator(".composer textarea").press("Enter")
        page.wait_for_function("Object.keys(sessionStorage).some(k => k.startsWith('job-'))")
        page.wait_for_selector(".convo-composer .stop-btn")
        page.wait_for_timeout(450)

        def check_dock():
            box = page.locator(".convo-composer .composer").bounding_box()
            assert 0 <= page.viewport_size["height"] - box["y"] - box["height"] <= 20
            pane = page.locator(".convo-messages").bounding_box()
            assert pane["y"] + pane["height"] <= box["y"]

        check_dock()
        page.set_viewport_size({"width": 390, "height": 844})
        check_dock()
        page.set_viewport_size({"width": 1360, "height": 830})
        page.reload()
        page.wait_for_selector(".review-warning")
        assert planner.call_llm.call_count == 1
        expect(page.locator(".review-warning")).to_contain_text("Missing independent replication")
        for width in (320, 360, 390):
            page.set_viewport_size({"width": width, "height": 780})
            heading = page.locator(".report-toc .toc-pill").last
            expect(heading).to_contain_text("laboratory conditions")
            page.wait_for_function("""() => {
                const el = document.querySelector(".report-toc .toc-pill:last-child");
                const rect = el.getBoundingClientRect();
                return rect.left >= 0 && rect.right <= innerWidth &&
                    el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight;
            }""")
            heading.scroll_into_view_if_needed()
            snapshot(f"report-{width}")
            check_dock()
        page.set_viewport_size({"width": 1360, "height": 830})
        expect(page.locator(".markdown-body a")).to_have_attribute(
            "href", "https://example.test/study"
        )
        expect(page.locator(".source-access summary")).to_contain_text("1 unconfirmed")
        trigger = page.locator(".reader-actions button").filter(has_text="Export")
        trigger.click()
        download = page.get_by_role("link", name="Markdown", exact=True).get_attribute("href")
        exported = unquote(download.split(",", 1)[1])
        assert "Draft · needs review" in exported and "Missing independent replication" in exported
        assert "S1 · Link not checked" in exported
        import zipfile
        from xml.etree import ElementTree

        for name, ext in [("Microsoft Word","docx"),("PowerPoint","pptx"),("LaTeX","tex"),
                          ("BibTeX","bib"),("RIS","ris"),("APA 7","txt"),("IEEE","txt"),
                          ("MLA","txt"),("Chicago","txt")]:
            if not page.locator(".export-list").is_visible():
                trigger.click()
            with page.expect_download() as pending:
                page.locator(".export-list button").filter(has_text=name).click()
            file = pending.value
            assert file.suggested_filename.endswith("." + ext)
            if ext in {"docx","pptx"}:
                with zipfile.ZipFile(file.path()) as archive:
                    texts = ["".join(ElementTree.fromstring(archive.read(n)).itertext())
                             for n in archive.namelist() if n.endswith(".xml")]
                    assert "22%" in " ".join(texts)
            else:
                assert "example.test/study" in file.path().read_text(encoding="utf8")
        page.evaluate("""() => {
          const append = document.body.append.bind(document.body);
          document.body.append = node => {
            append(node);
            if (node.tagName === "IFRAME") {
              document.body.append = append;
              node.contentWindow.print = () => { window.printLayout = node.contentDocument.body.innerHTML; };
            }
          };
        }""")
        trigger.click()
        page.locator(".export-list button").filter(has_text="Print / PDF").click()
        page.wait_for_function("Boolean(window.printLayout)")
        preview = browser.new_page()
        preview.set_content(page.evaluate("window.printLayout"))
        import io

        from pypdf import PdfReader
        pdf = PdfReader(io.BytesIO(preview.pdf()))
        assert len(pdf.pages) >= 2
        assert "22%" in " ".join(p.extract_text() for p in pdf.pages)
        preview.close()
        page.locator(".sources summary").click()
        expect(page.locator(".sources details p")).to_contain_text("22%")
        page.locator(".claim-map > summary").click()
        page.locator(".claim-map details summary").first.click()
        page.get_by_text("Flag claim", exact=True).first.click()
        expect(page.locator(".annotations")).to_contain_text("Flagged")
        page.locator(".claim-review textarea").first.fill("Check the measured output [S1].")
        page.get_by_text("Save proposed edit", exact=True).first.click()
        expect(page.locator(".annotations")).to_contain_text("Check the measured output")
        expect(page.locator(".markdown-body")).not_to_contain_text("Check the measured output")
        page.locator(".claim-map > summary").click()
        snapshot("review")
        check_dock()
        page.locator(".convo-messages").evaluate("el => el.scrollTop = 0")
        check_dock()
        page.get_by_role("button", name="Focus", exact=True).click()
        page.keyboard.press("Escape")
        page.locator(".markdown-body p").first.evaluate("""p => {
          const range = document.createRange();
          range.selectNodeContents(p);
          const s = window.getSelection();
          s.removeAllRanges(); s.addRange(range);
          p.dispatchEvent(new MouseEvent("mouseup", {bubbles:true}));
        }""")
        page.get_by_label("Note", exact=True).fill("Check the comparison")
        page.get_by_text("Save highlight", exact=True).click()
        expect(page.locator(".annotations")).to_contain_text("Check the comparison")
        expect(page.locator(".markdown-body mark").first).to_contain_text("22%")
        page.evaluate("window.getSelection().removeAllRanges()")
        page.locator(".composer textarea").fill("Which panel performed better?")
        page.locator(".composer textarea").press("Enter")
        expect(page.locator(".followup-a")).to_contain_text("22%")
        page.locator(".new-chat-btn").click()
        page.wait_for_selector(".hero")
        page.locator(".organise").first.click()
        editor = page.locator(".library-editor[open]")
        editor.get_by_label("Display name").fill("Panel comparison")
        editor.get_by_label("Folder").fill("Photovoltaics")
        editor.get_by_label("Favourite").check()
        editor.get_by_role("button", name="Save", exact=True).click()
        expect(page.locator(".history-query").first).to_contain_text("Panel comparison")
        page.get_by_label("Search reports").fill("photovoltaics")
        page.get_by_label("Favourites only").check()
        expect(page.locator(".history-query").first).to_contain_text("Photovoltaics")
        page.locator(".history-item").first.click()
        expect(page.locator(".review-warning")).to_contain_text("Missing independent replication")
        expect(page.locator(".annotations")).to_contain_text("Check the comparison")
        expect(page.locator(".markdown-body mark").first).to_contain_text("22%")
        monkeypatch.setattr(settings, "tavily_api_key", "fixture")
        monkeypatch.setattr(plagiarism_checker, "_wikipedia", Mock(side_effect=TimeoutError))
        monkeypatch.setattr(plagiarism_checker, "_tavily", Mock(side_effect=TimeoutError))
        page.locator(".sidebar-nav-item").filter(has_text="Plagiarism").click()
        page.locator(".tool-textarea").fill(
            "A sentence long enough to be sampled by the matching tool."
        )
        page.locator(".primary-btn").click()
        expect(page.locator(".result-box")).to_contain_text("Check unavailable")
        expect(page.locator(".result-box")).not_to_contain_text("100/100")
        page.locator(".sidebar-nav-item").filter(has_text="Writing Style").click()
        page.wait_for_selector(".tool-page-title:text('Writing Style')")
        page.locator(".tool-textarea").fill("This is a sample sentence that can be measured. " * 12)
        page.locator(".primary-btn").click()
        expect(page.locator(".result-box")).to_contain_text("Style repetition index")
        page.locator(".tool-textarea").fill("Too short.")
        expect(page.locator(".primary-btn")).to_be_disabled()
        expect(page.locator(".result-box")).to_have_count(0)
        expect(page.locator(".tool-hint").last).to_contain_text("2 words")
        page.locator(".sidebar-nav-item").filter(has_text="Research Gaps").click()
        page.wait_for_selector(".tool-page-title:text('Research Gaps')")
        page.locator(".tool-textarea").fill("The trial had no control group.")
        page.route("**/api/research-gaps", lambda route: None)
        page.locator(".primary-btn").click()
        expect(page.get_by_text("Waiting for limitations", exact=False)).to_be_visible()
        page.get_by_role("button", name="Cancel", exact=True).click()
        expect(page.locator(".primary-btn")).to_contain_text("Retry analysis")
        page.unroute("**/api/research-gaps")
        doc = browser.new_page()
        doc.set_content(
            "<p>"
            + "The sample describes measurements of solar panel output. " * 300
            + "</p><p style='break-before:page'>LastPageMarker</p>"
        )
        doc.pdf(path=str(tmp_path / "sample.pdf"))
        doc.close()
        monkeypatch.setattr(gap_finder, "call_llm", Mock(return_value="LastPageMarker"))
        page.locator(".sidebar-nav-item").filter(has_text="PDF Chat").click()
        page.locator("#pdf-input").set_input_files(tmp_path / "sample.pdf")
        page.locator(".chat-input").fill("What does the final page say?")
        page.locator(".chat-send-btn").click()
        expect(page.locator(".page-context")).to_contain_text("Selected excerpts")
        assert "LastPageMarker" in gap_finder.call_llm.call_args.args[1]
        page.locator(".new-chat-btn").click()
        page.wait_for_selector(".hero")
        from test_report_cache import approved

        from app import db, report_cache

        monkeypatch.setattr(settings, "report_cache_enabled", True)
        question = "How are sodium-ion batteries changing electric vehicles?"
        options = dict(mode="deep", scope="all", format="report")
        key, ttl = report_cache.policy(question, options)
        with db.get_conn() as conn:
            result = approved()
            result["related_papers"] = [dict(title="Battery study", url="https://example.org/study",
                                              pdf_url="https://example.org/study.pdf", authors=["Author"], year=2025)]
            report_cache.store(conn.cursor(), key, ttl, result, time.time())
        calls = planner.call_llm.call_count
        page.locator(".composer textarea").fill(question)
        page.locator(".composer textarea").press("Enter")
        expect(page.locator(".cache-info")).to_contain_text("No new model calls")
        assert planner.call_llm.call_count == calls
        expect(page.locator(".papers")).to_contain_text("Battery study")
        page.route("https://example.org/study.pdf", lambda route: route.fulfill(
            path=str(tmp_path / "sample.pdf"), headers={"Access-Control-Allow-Origin": "*"}))
        page.get_by_text("Chat with paper", exact=True).click()
        expect(page.locator(".pdf-filename")).to_contain_text("Battery study.pdf")
        page.get_by_role("button", name="Research", exact=True).click()
        expect(page.locator(".cache-info")).to_be_visible()
        with page.expect_request("**/api/research") as request:
            page.get_by_text("Generate fresh report", exact=True).click()
        assert request.value.post_data_json == dict(query=question, force_refresh=True, **options)
        page.wait_for_selector(".review-warning")
        assert planner.call_llm.call_count == calls + 1
        page.locator(".new-chat-btn").click()
        page.wait_for_selector(".hero")
        planner.call_llm.side_effect = RuntimeError("Private error details")
        page.locator("textarea").fill("Test a failed provider")
        page.locator(".composer textarea").press("Enter")
        page.wait_for_selector(".error-bar")
        expect(page.locator(".error-bar")).to_contain_text("Research failed")
        expect(page.locator(".error-retry")).to_have_count(0)
        page.locator(".history-item").first.click()
        page.wait_for_selector(".report-panel")
        page.locator(".sidebar-user").click()
        page.locator(".user-menu-signout").click()
        page.wait_for_selector(".guest-login")
        expect(page.locator(".report-panel, .history-item, .chat-box")).to_have_count(0)
        assert not page.evaluate("sessionStorage.getItem('token')")
        assert not errors
        browser.close()
