// Kopieren nach config.h (gleicher Ordner) und ausfüllen. config.h nicht committen (WLAN-Passwort, Token).
#pragma once

#define WIFI_SSID      "DeinWLAN"
#define WIFI_PASSWORD  "DeinPasswort"

// Adresse des Widget-Servers, ohne / am Ende.
// Im LAN z. B. "http://192.168.178.50:8080", hinter Pangolin z. B. "https://epaper.infra-max.de"
#define SERVER_URL     "http://192.168.178.50:8080"

// Wie [server] token in config.toml, leer lassen wenn kein Token gesetzt ist.
#define SERVER_TOKEN   ""

// Spätestens nach so vielen Minuten ein voller Refresh gegen Ghosting.
#define FULL_REFRESH_EVERY_MIN  60

// Bild um 180° drehen, falls das Display auf dem Kopf steht (0 oder 2).
#define DISPLAY_ROTATION  0

// 1 = Drehschalter und Tasten steuern die Musik auf dem Handy (CrowClock-App), 0 = aus
#define BUTTON_ACTIONS  1
