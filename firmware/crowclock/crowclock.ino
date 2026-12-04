// CrowClock – Firmware für das Elecrow CrowPanel ESP32 5,79" (792×272, 2× SSD1683)
//
// Tasten: Drehschalter hoch/runter = Lautstärke, Drehschalter drücken = Play/Pause,
//         MENU = vorheriger Titel (lang: voller Refresh), EXIT = nächster Titel (lang: Info-Bildschirm)
//
// Ablauf: jede Minute /meta.json?since=<hash> fragen. Hat sich etwas geändert, /image.bin
// laden (1 Bit/Pixel, 1 = schwarz) und anzeigen – Teil-Refresh nur im geänderten Bereich,
// voller Refresh bei Ansichtswechsel, nach FULL_REFRESH_EVERY_MIN Minuten oder per Menü-Taste.

#include <Arduino.h>
#include <SPI.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <WiFiClientSecure.h>
#include <ArduinoJson.h>
#include <GxEPD2_BW.h>
#include <Fonts/FreeSansBold9pt7b.h>
#include <Fonts/FreeSans9pt7b.h>

#if __has_include("config.h")
#include "config.h"
#else
#error "Bitte config.example.h nach config.h kopieren (gleicher Ordner) und ausfüllen."
#endif
#ifndef BUTTON_ACTIONS
#define BUTTON_ACTIONS 1  // 0 = Tasten steuern keine Musik
#endif

// Steht hier oben, weil die Arduino IDE Funktions-Prototypen vor den Rest des Codes setzt
struct Button {
  int pin;
  bool down;
  bool longFired;
  uint32_t since;
  uint32_t lastRepeat;
  explicit Button(int p) : pin(p), down(false), longFired(false), since(0), lastRepeat(0) {}
};

// ---- Pins laut CrowPanel-5,79"-Pinout
static const int PIN_EPD_PWR = 7;   // Stromversorgung des Panels, muss HIGH sein
static const int PIN_EPD_CS = 45, PIN_EPD_DC = 46, PIN_EPD_RST = 47, PIN_EPD_BUSY = 48;
static const int PIN_EPD_SCK = 12, PIN_EPD_MOSI = 11;
static const int PIN_BTN_MENU = 2;  // alle Tasten aktiv LOW
static const int PIN_BTN_EXIT = 1;
static const int PIN_DIAL_UP = 6, PIN_DIAL_DOWN = 4, PIN_DIAL_PRESS = 5;

static const int IMG_W = 792, IMG_H = 272;
static const size_t IMG_BYTES = IMG_W / 8 * IMG_H;  // 26 928

GxEPD2_BW<GxEPD2_579_GDEY0579T93, GxEPD2_579_GDEY0579T93::HEIGHT>
    display(GxEPD2_579_GDEY0579T93(PIN_EPD_CS, PIN_EPD_DC, PIN_EPD_RST, PIN_EPD_BUSY));

static uint8_t* image = nullptr;
static String shownHash = "";            // Hash des Bildes, das gerade zu sehen ist
static String shownMode = "";
static uint32_t lastFullRefresh = 0;     // millis()
static uint32_t nextCheck = 0;           // millis()
static int failures = 0;
static bool offlineShown = false;
static bool forceFull = false;
static int quickChecks = 0;              // nach einer Taste ein paar Mal schnell nachsehen

// ------------------------------------------------------------ Hilfen

static String url(const char* path, const String& extra = "") {
  String u = String(SERVER_URL) + path;
  String q = extra;
  if (strlen(SERVER_TOKEN) > 0) q += (q.length() ? "&" : "") + String("token=") + SERVER_TOKEN;
  if (q.length()) u += "?" + q;
  return u;
}

static bool beginHttp(HTTPClient& http, const String& u) {
  static WiFiClient plain;
  static WiFiClientSecure secure;
  http.setTimeout(15000);
  http.setReuse(false);
  if (u.startsWith("https://")) {
    // Kein Zertifikats-Pinning: verschlüsselt, prüft aber nicht, wer antwortet.
    // Im LAN lieber http:// verwenden.
    secure.setInsecure();
    return http.begin(secure, u);
  }
  return http.begin(plain, u);
}

// Text-Bildschirm für Start und Fehler (voller Refresh)
static void message(const char* title, const String& line1, const String& line2 = "") {
  display.setFullWindow();
  display.firstPage();
  do {
    display.fillScreen(GxEPD_WHITE);
    display.setTextColor(GxEPD_BLACK);
    display.setFont(&FreeSansBold9pt7b);
    display.setCursor(20, 60);
    display.print(title);
    display.setFont(&FreeSans9pt7b);
    display.setCursor(20, 100);
    display.print(line1);
    display.setCursor(20, 130);
    display.print(line2);
  } while (display.nextPage());
  display.powerOff();
  lastFullRefresh = millis();
  shownHash = "";
}

