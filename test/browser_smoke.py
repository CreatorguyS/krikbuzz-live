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
            page.locator("#account").click()
            page.locator("#signup-tab").click()
            page.locator("#name").fill("Browser Fan")
            page.locator("#email").fill("browserfan@example.test")
            page.locator("#password").fill("browser-test-password")
            page.locator("#auth-form button[type=submit]").click()
            expect(page.locator("#account")).to_contain_text("Browser Fan")
            page.locator("[data-bucket='6-10']").click()
            expect(page.locator("#predict-hint")).to_contain_text("Locked in", timeout=8000)
            page.locator("#chat-text").fill("Excellent cricket!")
            page.locator("#chat-form button[type=submit]").click()
            expect(page.locator("#messages")).to_contain_text("Excellent cricket!", timeout=10000)
            before = page.locator("#seq").inner_text()
            page.close()
            time.sleep(5)
            page = context.new_page()
            page.goto(URL)
            expect(page.locator("#connection")).to_contain_text("Connected", timeout=15000)
            expect(page.locator("#recap-label")).to_contain_text("Welcome back", timeout=10000)
            assert page.locator("#seq").inner_text() != before
            print("Mobile viewport signup, prediction, chat, and reconnect recap passed.")
            desktop = browser.new_context(viewport={"width": 1440, "height": 900})
            d = desktop.new_page()
            d.goto(URL)
            expect(d.locator("#connection")).to_contain_text("Connected", timeout=15000)
            expect(d.locator("#radar-value")).not_to_contain_text("—", timeout=10000)
            print("Desktop viewport connected and momentum rendered.")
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
