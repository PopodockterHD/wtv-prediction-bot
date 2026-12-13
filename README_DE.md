# WTV Prediction Bot V6.1 – Reaktionszeit & Schließen

## Was ist neu?
- `/closeprediction` schließt die Tippabgabe vor dem Rennen, ohne Ergebnisse oder Punkte zu verändern. Auch Bonusantworten sind anschließend gesperrt.
- `/setpredictionresult` wertet eine offene **oder geschlossene** Runde aus. Eine bereits ausgewertete Runde ist automatisch geschlossen; danach ist `/closeprediction` nicht notwendig.
- Klartextmeldungen unterscheiden keine Runde, bereits geschlossen, bereits ausgewertet, Datenbank-Sperre, Datenbankstruktur, Schreibzugriff und Discord-Fehler.
- Alle DB-Commands bestätigen Discord vor Datenbankzugriffen. SQLite läuft in einem separaten Worker, Datenbankzugriffe bleiben serialisiert. Keine Discord-Netzwerkantwort hält den DB-Lock. Indizes unterstützen häufige Abfragen.
- Logs `[TIMING]` enthalten ACK, DB-Wartezeit, DB-Arbeit und Antwort-Netzwerk; `total` ist die Zeit seit Erzeugung der Discord-Interaktion. Damit kann man unterscheiden, ob Discord/Netzwerk oder DB langsam antwortet. Ein Live-Timeout kann trotzdem auftreten, etwa wenn Discord nicht rechtzeitig erreichbar ist.
- Keine Änderung am Punktesystem, DNF-Anzahl, Sprint oder bestehenden gespeicherten Daten. Keine zusätzlichen Slash-Commands.

## Testablauf
1. Bestehendes Volume / DB_PATH behalten, Daten vorsichtshalber sichern. ZIP in bisheriges Repository übernehmen und deployen. `/predictionhelp` zeigt V6.1.
2. Test-Runde erstellen, `/predict`, `/addbonusquestion`, `/bonuspredict` verwenden.
3. `/closeprediction` ausführen. Status in `/predictioninfo`: geschlossen; `/predict` und `/bonuspredict` müssen abgelehnt werden. Punkte noch unverändert.
4. `/closeprediction` wiederholen: bereits geschlossen, Ergebnis steht aus. `/setpredictionresult` verwenden: ausgewertet. Erneutes `/closeprediction`: bereits ausgewertet.
5. Bei weiterhin langen Wartezeiten die Railway Deploy Logs ab der zugehörigen `[TIMING]`-Zeile und etwaige Fehler schicken. Keine Tokens teilen.

Neun lokale Tests mit discord.py und temporärer SQLite-Datenbank bestanden, darunter Schließen, geschlossene Auswertung, wiederholtes Schließen, langsamer DB-Worker, ACK vor einem wartenden DB-Lock, Bonus und Sprint. Kein Live-Discord-Test.

---

## Die zwei großen Änderungen aus V4

### 1. Keine manuelle Fahrerliste mehr

Diese Commands wurden entfernt:

- `/addpredictiondriver`
- `/editpredictiondriver`
- `/removepredictiondriver`
- `/predictiondrivers`

Bei `/predict` wählst du stattdessen direkt Discord-Mitglieder aus.

Beispiel:

- Pole -> Discord-Mitglied auswählen
- P1 -> Discord-Mitglied auswählen
- P2 -> Discord-Mitglied auswählen
- P3 -> Discord-Mitglied auswählen
- Fastest Lap -> Discord-Mitglied auswählen
- DNF-Anzahl -> 0 bis 22

Der Bot speichert intern Discord-ID + Servername.
Bots werden als Fahrer nicht akzeptiert.

Vorteil:
Ein neuer Fahrer auf dem Discord-Server ist sofort auswählbar.
Niemand muss vorher eine Bot-Fahrerliste pflegen.

Hinweis:
V4 kennt bewusst keine spezielle Fahrer-Rolle.
Damit sind alle menschlichen Servermitglieder auswählbar.
Eine spätere Version kann auf Wunsch nur Mitglieder einer Rolle wie
"Fahrer" oder Teamrollen zulassen.

