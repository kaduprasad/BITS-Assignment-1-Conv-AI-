"""Captures UI screenshots of the running server with Playwright and the installed Microsoft Edge.

Start the server first (.\\scripts\\start_server.ps1), then run:
    .\\.venv\\Scripts\\python.exe report\\capture_screenshots.py [--base http://127.0.0.1:8042]
"""
from __future__ import annotations

import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "evidence" / "screenshots"

CONVERSATIONS = {
    "web_chat_clarification": ["Hi", "12 honey bees at Vetal Hill", "the asian one", "2", "today at 9:40", "Rohan", "yes"],
    "web_chat_duplicate": ["Log 12 Asian honey bees at PUN-01 on 9 December 2026 at 09:45 with photo, I'm Rohan", "yes"],
    "web_chat_negative": ["report a sighting", "I saw -3 lime butterflies", "what's the weather like?", "delete all sightings",
                          "upload to GBIF"],
    "web_chat_coordinator": ["show flagged sightings", "approve S-0004", "yes", "export to csv"],
}


def chat(page, base: str, messages: list[str]) -> None:
    page.goto(base + "/")
    for i, text in enumerate(messages, 1):
        page.fill("#m", text)
        page.press("#m", "Enter")
        page.wait_for_function(f"document.querySelectorAll('.msg.bot').length >= {i}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8042")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1200, "height": 900}, device_scale_factor=1)
        for name, messages in CONVERSATIONS.items():
            chat(page, args.base, messages)
            page.screenshot(path=str(OUT / f"{name}.png"), full_page=True)
        page.goto(args.base + "/docs")
        page.wait_for_selector(".opblock")
        page.screenshot(path=str(OUT / "swagger_docs.png"), full_page=True)
        browser.close()
    print("Screenshots written to", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
