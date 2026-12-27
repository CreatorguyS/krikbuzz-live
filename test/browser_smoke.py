"""Browser E2E against an isolated local app, with mobile and desktop viewports."""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import httpx
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
PORT = 18744
URL = f"http://127.0.0.1:{PORT}"


def test_ui():
    with sync_playwright() as p:
        options = {"headless": True}
        if os.getenv("CHROMIUM_PATH"):
            options["executable_path"] = os.environ["CHROMIUM_PATH"]
        browser = p.chromium.launch(**options)
        try:
            context = browser.new_context(
                viewport={"width": 390, "height": 844},
                is_mobile=True,
                has_touch=True,
                device_scale_factor=2,
            )
            page = context.new_page()
            page.goto(URL)
            expect(page.locator("#connection")).to_contain_text("Connected", timeout=15000)
            assert "/" in page.locator("#score").inner_text()
            nav = page.get_by_role("navigation", name="Main navigation")
            expect(nav).to_be_visible()
            nav.get_by_role("link", name="Predictions").click()
            expect(page.locator("#predictions")).to_be_in_viewport(timeout=10000)
            nav.get_by_role("link", name="Fan zone").click()
            expect(page.locator("#chat")).to_be_in_viewport(timeout=10000)
            nav.get_by_role("link", name="Live match").click()
            expect(page.locator("#live")).to_be_in_viewport(timeout=10000)
            print("Mobile navigation jumps directly to predictions and chat.")
            page.locator("#account").click()
            page.locator("#signup-tab").click()
            page.locator("#name").fill("Browser Fan")
            page.locator("#email").fill("browserfan@example.test")
            page.locator("#password").fill("browser-test-password")
            page.locator("#auth-form button[type=submit]").click()
            expect(page.locator("#account")).to_contain_text("Browser Fan")
            # The simulator may start the target over while the click is in
            # flight. A correctly rejected late prediction is not an app failure.
            # Retry only the specifically expected 409 with a refreshed target,
            # and require an actual 201 plus persistence. Don't retry other errors.
            for attempt in range(3):
                prior_target = page.locator("#predict-label").inner_text()
                with page.expect_response(
                    lambda r: r.request.method == "POST" and r.url.endswith("/api/matches/demo/predictions")
                ) as outcome:
                    page.locator("[data-bucket='6-10']").click()
                response = outcome.value
                if response.status == 201:
                    prediction = response.json()["prediction"]
                    break
                assert response.status == 409, (response.status, response.text())
                assert response.json()["detail"] == "Prediction locked or not the upcoming over"
                expect(page.locator("#predict-label")).not_to_have_text(prior_target, timeout=8000)
            else:
                raise AssertionError("No on-time prediction accepted within three over transitions")
            token = page.evaluate("JSON.parse(localStorage.getItem('krikbuzz-session')).token")
            persisted = httpx.get(
                URL + "/api/matches/demo/predictions/me",
                headers={"Authorization": "Bearer " + token}, trust_env=False, timeout=5
            )
            assert persisted.status_code == 200
            assert any(
                p["innings"] == prediction["innings"] and p["over"] == prediction["over"] and p["bucket"] == prediction["bucket"]
                for p in persisted.json()["predictions"]
            ), "Accepted prediction must persist in the authenticated history"
            print("Browser prediction accepted and persisted, including over-rollover handling.")
            page.locator("#chat-text").fill("Excellent cricket!")
            page.locator("#chat-form button[type=submit]").click()
            expect(page.locator("#messages")).to_contain_text("Excellent cricket!", timeout=10000)
            # An idle-first simulator may not have emitted a ball by the end of
            # signup/chat. Wait for an actual rendered and cached delivery.
            page.wait_for_function(
                "() => (JSON.parse(localStorage.getItem('krikbuzz-score') || 'null')?.ball?.seq || 0) > 0",
                timeout=12000,
            )
            expect(page.locator("#whatif-run")).to_be_enabled(timeout=12000)
            page.locator("#whatif-run").click()
            expect(page.locator("#whatif-results")).to_be_visible(timeout=10000)
            expect(page.locator("#whatif-status")).to_contain_text("Pinned to delivery #")
            expect(page.locator("#whatif-assumption")).to_contain_text("not a win forecast")
            before = page.evaluate("JSON.parse(localStorage.getItem('krikbuzz-score')).ball.seq")
            page.close()
            # The test must exercise a real missed delivery during the short
            # reconnect grace, not assume a fixed wall-clock delay is enough.
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                observed = httpx.get(URL + "/api/matches", trust_env=False, timeout=2).json()["matches"][0]["lastSeq"]
                if observed > before:
                    break
                time.sleep(0.2)
            else:
                raise AssertionError("No missed delivery observed during reconnect grace")
            page = context.new_page()
            page.goto(URL)
            expect(page.locator("#connection")).to_contain_text("Connected", timeout=15000)
            expect(page.locator("#recap-label")).to_contain_text("Welcome back", timeout=10000)
            assert int(page.locator("#seq").inner_text().split()[-1]) > before
            print("Mobile viewport signup, prediction, chat, and reconnect recap passed.")
            desktop = browser.new_context(viewport={"width": 1440, "height": 900})
            d = desktop.new_page()
            d.goto(URL)
            expect(d.locator("#connection")).to_contain_text("Connected", timeout=15000)
            expect(d.locator("#radar-value")).not_to_contain_text("—", timeout=10000)
            expect(d.locator("#whatif-run")).to_be_enabled(timeout=12000)
            d.locator("#whatif-outcome").select_option("W")
            d.locator("#whatif-run").click()
            expect(d.locator("#whatif-results")).to_be_visible(timeout=10000)
            expect(d.locator("#whatif-cards")).to_contain_text("What if · W")
            print("Desktop viewport connected, momentum rendered, and what-if lab passed.")
            # Offline bonus: this browser has a service-worker shell and cached
            # score; no fresh data or writes are possible while offline.
            d.wait_for_function(
                "() => Boolean(navigator.serviceWorker && navigator.serviceWorker.controller)",
                timeout=15000,
            )
            d.wait_for_function(
                "() => (JSON.parse(localStorage.getItem('krikbuzz-score') || 'null')?.ball?.seq || 0) > 0",
                timeout=12000,
            )
            desktop.set_offline(True)
            cached = d.evaluate("JSON.parse(localStorage.getItem('krikbuzz-score')).ball")
            d.reload(wait_until="domcontentloaded")
            restored = d.evaluate("JSON.parse(localStorage.getItem('krikbuzz-score')).ball")
            assert restored["seq"] >= cached["seq"] > 0
            expect(d.locator("#score")).to_contain_text(str(restored["score"]["runs"]) + "/" + str(restored["score"]["wickets"]), timeout=10000)
            expect(d.locator("#seq")).to_have_text("SEQ " + str(restored["seq"]), timeout=10000)
            desktop.set_offline(False)
            print("Offline PWA reload preserved cached scorecard and sequence.")
        finally:
            browser.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        env = {
            **os.environ,
            "KRIKBUZZ_TEST_MODE":"1","DATABASE_PATH": d + "/browser.sqlite",
            "LLM_API_KEY": "",
            "BALL_INTERVAL": "2.5",
        }
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(PORT),
                "--log-level",
                "warning",
            ],
            cwd=ROOT,
            env=env,
        )
        try:
            for _ in range(100):
                try:
                    if (
                        httpx.get(URL + "/api/health", trust_env=False, timeout=1).status_code
                        == 200
                    ):
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.1)
            test_ui()
        finally:
            proc.terminate()
            proc.wait(timeout=10)
