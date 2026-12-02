# Arena.ai Watcher — Cloud-Monitor ohne CAPTCHA

Überwacht deine **Arena.ai Agent-Sessions** alle **15 Minuten** über **GitHub Actions**
und sendet bei Statusänderungen eine Push-Nachricht an **ntfy**. Dein Computer kann
ausgeschaltet bleiben.

## Warum kein CAPTCHA mehr?

Die alte Version startete einen automatisierten Browser (Playwright/Chromium). Der
wird von Cloudflare Turnstile auf `arena.ai` als Bot erkannt → CAPTCHA.

Diese Version benutzt **keinen Browser**. Sie ruft direkt die JSON-API auf:

```text
GET https://arena.ai/nextjs-api/bootstrap-user
GET https://arena.ai/api/history/unified?type=agentic&limit=50
```

Die API liefert alle Agent-Sessions samt Status:

| Status        | Bedeutung                       | Push? |
| ------------- | ------------------------------- | ----- |
| `active`      | wartet auf deine Antwort        | ja    |
| `pr_open`     | PR offen – Review nötig         | ja    |
| `pr_merged`   | fertig – PR gemerged            | ja    |
| `closed`      | geschlossen                     | ja    |
| `error`       | Fehler / abgebrochen            | ja    |

Du wirst nur benachrichtigt, wenn sich der Status einer Session **ändert**.

---

## Einrichtung

### 1. Repository vorbereiten

Dieses Repo enthält jetzt die **aktiven Dateien im Root**:

```text
.github/workflows/monitor.yml
check_arena.py
requirements.txt
README.md
.gitignore
```

> Sicherheitshinweis: Dieses Repository ist öffentlich. GitHub-Secrets sind zwar
> verschlüsselt, aber du solltest keine Cookies oder Tokens in den Code/Logs schreiben.
> Wenn du möchtest, kannst du das Repo unter **Settings → General → Danger Zone →
> Change visibility** auf **private** stellen.

### 2. Cookies exportieren

1. Installiere **Cookie-Editor** in Chrome/Edge.
2. Öffne `https://arena.ai/` und stelle sicher, dass du eingeloggt bist.
3. Cookie-Editor → **Export** → **Export as JSON**.
4. Der JSON-Text landet in der Zwischenablage.

### 3. GitHub Secrets anlegen

Öffne:

```text
https://github.com/CAZE7/arena-ai-watcher/settings/secrets/actions/new
```

Lege **zwei** Repository-Secrets an:

| Name                  | Wert                                                       |
| --------------------- | ---------------------------------------------------------- |
| `NTFY_TOPIC`          | Zufälliger Topic-Name, z. B. `arena-ai-7k9m2x4p9q`           |
| `ARENA_STORAGE_STATE` | Das komplette Cookie-JSON aus Schritt 2                    |

**Wichtig:** Der Workflow kann `NTFY_TOPIC` nicht selbst erstellen. Wenn das Secret
fehlerhaft leer ist, bricht der normale Lauf mit einer klaren Fehlermeldung ab.

### 4. ntfy-App einrichten

1. Installiere die **ntfy**-App oder öffne <https://ntfy.sh>.
2. Abonniere exakt denselben Topic-Namen wie in `NTFY_TOPIC`.

### 5. Testen

Im Repo: **Actions → Arena.ai Status Monitor → Run workflow**.

- Für einen ersten Test: Häkchen bei **„Nur Diagnose …“** setzen.
  Dann wird **kein** `NTFY_TOPIC` benötigt und keine Push-Nachricht gesendet.
- Ohne Häkchen läuft der normale Monitor und benötigt `NTFY_TOPIC`.

Danach läuft der Workflow automatisch alle 15 Minuten.

---

## Diagnose-Ausgabe

Erfolgreich:

```text
✅ FUNKTIONIERT — API ohne CAPTCHA erreichbar und Login gültig.
EINGELOGGT ALS: du@example.com
3 Agent-Sessions gefunden:
  - Build a todo app    pr_open    https://arena.ai/agent/…
```

Cookies abgelaufen:

```text
❌ NICHT EINGELOGGT — Cookies abgelaufen oder falsch.
```

Dann: auf `https://arena.ai/` neu einloggen, Cookies neu exportieren und
`ARENA_STORAGE_STATE` aktualisieren.

---

## Fehlerbehebung

| Problem                              | Lösung                                                                 |
| ------------------------------------ | ---------------------------------------------------------------------- |
| `NTFY_TOPIC fehlt`                   | Repository-Secret `NTFY_TOPIC` anlegen oder Wert korrigieren.          |
| `ARENA_STORAGE_STATE fehlt`          | Cookie-Export als Secret `ARENA_STORAGE_STATE` hinterlegen.            |
| Diagnose zeigt `❌ NICHT EINGELOGGT`  | Cookies neu exportieren und Secret aktualisieren.                    |
| Keine Push-Nachrichten               | Topic in ntfy-App muss exakt `NTFY_TOPIC` entsprechen.                 |
| Cache-Warnung wegen `last_state.json`| Behoben: Workflow legt eine leere State-Datei an, falls keine existiert.|
| Workflow läuft nicht automatisch     | GitHub kann Zeitpläne verzögern; nach 60 Tagen Inaktivität pausiert es.|

---

## Lokal testen (optional)

```bash
pip install -r requirements.txt

# Nur Diagnose, kein NTFY_TOPIC nötig:
export ARENA_STORAGE_STATE='[...dein Cookie-JSON...]'
python check_arena.py --diagnose

# Normaler Lauf:
export NTFY_TOPIC='dein-topic'
python check_arena.py
```

---

## Hinweise

- Es werden keine KI-Tokens verbraucht; der Monitor liest nur den Session-Status.
- Cookies werden nicht dauerhaft gecacht. Läuft die Session abgelaufen, musst du neu
  exportieren.
- Die Arena-API ist eine interne Schnittstelle und kann sich ändern.
- Netzwerkaufrufe (Arena + ntfy) werden automatisch bis zu 3x wiederholt.
