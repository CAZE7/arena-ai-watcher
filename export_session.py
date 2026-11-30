"""One-time helper to log into arena.ai and export Playwright storage_state.json."""

from pathlib import Path
from playwright.sync_api import sync_playwright

OUTPUT_FILE = Path(__file__).parent / "storage_state.json"


def main() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()
        page.goto("https://arena.ai/", wait_until="domcontentloaded")

        print("\n1. Logge dich im geöffneten Browser-Fenster bei arena.ai ein.")
        print("2. Sobald du eingeloggt bist und deine Sidebar siehst, drücke hier ENTER.")
        input()

        context.storage_state(path=str(OUTPUT_FILE))
        browser.close()
        print(f"\nFertig! Session gespeichert unter: {OUTPUT_FILE}")
        print("Kopiere den gesamten Inhalt dieser Datei in das GitHub-Secret ARENA_STORAGE_STATE.")


if __name__ == "__main__":
    main()
