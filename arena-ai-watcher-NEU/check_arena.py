"""Arena.ai Agent-Monitor — direkte JSON-API, OHNE Browser / OHNE CAPTCHA.

Warum das funktioniert
----------------------
Die alte Version hat einen headless-Browser (Playwright) benutzt. Der wird von
Cloudflare Turnstile auf arena.ai als Bot erkannt -> "Verify you are human" / CAPTCHA.
Die eigentliche Web-App spricht aber eine ganz normale JSON-API an, die rein über
Cookies authentifiziert und von Rechenzentrums-IPs (GitHub Actions) aus WITHOUT
CAPTCHA erreichbar ist. Genau diese API nutzen wir hier:

  GET https://arena.ai/nextjs-api/bootstrap-user      -> ist die Session gültig?
  GET https://arena.ai/api/history/unified?type=agentic&limit=50
        -> liefert ALLE Coding-Agent-Sessions inkl. Status:
           codingSessionStatus ∈ {active, pr_open, closed, pr_merged, error}

Kein Playwright, kein Chromium, kein Login-Flow, kein CAPTCHA. Nur `requests`.

Session am Leben halten
-----------------------
Der arena.ai-Server erneuert abgelaufene Supabase-Tokens server-seitig und setzt
neue Cookies. Wir speichern die nach jedem Lauf aktualisierten Cookies zwischen den
Runs (GitHub Actions Cache). Solange der Monitor regelmäßig läuft, bleibt die
Session aktiv — du exportierst die Cookies nur EINMAL.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlencode

import requests

BASE = "https://arena.ai"
STATE_FILE = Path("last_state.json")
COOKIE_CACHE_FILE = Path("arena_cookies.json")

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# codingSessionStatus -> deutsche Klartext-Bezeichnung
STATUS_LABELS = {
    "active": "läuft noch",
    "pr_open": "PR offen – Review nötig",
    "pr_merged": "fertig – PR gemerged",
    "closed": "geschlossen",
    "error": "Fehler / abgebrochen",
}
# Bei diesen Statusänderungen senden wir eine Push-Nachricht.
NOTIFY_STATUSES = {"pr_open", "pr_merged", "closed", "error"}


class AuthExpired(Exception):
    """Session/Cookies sind abgelaufen oder ungültig."""


class Blocked(Exception):
    """Unerwartete HTML-/Cloudflare-Antwort statt JSON."""


# --------------------------------------------------------------------------- #
# ntfy
# --------------------------------------------------------------------------- #
def send_ntfy(topic: str, title: str, message: str,
              priority: str = "default", click: str | None = None,
              tags: str | None = None) -> None:
    headers = {"Title": title, "Priority": priority}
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
    print(f"ntfy push sent: {title} — {message}")


# --------------------------------------------------------------------------- #
# Cookies
# --------------------------------------------------------------------------- #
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
        s.cookies.set(c["name"], c["value"],
                      domain=c["domain"], path=c["path"])
    return s


def dump_cookies(s: requests.Session) -> list[dict]:
    return [
        {"name": c.name, "value": c.value, "domain": c.domain, "path": c.path}
        for c in s.cookies
    ]


def load_start_cookies(raw_secret: str) -> list[dict]:
    """Frisch erneuerte Cookies aus dem Cache bevorzugen, sonst der Secret-Export.

    Wechselt der Secret-Export (Neu-Export durch den Nutzer), wird der Cache
    verworfen (Erkennung über den Hash des Secrets).
    """
    secret_hash = hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()
    base_cookies = parse_cookie_export(raw_secret)
    if COOKIE_CACHE_FILE.exists():
        try:
            cached = json.loads(COOKIE_CACHE_FILE.read_text(encoding="utf-8"))
            if cached.get("secret_hash") == secret_hash and cached.get("cookies"):
                print("Using refreshed cookies from cache.")
                return cached["cookies"]
        except Exception as exc:  # noqa: BLE001
            print(f"Ignoring cookie cache: {exc}")
    return base_cookies


def save_cookies(s: requests.Session, raw_secret: str) -> None:
    payload = {
        "secret_hash": hashlib.sha256(raw_secret.encode("utf-8")).hexdigest(),
        "cookies": dump_cookies(s),
        "saved_at": int(time.time()),
    }
    COOKIE_CACHE_FILE.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )


# --------------------------------------------------------------------------- #
# API
# --------------------------------------------------------------------------- #
def api_get(s: requests.Session, path: str) -> requests.Response:
    r = s.get(f"{BASE}{path}", timeout=30)
    ctype = r.headers.get("content-type", "")
    # Eine HTML-Antwort oder cf-mitigated Header bedeutet: doch eine Challenge/Login-Wall.
    if "text/html" in ctype or r.headers.get("cf-mitigated"):
        raise Blocked(f"HTML/Challenge statt JSON für {path} (status {r.status_code}).")
    return r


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
    """Best-effort: PR-URL aus dem Session-Detail holen (für hübschere Notifications)."""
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


# --------------------------------------------------------------------------- #
# State
# --------------------------------------------------------------------------- #
def load_last_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {}
    return {}


def save_last_state(state: dict) -> None:
    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def notify_once(topic: str, last_state: dict, key: str,
                title: str, message: str, priority: str = "default",
                tags: str | None = None) -> None:
    if last_state.get("global_status") != key:
        send_ntfy(topic, title, message, priority=priority, tags=tags)
    save_last_state({"global_status": key, "sessions": {}})


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def run(diagnose: bool = False) -> int:
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    raw_secret = os.environ.get("ARENA_STORAGE_STATE", "").strip()

    if not raw_secret:
        print("ERROR: ARENA_STORAGE_STATE fehlt.", file=sys.stderr)
        return 1
    if not topic and not diagnose:
        print("ERROR: NTFY_TOPIC fehlt.", file=sys.stderr)
        return 1

    try:
        cookies = load_start_cookies(raw_secret)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: Cookie-Export ungültig: {exc}", file=sys.stderr)
        return 1

    s = make_session(cookies)
    last_state = load_last_state()

    try:
        user = check_auth(s)
        sessions = fetch_agent_sessions(s)
    except AuthExpired as exc:
        print(f"AUTH EXPIRED: {exc}")
        if diagnose:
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
            return 3
        notify_once(
            topic, last_state, "blocked",
            "Arena.ai: Prüfung blockiert",
            "Unerwartete HTML-/Cloudflare-Antwort. Bitte später erneut versuchen.",
            priority="high", tags="warning",
        )
        return 0
    except requests.RequestException as exc:
        print(f"NETWORK ERROR: {exc}", file=sys.stderr)
        return 1

    # Frische Cookies für den nächsten Lauf sichern.
    save_cookies(s, raw_secret)

    if diagnose:
        u = user.get("user") or {}
        print("EINGELOGGT ALS:", u.get("email") or u.get("id") or u)
        print(f"{len(sessions)} Agent-Sessions gefunden:")
        for sid, info in sessions.items():
            print(f"  - {info['title'][:50]:50s} "
                  f"{str(info['status']):10s} {BASE}/agent/{sid}")
        return 0

    prev = last_state.get("sessions", {})
    notifications: list[str] = []
    first_click: str | None = None
    has_error = False

    for sid, info in sessions.items():
        status = info["status"]
        if status in NOTIFY_STATUSES and prev.get(sid) != status:
            label = STATUS_LABELS.get(status, str(status))
            line = f"• {info['title'][:60]}: {label}"
            if status in {"pr_open", "pr_merged"}:
                pr = fetch_pr_url(s, sid)
                if pr:
                    line += f"\n  {pr}"
                    first_click = first_click or pr
            if status == "error":
                has_error = True
            notifications.append(line)
        # Immer einen Klick-Link auf die erste geänderte Session setzen.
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
        print("Keine neuen Statusänderungen.")

    save_last_state({
        "global_status": "ok",
        "sessions": {sid: info["status"] for sid, info in sessions.items()},
    })
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Arena.ai Agent-Monitor (API, ohne Browser)")
    parser.add_argument("--diagnose", action="store_true",
                        help="Nur prüfen: Login + Sessions anzeigen, keine Push-Nachricht.")
    args = parser.parse_args()
    return run(diagnose=args.diagnose)


if __name__ == "__main__":
    raise SystemExit(main())
