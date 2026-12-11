# CrowClock

E-Paper-Dashboard für das **Elecrow CrowPanel 5,79"** (792×272, ESP32-S3): Stundenplan aus WebUntis,
Uhr, Wetter, Uptime-Monitore, **die Musik, die gerade auf dem Handy läuft** – steuerbar über den
Drehschalter und die Tasten am Display – und **große Erinnerungen** für Termine und tägliche Habits.

![Vorschau](docs/vorschau.png)

| Teil | Ordner | Was es macht |
|---|---|---|
| Server | `server/` | Holt Untis, Wetter (Open-Meteo), UptimeRobot und den Musik-Status, rendert 1-Bit-Bilder |
| Firmware | `firmware/crowclock/` | Lädt die Bilder, Teil-Refresh, schickt Tastendrücke an den Server |
| Android-App | `android/` | Liest die Medienwiedergabe (Spotify, YouTube Music, …), schickt sie an den Server, führt Befehle aus |

## Server installieren oder aktualisieren

Auf dem Raspberry Pi (Docker muss installiert sein):

```bash
curl -fsSL https://raw.githubusercontent.com/maxthebai/crowclock/main/update.sh | bash
```

Das Skript lädt das Repo nach `~/crowclock` (oder aktualisiert es), behält `config.toml`, übernimmt beim
ersten Mal die Konfiguration aus einer alten `~/epaper-dashboard`-Installation, stoppt den alten Container
und startet alles neu. Dieselbe Zeile ist auch das Update. Wenn das Repo schon da ist, geht auch
`~/crowclock/update.sh`.

Konfiguration: `nano ~/crowclock/config.toml` (Vorlage mit allen Optionen: `server/config.example.toml`),
danach `cd ~/crowclock && docker compose restart`.

Neu in dieser Version:

```toml
[display]
right_widget = "auto"   # "auto": Musik, wenn etwas läuft, sonst Uptime · "music" · "uptime"

[media]
enabled = true
paused_keep_min = 30    # so lange bleibt ein pausierter Titel sichtbar
stale_min = 3
check_s = 15            # bei laufender Musik fragt das Display so oft nach
```

## Erinnerungen und Habits

![Mitteilung](docs/mitteilung.png)

- **Termine** aus Google Calendar (auch die, die du in Notion Calendar anlegst) erscheinen als große Mitteilung,
  5 Minuten vor Beginn bis 10 Minuten danach. Dafür in `config.toml` unter `[calendar]` die geheime iCal-Adresse
  eintragen: calendar.google.com → Einstellungen → Kalender auswählen → „Privatadresse im iCal-Format“.
- **Habits** (`[[habits]]`, z. B. „Vokabeln lernen – Phase6“) erscheinen an Schultagen erst nach der letzten
  Stunde, sonst ab `habits_free_day_from`, und bleiben stehen, bis du sie erledigst.
- **Erledigt**: Drehknopf am Display drücken (solange eine Mitteilung zu sehen ist, steuert er nicht die Musik).
  Danach zeichnet das Display einmal komplett neu. Im Browser geht es auch über `/api/dismiss`.

Beispiele für alle Optionen stehen in `server/config.example.toml`.

## Preisschilder (OpenEPaperLink)

