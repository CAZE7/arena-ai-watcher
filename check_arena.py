"""Headless Playwright monitor for arena.ai that sends ntfy.sh push alerts on status changes."""

import json
import os
import re
import sys
from pathlib import Path

import requests
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

STATE_FILE = Path("last_state.json")

DONE_PATTERNS = re.compile(
    r"(create pr|war diese aufgabe erfolgreich|completed|fertig)", re.IGNORECASE
)
ERROR_PATTERNS = re.compile(
    r"(canceled|cancelled|abgebrochen|failed|error|fehler|rate limit|timed out)",
    re.IGNORECASE,
)
REVIEW_PATTERNS = re.compile(
    r"(needs review|restart|neu starten|waiting for|ausstehend|retry)", re.IGNORECASE
)


def send_ntfy(topic: str, title: str, message: str) -> None:
    url = f"https://ntfy.sh/{topic}"
    resp = requests.post(
        url,
        data=message.encode("utf-8"),
        headers={"Title": title},
        timeout=15,
    )
    resp.raise_for_status()
    print(f"ntfy push sent: {title} - {message}")


def load_last_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_last_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def normalize_cookies(raw_cookies: list[dict]) -> list[dict]:
    """Convert Cookie-Editor JSON exports into Playwright-compatible cookie dicts."""
    same_site_map = {
        "no_restriction": "None",
        "none": "None",
        "lax": "Lax",
        "strict": "Strict",
    }
    normalized: list[dict] = []
    for c in raw_cookies:
        if not c.get("name") or "value" not in c or not c.get("domain"):
            continue
        cookie: dict = {
            "name": str(c["name"]),
            "value": str(c["value"]),
            "domain": str(c["domain"]),
            "path": str(c.get("path") or "/"),
            "secure": bool(c.get("secure", False)),
            "httpOnly": bool(c.get("httpOnly", False)),
        }
        raw_ss = str(c.get("sameSite") or "").strip().lower()
        if raw_ss in same_site_map:
            cookie["sameSite"] = same_site_map[raw_ss]
            if cookie["sameSite"] == "None":
                cookie["secure"] = True

        exp = c.get("expires") if "expires" in c else c.get("expirationDate")
        if isinstance(exp, (int, float)) and exp > 0:
            cookie["expires"] = float(exp)

        normalized.append(cookie)
    return normalized


def build_context(browser, raw_storage: str):
    parsed = json.loads(raw_storage)
    if isinstance(parsed, dict) and "cookies" in parsed:
        return browser.new_context(storage_state=parsed)
    if isinstance(parsed, list):
        context = browser.new_context()
        cookies = normalize_cookies(parsed)
        if not cookies:
            raise ValueError("Cookie list in ARENA_STORAGE_STATE is empty or invalid.")
        context.add_cookies(cookies)
        return context
    raise ValueError("ARENA_STORAGE_STATE must be Playwright storage_state JSON or a Cookie-Editor JSON array.")


def classify_text(text: str) -> str | None:
    if ERROR_PATTERNS.search(text):
        return "canceled_or_error"
    if REVIEW_PATTERNS.search(text):
        return "needs_review_or_restart"
    if DONE_PATTERNS.search(text):
        return "done"
    return None


def main() -> int:
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    raw_storage = os.environ.get("ARENA_STORAGE_STATE", "").strip()

    if not topic:
        print("ERROR: NTFY_TOPIC environment variable is missing.", file=sys.stderr)
        return 1
    if not raw_storage:
        print("ERROR: ARENA_STORAGE_STATE environment variable is missing.", file=sys.stderr)
        return 1

    last_state = load_last_state()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = build_context(browser, raw_storage)
        page = context.new_page()

        try:
            page.goto("https://arena.ai/", wait_until="networkidle", timeout=45000)
        except PlaywrightTimeoutError:
            page.goto("https://arena.ai/", wait_until="domcontentloaded", timeout=45000)

        page.wait_for_timeout(3000)
        body_text = page.inner_text("body")

        # Check for login wall or bot/CAPTCHA gate
        if "Log in" in body_text and "Sign up for free" in body_text:
            status_key = "auth_expired"
            if last_state.get("global_status") != status_key:
                send_ntfy(
                    topic,
                    "Arena.ai: Login abgelaufen",
                    "Deine Arena.ai-Session ist abgelaufen. Bitte Cookies neu exportieren und ARENA_STORAGE_STATE aktualisieren.",
                )
                save_last_state({"global_status": status_key, "sessions": {}})
            browser.close()
            return 0

        if any(gate in body_text.lower() for gate in ("verify you are human", "captcha", "cloudflare")):
            status_key = "blocked_captcha"
            if last_state.get("global_status") != status_key:
                send_ntfy(
                    topic,
                    "Arena.ai: Prüfung blockiert",
                    "Arena.ai zeigt in GitHub Actions eine Bot-/CAPTCHA-Prüfung.",
                )
                save_last_state({"global_status": status_key, "sessions": {}})
            browser.close()
            return 0

        # Collect session links from the sidebar (/agent/ or /c/ links)
        links = page.eval_on_selector_all(
            "a[href*='/agent/'], a[href*='/c/']",
            "els => els.map(e => ({ href: e.getAttribute('href'), title: (e.innerText || '').trim() })).slice(0, 10)",
        )

        current_sessions: dict[str, str] = {}
        notifications: list[str] = []
        prev_sessions: dict[str, str] = last_state.get("sessions", {})

        for item in links:
            href = item.get("href") or ""
            title = (item.get("title") or href).splitlines()[0][:60]
            if not href:
                continue

            full_url = href if href.startswith("http") else f"https://arena.ai{href}"
            try:
                page.goto(full_url, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(2000)
                session_text = page.inner_text("main") if page.locator("main").count() else page.inner_text("body")
            except Exception as exc:
                print(f"Skipping {full_url}: {exc}")
                continue

            status = classify_text(session_text[-3000:]) or "running_or_idle"
            current_sessions[href] = status

            if status in {"done", "canceled_or_error", "needs_review_or_restart"}:
                if prev_sessions.get(href) != status:
                    label = {
                        "done": "Fertig (Review/PR)",
                        "canceled_or_error": "Abgebrochen / Fehler",
                        "needs_review_or_restart": "Neustart / Review nötig",
                    }[status]
                    notifications.append(f"- {title}: {label}")

        browser.close()

    if notifications:
        msg = "\n".join(notifications[:5])
        send_ntfy(topic, "Arena.ai Status-Update", msg)
    else:
        print("No new status changes detected.")

    save_last_state({"global_status": "ok", "sessions": current_sessions})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