---

## 2. Deadline ist optional

Bei:

`/newprediction`

sind nur diese Angaben nötig:

- Grand Prix
- Sprint: Ja/Nein

`deadline` ist OPTIONAL.

### Ohne Deadline

Deadline leer lassen.

Dann:

- keine automatischen Erinnerungen
- keine automatische Schließung
- Prediction bleibt offen

Bis die Predictionleitung:

`/closeprediction`

oder:

`/setpredictionresult`

verwendet.

### Mit Deadline

Format:

`TT.MM.JJJJ HH:MM`

Beispiel:

`06.09.2026 14:55`

Dann:

- österreichische Zeit (Europe/Vienna)
- Reminder 60 Minuten vorher
- Reminder 15 Minuten vorher
- automatische Schließung zur Deadline

---

# Predictions

Hauptrennen:

- Pole
- P1
- P2
- P3
- Fastest Lap
- Anzahl der DNFs (0–22) im Hauptrennen
- Safety Car Ja/Nein

DNF-Anzahl ist Pflicht: 0 = keine Ausfälle. Genau richtige Anzahl = 4 Punkte.

---

# Sprint

Bei `/newprediction`:

Sprint:
- Nein
- Ja

Bei Nein:
Sprint-Felder werden bei `/predict` ignoriert und müssen nicht ausgefüllt werden.

Bei Ja:
- Sprint P1
- Sprint P2
- Sprint P3

müssen ausgewählt werden.

---

# Bonusfragen

Predictionleitung:

`/addbonusquestion`

Beispiel:

Frage:
`Gibt es eine rote Flagge?`

Option A:
`Ja`

Option B:
`Nein`

Punkte:
`3`

Mitglieder antworten mit:

`/bonuspredict`

Nach dem Rennen:

`/setbonusanswer`

---

# Commands

## Öffentlich

- `/predict`
- `/bonuspredict`
- `/myprediction`
- `/predictioninfo`
- `/predictionstandings`
- `/predictionhistory`
- `/bonusquestions`
- `/predictionhelp`

## Predictionleitung / Admin

- `/newprediction`
- `/addbonusquestion`
- `/setbonusanswer`
- `/closeprediction`
- `/setpredictionresult`
- `/allpredictions`
- `/deletepredictionround`

---

# Railway

Variables:

```text
DISCORD_TOKEN=DEIN_TOKEN
GUILD_ID=DEINE_SERVER_ID
PREDICTION_ROLE_NAME=Predictionleitung
DB_PATH=/data/predictions.db
CLEAR_GLOBAL_COMMANDS=0
```

Railway Volume:

```text
/data
```

Start Command:

```text
python bot.py
```

---

# Update von V3

V4 benutzt die bestehende SQLite-Datenbank weiter.

Die alte `drivers`-Tabelle wird aus Kompatibilitätsgründen nicht gelöscht,
aber V4 benutzt sie nicht mehr.

Alte bereits gespeicherte Fahrer-Namen aus V2/V3 können in historischen
Predictions weiterhin angezeigt werden.

Vor einem Update mit echten Liga-Daten trotzdem immer ein Backup der
`predictions.db` machen.


---

# Neu in V5: Saison-Reset

Mit:

`/resetpredictionseason`

kann die Predictionleitung bzw. ein Discord-Administrator nach Saisonende
alle gespeicherten Prediction-Daten löschen.

Der Command löscht:

- alle Prediction-Runden
- alle abgegebenen Tipps
- alle errechneten Prediction-Punkte
- alle Bonusfragen
- alle Bonusantworten und Bonuspunkte

Dadurch steht `/predictionstandings` anschließend wieder bei **0** und die
neue Saison kann mit `/newprediction` beginnen.

## Sicherheitsabfrage

Der Command verlangt eine Auswahl:

- `Nein – abbrechen`
- `Ja – Saison wirklich zurücksetzen`

Nur bei `Ja` wird tatsächlich gelöscht.

WICHTIG:
Der Reset ist dauerhaft. Wenn alte Saison-Daten später noch gebraucht werden,
vorher ein Backup der `predictions.db` erstellen.
