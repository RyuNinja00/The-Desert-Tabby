#!/bin/bash
set -eu
cd "$(dirname "$0")"
umask 077
mkdir -p data
if [ ! -f sensor.env ]; then
  printf 'SENSOR_KEY=%s\n' "$(openssl rand -hex 24)" > sensor.env
fi
grep -Eq '^SENSOR_KEY=[a-f0-9]{48}$' sensor.env || { echo 'Check sensor.env'; exit 1; }
docker run -d --name the-desert-tabby --restart unless-stopped \
  --network host -v "$PWD/data:/data" -v "$PWD/server.py:/app/server.py:ro" \
  -v "$PWD/index.html:/app/index.html:ro" -v "$PWD/firmware:/app/firmware:ro" -w /app --env-file sensor.env \
  -e DB=/data/readings.db --log-opt max-size=5m --log-opt max-file=2 \
  python:3.12-alpine python -B server.py
echo "Private key for the Firmware tab or settings.h"
cut -d= -f2 sensor.env
