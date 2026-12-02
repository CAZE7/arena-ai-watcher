# Arena.ai Watcher — ohne Computer, ohne CAPTCHA

Überwacht deine **Arena.ai Agent-Sessions** alle **15 Minuten** kostenlos in der Cloud
über **GitHub Actions** und sendet bei Statusänderungen eine Push-Nachricht an die
**ntfy**-App. Dein Laptop/PC kann ausgeschaltet bleiben. **0 KI-Tokens.**

## Was ist neu (und warum das CAPTCHA jetzt weg ist)

Die alte Version hat einen automatisierten Browser (Playwright/Chromium) benutzt.
Der wird von **Cloudflare Turnstile** auf `arena.ai` als Bot erkannt → **„Verify you
are human" / CAPTCHA** → der Monitor blieb hängen.

Die neue Version benutzt **gar keinen Browser mehr**. Sie ruft direkt die **JSON-API**
auf, die auch die echte Arena-Webseite benutzt:

```
GET https://arena.ai/api/history/unified?type=agentic&limit=50
```

Diese API ist rein **Cookie-basiert** authentifiziert und von GitHub-Actions-Servern
aus **ohne CAPTCHA** erreichbar (geprüft). Ein einziger Aufruf liefert alle
Agent-Sessions samt Status:

| `codingSessionStatus` | Bedeutung                        | Push? |
| --------------------- | -------------------------------- | ----- |
| `active`              | läuft noch                       | nein  |
| `pr_open`             | PR erstellt – Review nötig       | ja    |
| `pr_merged`           | fertig – PR gemerged             | ja    |
| `closed`              | geschlossen                      | ja    |
| `error`               | Fehler / abgebrochen             | ja    |

**Vorteile:** kein Chromium-Download, läuft in ~5 Sekunden statt ~1 Minute, kein
CAPTCHA, und die Session wird automatisch am Leben gehalten (siehe unten).

---

## Einrichtung (ca. 3 Minuten)

### 1. Cookies aus deinem normalen Browser exportieren

Da Google-Logins in automatisierten Browsern blockiert werden, exportierst du deine
bestehende, eingeloggte Session **einmalig** aus Chrome oder Edge:

1. Installiere die Erweiterung **Cookie-Editor** (Chrome Web Store / Edge Add-ons).
2. Öffne `https://arena.ai/` (du bist dort bereits eingeloggt).
3. Klicke auf das **Cookie-Editor**-Symbol → **Export** → **Export as JSON**
   (kopiert das Cookie-JSON in die Zwischenablage).

> Wichtig: Exportiere auf `https://arena.ai/` (nicht `lmarena.ai`). Es werden nur
> Cookies für `arena.ai` benötigt.

### 2. Dateien in dein (privates) GitHub-Repository legen

Erstelle auf <https://github.com/new> ein **privates** Repository (z. B.
`arena-ai-watcher`) und lege diese Dateien hinein (bzw. ersetze sie, falls du das
alte Repo weiterverwendest):

```
.github/workflows/monitor.yml
.gitignore
check_arena.py
requirements.txt
README.md
```

### 3. GitHub Secrets hinterlegen

Im Repository: **Settings → Secrets and variables → Actions → New repository secret**

| Secret-Name           | Wert                                                        |
| --------------------- | ----------------------------------------------------------- |
| `NTFY_TOPIC`          | ein frei gewählter, schwer zu ratender Name, z. B. `arena-ai-7k9m2x4p9q` |
| `ARENA_STORAGE_STATE` | das in Schritt 1 kopierte Cookie-JSON (**Strg + V**)         |

> Der Topic-Name ist wie ein Passwort: Wer ihn kennt, kann deine Push-Nachrichten
> mitlesen. Wähle ihn zufällig (z. B. `arena-ai-` + 12 Zufallszeichen).

### 4. ntfy-App einrichten

1. Installiere die **ntfy**-App (Android/iOS) oder öffne <https://ntfy.sh>.
2. Abonniere exakt deinen Topic-Namen aus `NTFY_TOPIC`.
3. Fertig – du bekommst Push-Nachrichten bei Statusänderungen.

### 5. Testen

Im Repository: **Actions → Arena.ai Status Monitor → Run workflow**.

- Häkchen bei **„Nur Diagnose"** setzt du optional, um nur Login + gefundene Sessions
  zu prüfen (ohne Push). Im Log siehst du dann z. B.:
  ```
  EINGELOGGT ALS: du@example.com
  3 Agent-Sessions gefunden:
    - Build a todo app                  pr_open    https://arena.ai/agent/…
  ```
- Ohne Häkchen läuft der normale Check. Danach automatisch alle 15 Minuten.

---

## Session bleibt automatisch aktiv

Der arena.ai-Server erneuert abgelaufene Login-Tokens server-seitig und setzt neue
Cookies. Der Monitor speichert diese aktualisierten Cookies zwischen den Läufen
(GitHub Actions Cache) und benutzt sie beim nächsten Mal. **Solange der Monitor
regelmäßig läuft, bleibt deine Session aktiv** — du exportierst die Cookies nur
einmal.

Nur wenn doch eine Meldung **„Arena.ai: Login abgelaufen"** kommt (z. B. nach einer
langen Pause oder weil du dich überall abgemeldet hast), exportierst du die Cookies
neu und aktualisierst `ARENA_STORAGE_STATE`. Erkennt der Monitor einen neuen Export,
verwirft er den alten Cache automatisch.

---

## Fehlerbehebung

| Problem                              | Lösung                                                                 |
| ------------------------------------ | ---------------------------------------------------------------------- |
| Push „Login abgelaufen"              | Cookies neu exportieren → `ARENA_STORAGE_STATE` aktualisieren.         |
| Diagnose zeigt `HTTP 401`            | Cookies abgelaufen/falsch → neu auf `https://arena.ai/` exportieren.   |
| Keine Push-Nachrichten               | Topic in der ntfy-App stimmt nicht mit `NTFY_TOPIC` überein.           |
| `0 Agent-Sessions gefunden`          | Du hast noch keine Agent-Session unter `arena.ai/agent` gestartet.     |
| Workflow läuft nicht automatisch     | GitHub kann Zeitpläne bei hoher Last verzögern; nach 60 Tagen Inaktivität werden geplante Workflows pausiert (ein manueller Lauf reaktiviert sie). |

### Lokal testen (optional, auf deinem PC)

```bash
pip install -r requirements.txt
export NTFY_TOPIC="dein-topic"
export ARENA_STORAGE_STATE='[...dein Cookie-JSON...]'
python check_arena.py --diagnose      # nur prüfen, keine Push
python check_arena.py                 # normaler Check
```

---

## Hinweise

- **Privates Repository verwenden.** Die Cookies sind sensible Login-Token. Sie liegen
  als GitHub-Secret (verschlüsselt) und im Actions-Cache (nicht öffentlich, nicht im
  Repo-Code). `.gitignore` verhindert, dass Cookie-/State-Dateien versehentlich
  committet werden.
- **Kosten:** GitHub Actions ist für private Repos bis 2.000 Minuten/Monat kostenlos.
  Ein Lauf dauert nur ~5–10 s (kein Browser!), das liegt locker im Gratis-Kontingent.
- **Datenschutz:** Diese Lösung ruft nur lesend die History-API auf. Sie startet keine
  Agents und verbraucht keine KI-Tokens.
- Die Endpunkte (`/api/history/unified`, `/nextjs-api/bootstrap-user`) sind interne
  Arena-Schnittstellen und können sich ändern. Falls Arena sie umbenennt, muss
  `check_arena.py` angepasst werden.
