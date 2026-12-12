"""
Checks the Mülheim an der Ruhr Ausländeramt booking site for a free
"Verlängerung Aufenthaltserlaubnis" (students) appointment and sends a
Telegram alert when one appears.

It only LOOKS. It never books and never enters personal data.

Environment variables (set as GitHub Secrets):
  TELEGRAM_BOT_TOKEN  the token BotFather gave you
  TELEGRAM_CHAT_ID    your chat id (a number)
Optional:
  FORCE_RUN=1      ignore the 08:00-18:59 German-time window (for testing)
  TEST_ALERT=1     send a test Telegram message and exit
"""

import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

URL = "https://terminvergabe.muelheim-ruhr.de/"
BERLIN = ZoneInfo("Europe/Berlin")
START_HOUR, END_HOUR = 8, 18  # checks run 08:00 to 18:59 German time


def send_telegram(text: str) -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise SystemExit("Telegram secrets missing, cannot send alert.")
    data = urllib.parse.urlencode(
        {"chat_id": chat_id, "text": text, "disable_web_page_preview": "true"}
    ).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
    with urllib.request.urlopen(req, timeout=30) as r:
        print("Telegram answered:", r.status)


def check() -> tuple[bool, str]:
    """Returns (appointment_available, page_summary)."""
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(locale="de-DE", viewport={"width": 1280, "height": 1000})
        page.set_default_timeout(30_000)
        try:
            page.goto(URL, wait_until="domcontentloaded")

            # Cookie banner: decline if shown
            try:
                page.get_by_role("button", name="Ablehnen").click(timeout=5_000)
            except PWTimeout:
                pass

            # Step 1: Ausländeramt
            page.get_by_role("button", name="Ausländeramt", exact=True).click()

            # Step 2: Students section -> 1 x Verlängerung Aufenthaltserlaubnis
            page.get_by_role("tab", name="Studierende und Anerkennung der Berufsqualifikation").click()
            page.get_by_role(
                "button", name="Erhöhen der Anzahl des Anliegens Verlängerung Aufenthaltserlaubnis"
            ).click()
            page.locator("#WeiterButton").click()

            # Document checklist dialog: tick every box, then OK
            dialog = page.get_by_role("dialog")
            dialog.wait_for()
            boxes = dialog.get_by_role("checkbox")
            for i in range(boxes.count()):
                box = boxes.nth(i)
                if not box.is_checked():
                    box.evaluate("el => el.click()")
            dialog.locator("button", has_text="OK").click()

            # Step 3: location (Leineweberstr. 18) -> Weiter
            page.wait_for_url("**/location**")
            page.get_by_role("button", name="Weiter", exact=True).click()

            # Step 4: result
            page.wait_for_url("**/suggest**")
            page.wait_for_load_state("networkidle")
            title = page.title()
            body = page.locator("main, body").first.inner_text()
            page.screenshot(path="result.png", full_page=True)

            none_left = (
                "Keine Zeiten verfügbar" in title
                or "Kein freier Termin" in body
                or "keine Termine" in body.lower()
            )
            summary = " ".join(body.split())[:700]
            return (not none_left), summary
        except Exception:
            page.screenshot(path="error.png", full_page=True)
            raise
        finally:
            browser.close()


def main() -> int:
    now = datetime.now(BERLIN)

    if os.environ.get("TEST_ALERT") == "1":
        send_telegram(f"✅ Test from your Mülheim appointment checker ({now:%d.%m. %H:%M} German time).")
        return 0

    if os.environ.get("FORCE_RUN") != "1" and not (START_HOUR <= now.hour <= END_HOUR):
        print(f"{now:%H:%M} German time is outside {START_HOUR}:00-{END_HOUR}:59, skipping.")
        return 0

    available, summary = check()
    if available:
        msg = (
            f"🚨 Mülheim Ausländeramt: appointment AVAILABLE ({now:%d.%m. %H:%M} German time)!\n"
            "Verlängerung Aufenthaltserlaubnis (Studierende).\n"
            f"Book now: {URL}\n\n{summary}"
        )
        print(msg)
        send_telegram(msg)
    else:
        print(f"No appointment available at {now:%d.%m.%Y %H:%M} German time.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