// Kleines "OFFLINE"-Schild unten rechts (Teil-Refresh), Rest des Bildes bleibt stehen
static void showOffline() {
  if (offlineShown || shownHash.length() == 0) return;
  const int w = 96, h = 18, x = IMG_W - w, y = IMG_H - h;
  display.setPartialWindow(x, y, w, h);
  display.firstPage();
  do {
    display.fillRect(x, y, w, h, GxEPD_BLACK);
    display.setFont(&FreeSansBold9pt7b);
    display.setTextColor(GxEPD_WHITE);
    display.setCursor(x + 8, y + 14);
    display.print("OFFLINE");
  } while (display.nextPage());
  display.powerOff();
  offlineShown = true;
}

static void drawImage(bool full, int x, int y, int w, int h) {
  if (full) display.setFullWindow();
  else display.setPartialWindow(x, y, w, h);
  display.firstPage();
  do {
    display.fillScreen(GxEPD_WHITE);
    display.drawBitmap(0, 0, image, IMG_W, IMG_H, GxEPD_BLACK);  // außerhalb des Fensters wird abgeschnitten
  } while (display.nextPage());
  display.powerOff();  // nicht hibernate(): der Controller muss das alte Bild für Teil-Refresh behalten
  if (full) lastFullRefresh = millis();
}

// ------------------------------------------------------------ Server

static bool fetchImage(String& hashOut) {
  HTTPClient http;
  if (!beginHttp(http, url("/image.bin"))) return false;
  const char* keys[] = {"X-Hash", "X-Mode"};
  http.collectHeaders(keys, 2);
  int code = http.GET();
  if (code != 200) {
    Serial.printf("image.bin: HTTP %d\n", code);
    http.end();
    return false;
  }
  int len = http.getSize();
  if (len != (int)IMG_BYTES) {
    Serial.printf("image.bin: falsche Größe %d\n", len);
    http.end();
    return false;
  }
  WiFiClient* s = http.getStreamPtr();
  size_t got = 0;
  uint32_t t0 = millis();
  while (got < IMG_BYTES && millis() - t0 < 15000) {
    int n = s->read(image + got, IMG_BYTES - got);
    if (n > 0) got += n;
    else delay(2);
  }
  hashOut = http.header("X-Hash");
  http.end();
  if (got != IMG_BYTES) {
    Serial.printf("image.bin: nur %u Bytes\n", (unsigned)got);
    return false;
  }
  return true;
}

// Gibt die Sekunden bis zur nächsten Prüfung zurück
static int checkServer() {
  HTTPClient http;
  String extra = shownHash.length() ? "since=" + shownHash : "";
  if (!beginHttp(http, url("/meta.json", extra))) return -1;
  int code = http.GET();
  if (code != 200) {
    Serial.printf("meta.json: HTTP %d\n", code);
    http.end();
    return -1;
  }
  JsonDocument doc;
  DeserializationError err = deserializeJson(doc, http.getString());
  http.end();
  if (err) {
    Serial.printf("meta.json: %s\n", err.c_str());
    return -1;
  }

  int wait = doc["next_check_s"] | 60;
  bool changed = doc["changed"] | true;
  String hash = doc["hash"] | "";
  String mode = doc["mode"] | "";
  bool full = (doc["full_refresh"] | true) || forceFull || shownHash.length() == 0 ||
              mode != shownMode ||
              millis() - lastFullRefresh > (uint32_t)FULL_REFRESH_EVERY_MIN * 60000UL;

  if (!changed && !full && !offlineShown) return wait;

  String gotHash;
  if (!fetchImage(gotHash)) return -1;

  int x = 0, y = 0, w = IMG_W, h = IMG_H;
  JsonArray bbox = doc["bbox"].as<JsonArray>();
  // Rechteck nur nutzen, wenn das geladene Bild genau das ist, für das es berechnet wurde
  if (!full && !offlineShown && !bbox.isNull() && bbox.size() == 4 && gotHash == hash) {
    x = bbox[0]; y = bbox[1]; w = bbox[2]; h = bbox[3];
  }
  Serial.printf("%s-Refresh %s (%d,%d %dx%d) Modus %s\n", full ? "Voll" : "Teil",
                gotHash.c_str(), x, y, w, h, mode.c_str());
  drawImage(full, x, y, w, h);
  shownHash = gotHash;
  shownMode = mode;
  offlineShown = false;
  forceFull = false;
  return wait;
}

// ------------------------------------------------------------ Tasten -> Musiksteuerung

static void sendControl(const char* action, int delta = 0) {
  if (WiFi.status() != WL_CONNECTED) return;
  HTTPClient http;
  if (!beginHttp(http, url("/api/control"))) return;
  http.setTimeout(4000);
  http.addHeader("Content-Type", "application/json");
  String body = String("{\"action\":\"") + action + "\",\"delta\":" + delta + "}";
  int code = http.POST(body);
  Serial.printf("Steuerung %s %d -> HTTP %d\n", action, delta, code);
  http.end();
  // Server zeigt Play/Pause sofort an, neuer Titel kommt vom Handy kurz danach
  quickChecks = 3;
  nextCheck = millis() + 700;
}

static Button bMenu(PIN_BTN_MENU), bExit(PIN_BTN_EXIT), bUp(PIN_DIAL_UP), bDown(PIN_DIAL_DOWN), bPress(PIN_DIAL_PRESS);
static int volumeSteps = 0;
static uint32_t lastVolumeStep = 0;

