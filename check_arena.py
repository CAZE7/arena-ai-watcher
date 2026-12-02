"""Arena.ai Agent-Monitor - direkte JSON-API, OHNE Browser / OHNE CAPTCHA.

Die alte Version hat einen headless-Browser (Playwright/Chromium) benutzt. Der wird
von Cloudflare Turnstile auf arena.ai als Bot erkannt -> "Verify you are human".
Diese Version ruft stattdessen die JSON-API auf, die auch die Arena-Webseite nutzt:

  GET https://arena.ai/nextjs-api/bootstrap-user      -> ist die Session gültig?
  GET https://arena.ai/api/history/unified?type=agentic&limit=50
        -> liefert Agent-Sessions inkl. Status:
           codingSessionStatus ∈ {active, pr_open, closed, pr_merged, error}

Authentifizierung erfolgt über die exportierten Browser-Cookies. Es wird kein
Browser gestartet und kein CAPTCHA-Flow benötigt.

Hinweis: Cookies werden aus Sicherheitsgründen nicht dauerhaft gecacht (besonders
in öffentlichen Repositories). Wenn die Session abläuft, musst du die Cookies neu
exportieren und das Secret ARENA_STORAGE_STATE aktualisieren.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlencode

import requests

BASE = "https://arena.ai"
STATE_FILE = Path("last_state.json")

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

STATUS_LABELS = {
    "active": "wartet auf deine Antwort",
    "pr_open": "PR offen - Review noetig",
    "pr_merged": "fertig - PR gemerged",
    "closed": "geschlossen",
    "error": "Fehler / abgebrochen",
}
NOTIFY_STATUSES = {"active", "pr_open", "pr_merged", "closed", "error"}


class AuthExpired(Exception):
    """Session/Cookies sind abgelaufen oder ungueltig."""


class Blocked(Exception):
    """Unerwartete HTML-/Cloudflare-Antwort statt JSON."""


def _ascii_header(s: str) -> str:
    """HTTP-Header muessen Latin-1 sein. Ersetzt problematische Zeichen."""
    return s.encode("latin-1", errors="replace").decode("latin-1")


def _retry(fn, retries: int = 3, delay: float = 2.0):
    """Einfache Retry-Logik fuer Netzwerkaufrufe."""
    last_exc = None
    for attempt in range(retries):
        try:
            return fn()
        except (requests.RequestException, ConnectionError, TimeoutError) as exc:
            last_exc = exc
            if attempt < retries - 1:
                time.sleep(delay * (attempt + 1))
    raise last_exc  # type: ignore[misc]


def send_ntfy(topic: str, title: str, message: str,
              priority: str = "default", click: str | None = None,
              tags: str | None = None) -> None:
    def _do():
        headers = {
            "Title": _ascii_header(title),
            "Priority": priority,
        }
        if click:
            headers["Click"] = click
        if tags:
            headers["Tags"] = tags
        resp = requests.post(
            f"https://ntfy.sh/{topic}",
            data=message.encode("utf-8"),
            headers=headers,
            timeout=20,
        )
        resp.raise_for_status()
        return resp

    _retry(_do)
    print(f"ntfy push sent: {title} - {message[:80]}...")


def parse_cookie_export(raw: str) -> list[dict]:
    """Akzeptiert Cookie-Editor-JSON (Liste) oder Playwright storage_state (Dict)."""
    parsed = json.loads(raw)
    if isinstance(parsed, dict) and "cookies" in parsed:
        cookies = parsed["cookies"]
    elif isinstance(parsed, list):
        cookies = parsed
    else:
        raise ValueError(
            "ARENA_STORAGE_STATE muss ein Cookie-Editor-JSON-Array oder ein "
            "Playwright storage_state-Objekt sein."
        )
    out: list[dict] = []
    for c in cookies:
        name = c.get("name")
        domain = str(c.get("domain") or "")
        if not name or "value" not in c or "arena.ai" not in domain:
            continue
        out.append({
            "name": str(name),
            "value": str(c["value"]),
            "domain": domain,
            "path": str(c.get("path") or "/"),
        })
    if not out:
        raise ValueError("Keine arena.ai-Cookies im Export gefunden.")
    return out


def make_session(cookies: list[dict]) -> requests.Session:
    s = requests.Session()
    s.headers.update({
        "User-Agent": UA,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": f"{BASE}/agent",
        "Origin": BASE,
    })
    for c in cookies:
        s.cookies.set(c["name"], c["value"], domain=c["domain"], path=c["path"])
    return s


def api_get(s: requests.Session, path: str) -> requests.Response:
    def _do():
        r = s.get(f"{BASE}{path}", timeout=30)
        ctype = r.headers.get("content-type", "")
        if "text/html" in ctype or r.headers.get("cf-mitigated"):
            raise Blocked(f"HTML/Challenge statt JSON fuer {path} (status {r.status_code}).")
        return r
    return _retry(_do)


def check_auth(s: requests.Session) -> dict:
    r = api_get(s, "/nextjs-api/bootstrap-user")
    if r.status_code != 200:
        raise AuthExpired(f"bootstrap-user lieferte HTTP {r.status_code}.")
    data = r.json()
    if not data.get("user"):
        raise AuthExpired("bootstrap-user: kein eingeloggter User (Cookies abgelaufen).")
    return data


def fetch_agent_sessions(s: requests.Session, max_pages: int = 5) -> dict[str, dict]:
    sessions: dict[str, dict] = {}
    cursor: str | None = None
    for _ in range(max_pages):
        params = {"type": "agentic", "limit": "50", "includeArchived": "false"}
        if cursor:
            params["cursor"] = cursor
        r = api_get(s, "/api/history/unified?" + urlencode(params))
        if r.status_code == 401:
            raise AuthExpired("history/unified: HTTP 401 (Cookies abgelaufen).")
        r.raise_for_status()
        data = r.json()
        for e in data.get("entries", []):
            if e.get("type") != "agentic":
                continue
            sid = e.get("id")
            if not sid:
                continue
            sessions[sid] = {
                "title": (e.get("title") or sid).strip(),
                "status": e.get("codingSessionStatus"),
                "updated_at": e.get("updatedAt"),
            }
        pg = data.get("pagination") or {}
        if pg.get("hasMore") and pg.get("cursor"):
            cursor = pg["cursor"]
        else:
            break
    return sessions


def fetch_pr_url(s: requests.Session, sid: str) -> str | None:
    """Best-effort: PR-URL aus dem Session-Detail holen."""
    try:
        r = api_get(s, f"/api/coding-agent/sessions/{sid}")
        if r.status_code != 200:
            return None
        data = r.json()
        for pr in reversed(data.get("previousPullRequests") or []):
            if pr.get("pullRequestUrl"):
                return pr["pullRequestUrl"]
    except Exception:  # noqa: BLE001
        pass
    return None


def load_last_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {}
    return {}


def save_last_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def notify_once(topic: str, last_state: dict, key: str,
                title: str, message: str, priority: str = "default",
                tags: str | None = None) -> None:
    if last_state.get("global_status") != key:
        send_ntfy(topic, title, message, priority=priority, tags=tags)
    save_last_state({"global_status": key, "sessions": {}})


def run(diagnose: bool = False) -> int:
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    raw_secret = os.environ.get("ARENA_STORAGE_STATE", "").strip()

    if not raw_secret:
        print("ERROR: ARENA_STORAGE_STATE fehlt. Bitte Cookie-Export als Secret hinterlegen.", file=sys.stderr)
        return 1
    if not topic and not diagnose:
        print(
            "ERROR: NTFY_TOPIC fehlt. Lege das Repository-Secret NTFY_TOPIC an "
            "(Settings -> Secrets and variables -> Actions). Fuer einen reinen "
            "Diagnose-Lauf wird NTFY_TOPIC nicht benoetigt.",
            file=sys.stderr,
        )
        return 1

    try:
        cookies = parse_cookie_export(raw_secret)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: Cookie-Export ungueltig: {exc}", file=sys.stderr)
        return 1

    s = make_session(cookies)
    last_state = load_last_state()

    try:
        user = check_auth(s)
        sessions = fetch_agent_sessions(s)
    except AuthExpired as exc:
        print(f"AUTH EXPIRED: {exc}")
        if diagnose:
            print("\nNICHT EINGELOGGT - Cookies abgelaufen oder falsch.")
            print("   Loesung: Auf https://arena.ai/ neu einloggen, Cookies neu")
            print("   exportieren und ARENA_STORAGE_STATE aktualisieren.")
            return 2
        notify_once(
            topic, last_state, "auth_expired",
            "Arena.ai: Login abgelaufen",
            "Deine Arena.ai-Session ist abgelaufen. Bitte Cookies neu aus dem "
            "Browser exportieren und das Secret ARENA_STORAGE_STATE aktualisieren.",
            priority="high", tags="warning",
        )
        return 0
    except Blocked as exc:
        print(f"BLOCKED: {exc}")
        if diagnose:
            print("\nBLOCKIERT - HTML-/Cloudflare-Antwort statt JSON.")
            return 3
        notify_once(
            topic, last_state, "blocked",
            "Arena.ai: Pruefung blockiert",
            "Unerwartete HTML-/Cloudflare-Antwort. Bitte spaeter erneut versuchen.",
            priority="high", tags="warning",
        )
        return 0
    except requests.RequestException as exc:
        print(f"NETWORK ERROR: {exc}", file=sys.stderr)
        return 1

    if diagnose:
        u = user.get("user") or {}
        print("\nFUNKTIONIERT - API ohne CAPTCHA erreichbar und Login gueltig.")
        print("EINGELOGGT ALS:", u.get("email") or u.get("id") or "unbekannt")
        print(f"{len(sessions)} Agent-Sessions gefunden:")
        for sid, info in sessions.items():
            print(f"  - {info['title'][:50]:50s} {str(info['status']):10s} {BASE}/agent/{sid}")
        if not sessions:
            print("  (noch keine Agent-Sessions unter arena.ai/agent gestartet -")
            print("   das ist okay: Login + API funktionieren trotzdem.)")
        return 0

    prev = last_state.get("sessions", {})
    notifications: list[str] = []
    first_click: str | None = None
    has_error = False

    for sid, info in sessions.items():
        status = info["status"]
        if status in NOTIFY_STATUSES and prev.get(sid) != status:
            label = STATUS_LABELS.get(status, str(status))
            line = f"- {info['title'][:60]}: {label}"
            if status in {"pr_open", "pr_merged"}:
                pr = fetch_pr_url(s, sid)
                if pr:
                    line += f"\n  {pr}"
                    first_click = first_click or pr
            if status == "error":
                has_error = True
            notifications.append(line)
        if prev.get(sid) != status and first_click is None:
            first_click = f"{BASE}/agent/{sid}"

    if notifications:
        send_ntfy(
            topic,
            "Arena.ai Status-Update",
            "\n".join(notifications[:8]),
            priority="high" if has_error else "default",
            click=first_click,
            tags="rotating_light" if has_error else "white_check_mark",
        )
    else:
        print("Keine neuen Statusaenderungen.")

    save_last_state({
        "global_status": "ok",
        "sessions": {sid: info["status"] for sid, info in sessions.items()},
    })
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Arena.ai Agent-Monitor (API, ohne Browser)")
    parser.add_argument("--diagnose", action="store_true",
                        help="Nur pruefen: Login + Sessions anzeigen, keine Push-Nachricht.")
    args = parser.parse_args()
    return run(diagnose=args.diagnose)


if __name__ == "__main__":
    raise SystemExit(main())
