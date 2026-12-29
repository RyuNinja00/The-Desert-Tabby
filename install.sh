#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
for tool in docker openssl; do command -v "$tool" >/dev/null || { echo "Missing $tool"; exit 1; }; done
if docker container inspect the-desert-tabby >/dev/null 2>&1; then
  echo "Existing container found. Follow the README upgrade steps first."
  exit 1
fi
for f in server.py fieldcheck.py lab.py storage.py notify.py updates.py index.html firmware/{esp8266,esp32,esp32c2,esp32c2_26,esp32c3,esp32c5,esp32c6,esp32c61,pico,picow,pico2,pico2w}.json; do
  test -s "$f" || { echo "Missing $f"; exit 1; }
done
version=$(sed -n "s/^VERSION = '\(.*\)'$/\1/p" server.py)
mkdir -p data releases
if [ ! -f sensor.env ]; then
  if [ -f data/readings.db ]; then echo "Restore sensor.env before upgrading."; exit 1; fi
  key=$(openssl rand -hex 24)
  printf 'SENSOR_KEY=%s\n' "$key" > sensor.env
fi
if ! grep -q '^ADMIN_KEY=' sensor.env; then
  key=$(openssl rand -hex 24)
  printf '\nADMIN_KEY=%s\n' "$key" >> sensor.env
fi
chmod 600 sensor.env
for name in SENSOR_KEY ADMIN_KEY; do
  [[ $(grep -c "^${name}=" sensor.env) == 1 ]] && grep -Eq "^${name}=[!-~]{16,96}$" sensor.env || { echo "Check $name in sensor.env"; exit 1; }
done
if [[ $(sed -n 's/^SENSOR_KEY=//p' sensor.env) == "$(sed -n 's/^ADMIN_KEY=//p' sensor.env)" ]]; then
  echo "Choose a separate ADMIN_KEY in sensor.env."
  exit 1
fi
docker run -d --name the-desert-tabby --restart unless-stopped \
  --network host -v "$PWD/data:/data" -v "$PWD/server.py:/app/server.py:ro" \
  -v "$PWD/releases:/releases" -v "$PWD/updates.py:/app/updates.py:ro" -e TABBY_RELEASES=/releases \
  -v "$PWD/fieldcheck.py:/app/fieldcheck.py:ro" \
  -v "$PWD/storage.py:/app/storage.py:ro" -v "$PWD/lab.py:/app/lab.py:ro" -v "$PWD/notify.py:/app/notify.py:ro" \
  -v "$PWD/index.html:/app/index.html:ro" -v "$PWD/firmware:/app/firmware:ro" -w /app --env-file sensor.env \
  -e DB=/data/readings.db --log-opt max-size=5m --log-opt max-file=2 \
  --health-cmd="python -c 'import urllib.request as u; u.urlopen(\"http://127.0.0.1:8787/health\", timeout=4)'" \
  --health-interval=30s --health-start-period=2m \
  python:3.12-alpine python -Bu updates.py launch
for attempt in {1..90}; do
  if docker exec -e WANT="$version" the-desert-tabby python -c 'import urllib.request as u,json,os
h=json.load(u.urlopen("http://127.0.0.1:8787/health",timeout=3))
assert tuple(map(int,h["version"].split(".")))>=tuple(map(int,os.environ["WANT"].split("."))) and h["separateKeys"] and h["free"]>0
print("Tabby",h["version"],"ready on port 8787.")' 2>/dev/null; then
    echo "See README.md to retrieve the sensor and operator keys privately."
    exit 0
  fi
  sleep 2
done
echo "Readiness unconfirmed. A large migration may still be running. Check disk space, keys and docker logs --tail 30 the-desert-tabby."
exit 1
