# Arena.ai Watcher (GitHub Actions + ntfy.sh)

Überwacht dein **Arena.ai**-Konto alle **15 Minuten** kostenlos in der Cloud über GitHub Actions (**0 KI-Tokens**, dein Laptop kann ausgeschaltet bleiben) und sendet bei Statusänderungen eine Push-Benachrichtigung an die **ntfy**-App.

## Einrichtung (ca. 3 Minuten)

### 1. Einmalig Session exportieren (lokal auf deinem PC)
Installiere einmalig Playwright und führe `export_session.py` aus:

```powershell
pip install -r requirements.txt
playwright install chromium
python export_session.py
```

Logge dich im sich öffnenden Browser-Fenster bei `https://arena.ai/` ein und drücke danach im Terminal **ENTER**.
Dadurch wird `storage_state.json` erstellt (**niemals öffentlich committen!**).

### 2. Privates GitHub-Repository anlegen & hochladen
1. Erstelle auf GitHub ein **privates** Repository (z. B. `arena-ai-watcher`).
2. Lade die Dateien aus diesem Ordner (ohne `storage_state.json`!) hoch:
   - `.github/workflows/monitor.yml`
   - `check_arena.py`
   - `requirements.txt`
   - `export_session.py`
   - `.gitignore`

### 3. GitHub Secrets hinterlegen
Öffne in deinem GitHub-Repository **Settings → Secrets and variables → Actions → New repository secret** und lege zwei Secrets an:
- **`NTFY_TOPIC`**: `arena-ai-7k9m2x4p9q`
- **`ARENA_STORAGE_STATE`**: der komplette Inhalt deiner Datei `storage_state.json`

### 4. Testen
Öffne im Repository den Tab **Actions → Arena.ai Status Monitor → Run workflow**.
Danach läuft die Prüfung automatisch alle 15 Minuten.