// Gibt 1 bei kurzem Druck (beim Loslassen), 2 bei langem Druck (nach 1 s), 3 bei Wiederholung, sonst 0
static int readButton(Button& b, bool repeat) {
  bool pressed = digitalRead(b.pin) == LOW;
  uint32_t now = millis();
  if (pressed && !b.down) {
    if (now - b.since < 30) return 0;  // entprellen
    b.down = true; b.longFired = false; b.since = now; b.lastRepeat = now;
    return repeat ? 3 : 0;
  }
  if (!pressed && b.down) {
    if (now - b.since < 30) return 0;
    b.down = false;
    uint32_t held = now - b.since;
    b.since = now;
    return (!repeat && !b.longFired && held < 1000) ? 1 : 0;
  }
  if (pressed && b.down) {
    if (repeat && now - b.since > 450 && now - b.lastRepeat > 180) { b.lastRepeat = now; return 3; }
    if (!repeat && !b.longFired && now - b.since >= 1000) { b.longFired = true; return 2; }
  }
  return 0;
}

static void showInfo() {
  message("Info", "IP: " + WiFi.localIP().toString() + "   Server: " + SERVER_URL,
          "Bild: " + (shownHash.length() ? shownHash : String("-")) + "   Fehler in Folge: " + failures);
  nextCheck = millis() + 15000;
}

static void handleButtons() {
  int m = readButton(bMenu, false), e = readButton(bExit, false), p = readButton(bPress, false);
  int up = readButton(bUp, true), dn = readButton(bDown, true);
  if (m == 2) { forceFull = true; nextCheck = 0; }
  if (e == 2) showInfo();
#if BUTTON_ACTIONS
  if (m == 1) sendControl("previous");
  if (e == 1) sendControl("next");
  if (p == 1) sendControl("play_pause");
  if (up == 3) { volumeSteps++; lastVolumeStep = millis(); }
  if (dn == 3) { volumeSteps--; lastVolumeStep = millis(); }
  // Lautstärke-Schritte kurz sammeln und gemeinsam schicken
  if (volumeSteps != 0 && millis() - lastVolumeStep > 250) {
    int d = volumeSteps;
    volumeSteps = 0;
    sendControl("volume", d);
  }
#else
  if (m == 1) { forceFull = true; nextCheck = 0; }
  if (e == 1) showInfo();
#endif
}

// ------------------------------------------------------------ WLAN

static bool ensureWifi() {
  if (WiFi.status() == WL_CONNECTED) return true;
  WiFi.mode(WIFI_STA);
  WiFi.setHostname("epaper-dashboard");
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  uint32_t t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < 20000) delay(250);
  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("WLAN verbunden, IP %s\n", WiFi.localIP().toString().c_str());
    return true;
  }
  Serial.println("WLAN: keine Verbindung");
  return false;
}

// ------------------------------------------------------------ Arduino

void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.println("\nE-Paper-Dashboard startet");

  pinMode(PIN_EPD_PWR, OUTPUT);
  digitalWrite(PIN_EPD_PWR, HIGH);  // ohne das bleibt das Panel leer
  delay(50);

  for (int pin : {PIN_BTN_MENU, PIN_BTN_EXIT, PIN_DIAL_UP, PIN_DIAL_DOWN, PIN_DIAL_PRESS}) pinMode(pin, INPUT_PULLUP);

  SPI.begin(PIN_EPD_SCK, -1, PIN_EPD_MOSI, PIN_EPD_CS);
  display.init(115200, true, 2, false);
  display.setRotation(DISPLAY_ROTATION);

  image = (uint8_t*)malloc(IMG_BYTES);
  if (!image) {
    message("Fehler", "Kein Speicher fuer das Bild");
    while (true) delay(1000);
  }
  memset(image, 0, IMG_BYTES);

  message("E-Paper-Dashboard", String("Verbinde mit ") + WIFI_SSID + " ...");
  if (!ensureWifi()) {
    message("Kein WLAN", String("SSID: ") + WIFI_SSID, "Neuer Versuch laeuft ...");
  }
}

void loop() {
  handleButtons();

  if (forceFull) nextCheck = 0;
  if ((int32_t)(millis() - nextCheck) < 0) {
    delay(10);
    return;
  }

  int wait = -1;
  if (ensureWifi()) wait = checkServer();

  if (wait < 0) {
    failures++;
    if (shownHash.length() == 0 && failures >= 3) {
      message("Server nicht erreichbar", SERVER_URL, "Neuer Versuch in 30 s ...");
    } else if (failures >= 3) {
      showOffline();
    }
    nextCheck = millis() + 30000;
  } else {
    failures = 0;
    if (quickChecks > 0) {
      // nach einer Taste: nach ca. 1,5 s, 3 s und 6 s nachsehen, ob das Handy reagiert hat
      static const uint16_t steps[] = {6000, 3000, 1500};
      nextCheck = millis() + steps[--quickChecks > 2 ? 2 : quickChecks];
    } else {
      nextCheck = millis() + (uint32_t)max(5, min(wait, 120)) * 1000UL;
    }
  }
}
