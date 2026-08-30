# WTV Prediction Bot V2

V2 ist eine deutlich verbesserte Test-/Liga-Version des WTV Prediction Bots.

## Neu gegenüber V1

- Eigene WTV-Fahrerliste
- Fahrer-Autocomplete bei `/predict`
- Keine Tippfehler mehr bei Fahrernamen
- Fahrer können Teams zugeordnet werden
- Fahrer können deaktiviert werden, ohne alte Ergebnisse zu zerstören
- Prediction-Historie
- schönere Embeds
- automatische Deadline in österreichischer Zeit
- Gesamtwertung über alle ausgewerteten Rennen
- SQLite-Datenbank
- Rolle `Predictionleitung` braucht keine Discord-Adminrechte

---

# Commands

## Öffentlich

### `/predictioninfo`
Zeigt die aktuelle Prediction-Runde.

### `/predict`
Tippt:
- Pole
- P1
- P2
- P3

Die Fahrer werden aus der WTV-Fahrerliste vorgeschlagen.
Bis zur Deadline kann der Tipp erneut ausgeführt und dadurch geändert werden.

### `/myprediction`
Zeigt den eigenen Tipp.

### `/predictionstandings`
Zeigt die Gesamtwertung.

### `/predictionhistory`
Zeigt die letzten ausgewerteten Prediction-Rennen.

### `/predictiondrivers`
Zeigt die aktuell aktiven Fahrer.

### `/predictionhelp`
Zeigt eine Übersicht der Commands.

---

# Management

Benötigt:
- Discord Administrator
ODER
- Rolle `Predictionleitung`

Der Rollenname kann mit `PREDICTION_ROLE_NAME` geändert werden.

### `/addpredictiondriver`
Fahrer hinzufügen.

Beispiel:
- name: Mario Trefflinger
- team: Audi

### `/editpredictiondriver`
Name oder Team ändern.

### `/removepredictiondriver`
Fahrer für zukünftige Predictions deaktivieren.
Alte Tipps bleiben erhalten.

### `/newprediction`
Neue Runde erstellen.

Deadline-Format:
`TT.MM.JJJJ HH:MM`

Beispiel:
`06.09.2026 14:55`

Die Uhrzeit wird als `Europe/Vienna` interpretiert.

### `/closeprediction`
Schließt die Runde sofort.

### `/setpredictionresult`
Ergebnis eintragen:
- Pole
- P1
- P2
- P3

Danach werden alle Tipps automatisch ausgewertet.

### `/allpredictions`
Zeigt der Predictionleitung alle abgegebenen Tipps.

### `/deletepredictionround`
Löscht die aktuelle offene/geschlossene Runde.
Gedacht für Tests oder Fehler.

---

# Punktesystem

- Pole exakt richtig: 5 Punkte
- P1 exakt richtig: 10 Punkte
- P2 exakt richtig: 8 Punkte
- P3 exakt richtig: 6 Punkte
- Fahrer ist auf dem Podium, aber auf einer anderen Position: 2 Punkte

Maximal:
29 Punkte pro Rennen.

Oben in `bot.py` können die Werte angepasst werden.

---

# Empfohlener erster Test

## 1. Fahrer hinzufügen

Beispiel:

`/addpredictiondriver`
- Mario Trefflinger
- Audi

Dann weitere Fahrer hinzufügen.

Mindestens 3 Fahrer müssen vorhanden sein.

## 2. Runde erstellen

`/newprediction`

Grand Prix:
`Niederlande GP`

Deadline:
`06.09.2026 14:55`

## 3. Prediction abgeben

`/predict`

Discord schlägt die Fahrer automatisch vor.

## 4. Nach dem Rennen

`/setpredictionresult`

Ergebnis eintragen.

Danach:

`/predictionstandings`

---

# Discord Developer Portal

1. https://discord.com/developers/applications
2. `New Application`
3. Name z. B. `WTV Prediction`
4. `Bot`
5. Bot Token erstellen/kopieren
6. Token niemals öffentlich posten
7. Unter OAuth2 den Bot einladen

Scopes:
- `bot`
- `applications.commands`

Benötigte Bot Permissions:
- View Channels
- Send Messages
- Embed Links
- Read Message History

Message Content Intent wird nicht benötigt.

---

# Lokal starten

Python 3.11+ empfohlen.

```bash
pip install -r requirements.txt
```

PowerShell:

```powershell
$env:DISCORD_TOKEN="DEIN_TOKEN"
$env:GUILD_ID="DEINE_SERVER_ID"
$env:PREDICTION_ROLE_NAME="Predictionleitung"
python bot.py
```

Mit `GUILD_ID` werden Commands beim Testen direkt für diesen Server synchronisiert.

---

# Railway

Repository zu GitHub hochladen und mit Railway verbinden.

Variables:

```text
DISCORD_TOKEN=DEIN_TOKEN
GUILD_ID=DEINE_SERVER_ID
PREDICTION_ROLE_NAME=Predictionleitung
DB_PATH=/data/predictions.db
```

Start Command:

```text
python bot.py
```

## Wichtig für SQLite

Für echten Dauerbetrieb auf Railway solltest du ein Volume verwenden.

Mount-Pfad:
`/data`

Dann:
`DB_PATH=/data/predictions.db`

Ohne persistentes Volume kann eine lokale SQLite-Datei bei einem neuen Deployment verloren gehen.

---

# Dateien

- `bot.py`
- `requirements.txt`
- `.env.example`
- `.gitignore`
- `Procfile`
- `README_DE.md`

---

# Mögliche V3-Funktionen

- Fastest Lap Prediction
- DNF Prediction
- Safety-Car-Ja/Nein
- Sprint Predictions
- Bonusfragen
- Team-/Konstrukteurs-Predictions
- einzelne Runden-Ranglisten abrufen
- Fahrerstatistiken je Tipper
- Admin-Punktekorrektur
- automatische Erinnerungen vor Deadline
- Buttons/Select-Menüs
- automatische Veröffentlichung in einem festen Prediction-Channel