CrowClock kann zusätzlich E-Paper-Preisschilder mit [OpenEPaperLink](https://openepaperlink.de)-Firmware
beschreiben (gebaut für SoluM 2,9", 296×128, schwarz/weiß/rot). Jedes Schild bekommt ein eigenes,
kleines Layout: morgens den Stundenplan, im Unterricht „Jetzt/Danach“, am Vorabend den Plan für morgen,
sonst Datum und Wetter, dazu Termin- und Habit-Mitteilungen. Ausfälle, KAs und Vertretungen sind rot.
Ein Bild wird nur geschickt, wenn sich der Inhalt ändert – eine minutengenaue Uhr gibt es deshalb nicht.

Als Access Point reicht **ein einzelner ESP32-C6** zusammen mit [oepl-multihub](https://github.com/ScuttleSE/oepl-multihub),
das als zweiter Container neben CrowClock läuft:

1. **C6 flashen:** In Chrome/Edge `https://scuttlese.github.io/oepl-multihub/` öffnen, C6 per USB anschließen,
   **Install** (findet der Browser ihn nicht: BOOT halten und einstecken), danach WLAN eintragen.
   Die IP des C6 im Router nachsehen.
2. **Auf dem Pi** in `~/crowclock/.env`:
   ```
   COMPOSE_PROFILES=oepl
   OEPL_HUB=192.168.10.57@25
   ```
   (IP des C6, `@25` = 802.15.4-Kanal, möglichst weit weg von Zigbee/Thread).
3. In `config.toml` den Abschnitt `[oepl]` aktivieren und pro Schild einen `[[oepl.tags]]`-Eintrag mit der MAC
   anlegen (Vorlage in `server/config.example.toml`), dann `~/crowclock/update.sh`.
4. Schilder einschalten. Sie melden sich beim Hub (Web-Interface: `http://<PI-IP>:8081`); spätestens nach
   `check_s` Sekunden schickt CrowClock das erste Bild. Status und Vorschau stehen auf `http://<PI-IP>:8080/`,
   sofort senden: `/api/oepl/push`.

Ein normaler OpenEPaperLink-AP funktioniert genauso: dann `COMPOSE_PROFILES` weglassen und unter `[oepl]`
`ap = "http://<IP des APs>"` eintragen.

## Android-App

1. Auf dem Handy die neueste APK laden: [Releases → app-latest → CrowClock.apk](https://github.com/maxthebai/crowclock/releases/tag/app-latest)
   und installieren (Installation aus unbekannten Quellen erlauben).
2. App öffnen, **Server-Adresse** (z. B. `http://192.168.178.50:8080`) und **Token** (wie `[server] token`) eintragen, **Speichern**, **Verbindung testen**.
3. **Benachrichtigungszugriff erlauben** → CrowClock einschalten. Ist der Schalter ausgegraut: App-Info von
   CrowClock → ⋮ → „Eingeschränkte Einstellungen zulassen“.
4. **Akku-Optimierung ausschalten**, damit Android die Verbindung nicht kappt.

Die App braucht keine Cloud: Sie spricht direkt mit deinem Server. Unterwegs funktioniert sie nur, wenn der
Server von außen erreichbar ist (z. B. über Pangolin mit Token). Neue App-Versionen baut GitHub Actions bei
jedem Push auf `android/` automatisch und legt sie unter dem Release `app-latest` ab; einfach drüberinstallieren.

## Firmware (Arduino IDE)

1. Boardverwalter-URL `https://espressif.github.io/arduino-esp32/package_esp32_index.json`, Paket **esp32** von Espressif.
2. Bibliotheken **GxEPD2** (Jean-Marc Zingg, nicht „GxEPD“) und **ArduinoJson** (Benoit Blanchon).
3. `firmware/crowclock/config.example.h` → `config.h` kopieren und ausfüllen, `crowclock.ino` öffnen.
4. Werkzeuge: Board **ESP32S3 Dev Module**, Flash Size **8MB**, Partition **8M with spiffs**, PSRAM **Disabled**.
5. Hochladen. Klappt es nicht: BOOT halten, RESET drücken, BOOT loslassen.

Alternativ mit PlatformIO: `cd firmware && pio run -t upload`.

### Tasten

| Taste | Kurz | Lang (1 s) |
|---|---|---|
| Drehschalter drücken | Play/Pause; bei einer Mitteilung: erledigt | – |
| Drehschalter hoch/runter | Lauter/Leiser (gedrückt halten wiederholt) | – |
| MENU | Vorheriger Titel | Voller Refresh |
| EXIT | Nächster Titel | Info-Bildschirm |

Mit `#define BUTTON_ACTIONS 0` in `config.h` steuern die Tasten keine Musik (dann MENU = Refresh, EXIT = Info).

## Schnittstelle

| Endpunkt | Von | Inhalt |
|---|---|---|
| `GET /meta.json?since=<hash>` | Display | Status, ob neu gezeichnet werden muss, Änderungs-Rechteck |
| `GET /image.bin` / `/image.png` | Display / Browser | Bild, 1 Bit pro Pixel, 1 = schwarz |
| `POST /api/control` `{"action":"play_pause\|next\|previous\|volume","delta":n}` | Display | Befehl für das Handy einreihen |
| `POST /api/phone/state` | App | Titel, Interpret, Album, Position, Dauer, Lautstärke, Cover (Base64) |
| `GET /api/phone/commands?wait=25` | App | Long-Poll: wartet auf Befehle |
| `GET /api/status` | alle | Handy verbunden?, aktueller Titel, offene Mitteilungen, Fehler |
| `GET /api/dismiss` | Browser | oberste Mitteilung als erledigt markieren |
| `GET /preview.png?mode=morning\|school\|free&at=…` | Browser | Vorschau |
| `GET /oepl.png?tag=<MAC\|Nr>&view=…&at=…` | Browser | Vorschau eines Preisschilds |
| `GET /api/oepl/push` | Browser | alle Preisschilder sofort neu senden |

Alle Endpunkte verlangen `?token=…` (oder Header `X-Token`), wenn in der Konfiguration ein Token gesetzt ist.

## Entwicklung

```bash
cd server && pip install -r requirements.txt && python tests/test_basic.py      # Tests
printf 'demo = true\n' > /tmp/demo.toml && python -m dashboard.server /tmp/demo.toml   # Demo-Server
gradle -p android :app:assembleRelease                                            # App
```

Schriften: Inter (SIL Open Font License, `server/fonts/LICENSE-Inter.txt`).
