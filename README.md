# Arena.ai Watcher (GitHub Actions + ntfy.sh)

Überwacht dein **Arena.ai**-Konto alle **15 Minuten** kostenlos in der Cloud über GitHub Actions (**0 KI-Tokens**, dein Laptop kann ausgeschaltet bleiben) und sendet bei Statusänderungen eine Push-Benachrichtigung an die **ntfy**-App.

## Einrichtung (ca. 3 Minuten)

### 1. Cookies aus deinem normalen Browser exportieren
Da Google-Logins in automatisierten Browsern blockiert werden, exportierst du deine bestehende Session einmalig aus deinem normalen Chrome oder Edge:
1. Installiere in Chrome/Edge die Erweiterung **Cookie-Editor** (aus dem Chrome Web Store / Edge Add-ons).
2. Öffne `https://arena.ai/` (du bist dort bereits eingeloggt).
3. Klicke oben rechts auf das **Cookie-Editor**-Symbol → **Export** → **Export as JSON** (kopiert das Cookie-JSON direkt in die Zwischenablage).

### 2. Privates GitHub-Repository anlegen & hochladen
1. Erstelle auf GitHub (https://github.com/new) ein **privates** Repository (z. B. `arena-ai-watcher`).
2. Lade die Dateien aus `C:\Users\bambu\Documents\arena-ai-watcher` hoch:
   - `.github`
   - `.gitignore`
   - `check_arena.py`
   - `requirements.txt`
   - `README.md`

### 3. GitHub Secrets hinterlegen
Öffne in deinem GitHub-Repository **Settings → Secrets and variables → Actions → New repository secret** und lege zwei Secrets an:
- **`NTFY_TOPIC`**: `arena-ai-7k9m2x4p9q`
- **`ARENA_STORAGE_STATE`**: das in Schritt 1 kopierte Cookie-JSON aus der Zwischenablage einfügen (**Strg + V**).

### 4. Testen
Öffne im Repository den Tab **Actions → Arena.ai Status Monitor → Run workflow**.
Danach läuft die Prüfung automatisch alle 15 Minuten.
