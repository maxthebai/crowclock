#!/usr/bin/env bash
# CrowClock-Server installieren oder aktualisieren – mit einer Zeile:
#   curl -fsSL https://raw.githubusercontent.com/maxthebai/crowclock/main/update.sh | bash
# Optional anderer Ordner:  ... | CROWCLOCK_DIR=/opt/crowclock bash
set -euo pipefail

REPO="https://github.com/maxthebai/crowclock.git"
DIR="${CROWCLOCK_DIR:-$HOME/crowclock}"
OLD="$HOME/epaper-dashboard"   # alte Installation aus der Zip-Datei

say() { printf '\033[1m==> %s\033[0m\n' "$*"; }
need() { command -v "$1" >/dev/null 2>&1; }

if ! need git; then
  say "git fehlt, wird installiert"
  sudo apt-get update -qq && sudo apt-get install -y -qq git
fi
if ! need docker; then
  echo "Docker fehlt. Installieren mit:  curl -fsSL https://get.docker.com | sh && sudo usermod -aG docker \$USER" >&2
  exit 1
fi
if ! docker compose version >/dev/null 2>&1; then
  echo "\"docker compose\" fehlt (Docker Compose v2). Bitte Docker aktualisieren." >&2
  exit 1
fi

if [ -d "$DIR/.git" ]; then
  say "Aktualisiere $DIR"
  git -C "$DIR" fetch --depth 1 -q origin main
  git -C "$DIR" reset --hard -q origin/main   # config.toml und .env bleiben erhalten (nicht im Git)
else
  say "Lade CrowClock nach $DIR"
  git clone --depth 1 -q "$REPO" "$DIR"
fi
cd "$DIR"
chmod +x update.sh

# Konfiguration: vorhandene behalten, sonst von der alten Installation übernehmen, sonst Vorlage
if [ -d config.toml ]; then rmdir config.toml 2>/dev/null || true; fi   # von Docker angelegter Ordner
if [ ! -f config.toml ]; then
  if [ -f "$OLD/config.toml" ]; then
    say "Übernehme Konfiguration aus $OLD"
    cp "$OLD/config.toml" config.toml
  else
    cp server/config.example.toml config.toml
    say "Neue config.toml angelegt – bitte ausfüllen: nano $DIR/config.toml"
  fi
fi
chmod 644 config.toml
mkdir -p data   # hier merkt sich der Server, welche Erinnerungen erledigt sind
# data/ kann Docker (root) gehören – dann mit sudo, und ein Fehler hier bricht das Update nicht ab
chmod 777 data 2>/dev/null || sudo chmod 777 data 2>/dev/null || echo "Hinweis: Rechte von $DIR/data nicht änderbar (sudo chown -R \$USER $DIR/data)" >&2

# Port der alten Installation übernehmen, falls dort geändert
if [ ! -f .env ] && [ -f "$OLD/docker-compose.yml" ]; then
  port=$(grep -oE '[0-9]+:[0-9]+' "$OLD/docker-compose.yml" | head -1 | cut -d: -f1 || true)
  if [ -n "${port:-}" ] && [ "$port" != "8080" ]; then echo "CROWCLOCK_PORT=$port" > .env; fi
fi

# alten Container stoppen, damit der Port frei wird
if docker ps -a --format '{{.Names}}' | grep -qx epaper-dashboard; then
  say "Stoppe alten Container epaper-dashboard"
  docker rm -f epaper-dashboard >/dev/null
fi

say "Baue und starte den Server"
if ! docker compose up -d --build --remove-orphans; then
  echo >&2
  echo "Start fehlgeschlagen. Ist der Port schon belegt, einen anderen festlegen, z. B.:" >&2
  echo "  echo CROWCLOCK_PORT=9923 > $DIR/.env && $DIR/update.sh" >&2
  exit 1
fi
docker image prune -f >/dev/null 2>&1 || true

port=$(grep -s CROWCLOCK_PORT .env | cut -d= -f2 || true)
ip=$(hostname -I 2>/dev/null | awk '{print $1}')
say "Fertig: http://${ip:-<PI-IP>}:${port:-8080}/   (Logs: cd $DIR && docker compose logs -f)"
