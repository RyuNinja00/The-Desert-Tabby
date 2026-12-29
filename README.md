# The Desert Tabby 2.8.0 | Multi-project humidity monitor

Monitor temperature and relative humidity in filament dry boxes and other enclosures. Assign boards to projects, graph them together, mark experiments and export measurements. A local Python and SQLite logger collects data even with the browser closed.

**[Install on Unraid from the command line](#1-start-the-logger-on-unraid)** · [Upgrade an existing logger](#upgrade-an-existing-installation-first) · [Download the current source ZIP](https://github.com/RyuNinja00/The-Desert-Tabby/archive/refs/heads/main.zip)

**New in 2.8** · Connect one TCA9548A to an original ESP32 DevKit V1 (WROOM-32) and log up to eight SHT41 or SHT45 probes. The [six-probe wine fridge preset](FIRMWARE.md#tca9548a-on-esp32-devkit-v1) uses four SHT41s and two SHT45s. Update the logger and dashboard together with the firmware folder before flashing the board. Existing single-probe boards can keep their firmware.

**From 2.7** · A status line tells you at a glance whether every sensor is fine. Cards show the change over the last hour, and limits are set directly on the card. Notes can be backdated, corrected and deleted. Alerts can reach your phone. There is a dark mode, a °F option and a phone layout with the main pages at the bottom of the screen. Several alert, live-update and USB bridge faults are fixed. Existing 2.6 boards need no reflash.

**From 2.6.1** · Use **Sensor check** for a timed continuity report, including sequence gaps, probe faults and recovered data. The USB bridge prioritizes recent readings during recovery.

**Included from 2.6** · Live updates, configurable intervals, outage recovery, shared alerts, backup and restore, calibration profiles, and named enclosure experiments. The monitoring service runs on a private LAN. The single-file firmware builder works offline.

**Firmware** builds a downloadable file for a direct SHT41 or SHT45 on every supported board, plus the WROOM-32 multiplexer option. Choose an ESP8266 D1 mini, ESP32 DevKit V1, ESP32-C2/C3/C5/C6/C61, Raspberry Pi Pico or Pico 2. The W variants report over Wi-Fi. Standard Picos require the included USB bridge. All 12 controller profiles compiled and passed browser download checks with both models. Physical board validation is pending.

| Start here | What to do |
| --- | --- |
| [Firmware guide](FIRMWARE.md) | Select the exact board, check the pin table and flash the downloaded file. |
| [Unraid installation](#1-start-the-logger-on-unraid) | Install the logger, dashboard and all 12 firmware templates together from `main`. Skip the historical 2.1 release, ZIP and demo. |
| [Developer and operator handoff](HANDOFF.md) | Architecture, storage, protocols, verification, limitations and field testing. |

## Preview before installing

Open index.html in a modern browser for simulated sensors, charts and projects. Try Sensors → Find devices → Search now, then assign DryerProbe. Use ＋ Project for a third project. Changes in the demo use local browser storage. Firmware downloads are real even in demo mode. For a single-file offline builder run `python3 make_offline.py` from a separate source checkout to create `The-Desert-Tabby-2.8.0-Firmware.html`. Live monitoring, timed checks, shared alerts, named experiments, profiles, backups and archiving require the running logger.

## 1. Start the logger on Unraid

Start the array, [enable Docker](https://docs.unraid.net/unraid-os/using-unraid-to/run-docker-containers/overview/) under **Settings → Docker**, then open **Terminal** in the Unraid WebGUI or SSH in as root. The commands use Bash, `curl`, `tar` and OpenSSL on Unraid. Docker supplies Python. You don't need Git or a PC transfer.

Use a stable LAN IP and reserve TCP port 8787 for Tabby. The installer uses [host networking](https://docs.docker.com/engine/network/drivers/host/) for discovery on UDP 8788. HTTP is unencrypted and anyone who can reach the port can read the dashboard and CSV across projects. Keep it on a trusted LAN. For remote browser access use a private, authenticated TLS proxy with buffering disabled for `/stream`. Never forward port 8787 to the internet.

**Choose one path.** Use [fresh install](#fresh-install) for a new system or [upgrade](#upgrade-an-existing-installation-first) for an existing Tabby or TurtleLog container. If the container is missing but you still have the app folder, see [recovery](#recovery). After installation, [check the logger](#check-the-logger).

### Fresh install

Paste the whole block, including the parentheses. It checks for an existing install and downloads the current source before creating the app folder.

```bash
(
  set -euo pipefail
  umask 077
  cd /mnt/user/appdata
  names=$(docker ps -a --format '{{.Names}}')
  if [[ -e TheDesertTabby || -e TurtleLog ]] || grep -Eq '^(the-desert-tabby|turtlelog)$' <<< "$names"; then
    echo "Found an existing installation. Use the upgrade steps."
    exit 1
  fi
  if command -v ss >/dev/null && [[ -n $(ss -H -ltn 'sport = :8787') ]]; then
    echo "TCP port 8787 is in use."
    exit 1
  fi
  archive=$(mktemp)
  trap 'rm -f -- "$archive"' EXIT
  curl -fsSL --retry 3 -o "$archive" https://github.com/RyuNinja00/The-Desert-Tabby/archive/refs/heads/main.tar.gz
  tar -tzf "$archive" >/dev/null
  docker image inspect python:3.12-alpine >/dev/null 2>&1 || docker pull python:3.12-alpine
  mkdir TheDesertTabby
  cd TheDesertTabby
  tar -xzf "$archive" --strip-components=1
  bash install.sh
)
```

Expect **Tabby 2.8.0 ready on port 8787**. The container is named `the-desert-tabby` and restarts unless stopped. The logger stores readings in `/mnt/user/appdata/TheDesertTabby/data/readings.db`. [Continue to the checks](#check-the-logger).

### Upgrade an existing installation first

Find the old container and its host paths, including stopped containers. Replace the name in the second command if needed.

```bash
docker ps -a --format 'table {{.Names}}\t{{.Status}}\t{{.Image}}'
docker inspect -f '{{range .Mounts}}{{println .Type .Source "->" .Destination}}{{end}}' the-desert-tabby
```

Use the block below for the standard installer layout. Set `old` to the container name and `app` to the parent of the host directory mounted at `/data`. For example, a legacy install may use `old=turtlelog` and `app=/mnt/user/appdata/TurtleLog`. The new container always uses `the-desert-tabby`. If you customized the mounts, networking or installer, review those changes before replacing it.

Allow space for a full backup and SQLite migration. Test a copy first for a large database. The block downloads the code before stopping collection, verifies a private archive of the stopped folder, then removes only the old container. Recreating it loads the current file mounts and keys. It keeps `sensor.env`, `data/` and local Arduino settings in place. The installer adds `ADMIN_KEY` if missing.

```bash
(
  set -euo pipefail
  umask 077
  old=the-desert-tabby
  app=/mnt/user/appdata/TheDesertTabby
  mount=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Type}}:{{.Source}}{{end}}{{end}}' "$old")
  if [[ $mount != "bind:$app/data" || ! -s "$app/data/readings.db" || ! -s "$app/sensor.env" ||
        -L "$app/data" || -L "$app/data/readings.db" || -L "$app/sensor.env" ]]; then
    echo "Check the /data bind mount, readings.db and sensor.env before upgrading."
    exit 1
  fi
  if [[ $old != the-desert-tabby ]] && docker container inspect the-desert-tabby >/dev/null 2>&1; then
    echo "Another container already uses the-desert-tabby."
    exit 1
  fi
  grep -Eq '^SENSOR_KEY=[!-~]{16,96}$' "$app/sensor.env" || { echo "Check SENSOR_KEY in sensor.env"; exit 1; }
  stage=$(mktemp -d)
  trap 'rm -rf -- "$stage"' EXIT
  curl -fsSL https://github.com/RyuNinja00/The-Desert-Tabby/archive/refs/heads/main.tar.gz |
    tar -xz -C "$stage" --strip-components=1
  cd "$stage"
  files=(server.py fieldcheck.py storage.py lab.py notify.py backup.py index.html install.sh)
  templates=(firmware/*.json)
  if (( ${#templates[@]} < 12 )); then echo "Incomplete firmware folder"; exit 1; fi
  for file in "${files[@]}" "${templates[@]}" firmware/esp32.json; do
    test -s "$file" || { echo "Missing $file"; exit 1; }
  done
  bash -n install.sh
  docker image inspect python:3.12-alpine >/dev/null 2>&1 || docker pull python:3.12-alpine

  backup=$(mktemp "$app.backup.XXXXXXXX.tar")
  docker stop "$old"
  tar -cf "$backup" -C "$app" .
  tar -df "$backup" -C "$app" .
  echo "Verified backup: $backup"
  docker rm "$old"
  cp -a "${files[@]}" firmware "$app/"
  cd "$app"
  bash install.sh
)
```

Keep the verified archive private and copy it off the server. Save the path printed after `Verified backup` for [recovery](#recovery).

### Check the logger

Use the actual install folder below. These checks compare the running dashboard and ESP32 template with the downloaded files, even when two builds share a version number.

```bash
(
  set -euo pipefail
  cd /mnt/user/appdata/TheDesertTabby
  curl -fsS http://127.0.0.1:8787/health
  echo
  curl -fsS http://127.0.0.1:8787/ | cmp - index.html
  curl -fsS http://127.0.0.1:8787/firmware/esp32.json | cmp - firmware/esp32.json
  echo "Dashboard and ESP32 template match."
)
```

Look for `"version":"2.8.0"`, `"separateKeys":true` and positive `free` bytes. If readiness times out, check `docker logs --tail 30 the-desert-tabby` and disk space. Let a large migration finish before retrying the checks. Running the installer again will refuse an existing container.

Open `http://YOUR-UNRAID-IP:8787/` on your LAN. “Waiting for the first reading” is normal on a fresh install.

After an upgrade, hard-refresh the dashboard, confirm project assignments, compare a fixed historical CSV window and check for new readings. Existing single-probe boards can keep reporting. For a USB Pico, stop the old bridge and update `pico_bridge.py` on its host before reflashing. Keep the same account, port and endpoint for queued readings. Refresh any offline builder too.

### Get the sensor key on Unraid

The installer saves the logger's `SENSOR_KEY` in `sensor.env`. In a **private Unraid terminal**, run this command to print just the value. Substitute your actual app folder if you used a different path.

```bash
sed -n 's/^SENSOR_KEY=//p' /mnt/user/appdata/TheDesertTabby/sensor.env
```

Copy the output into **Firmware → Sensor key**. The command already strips `SENSOR_KEY=`. Enter the key once per Wi-Fi board, even when one ESP32 handles all six probes. For a USB Pico, enter it at the bridge prompt. If the command prints nothing, check the path and the original `sensor.env` before building.

The dashboard uses a separate **operator key** for edits, device searches and backups. To retrieve it privately, run the same command with `ADMIN_KEY` in place of `SENSOR_KEY`. Keep both keys out of screenshots and never put the operator key in firmware.

### Recovery

- **Backup failed before container removal.** The old files and container are still in place. Use `docker start the-desert-tabby` with the original name to resume logging while you investigate.
- **Container missing.** Confirm with `docker ps -a`. Back up the whole app folder first. If the matching code, `sensor.env` and `data/` are intact, change into that folder and run `bash install.sh`. If recordings exist but the key file is missing, restore the original `sensor.env` first.
- **Roll back after migration.** Stop and remove the replacement container, move its whole folder aside, and restore the verified archive into an empty folder at the original path with `tar -xf /path/to/verified-backup.tar -C /path/to/empty-folder`. Run the restored `bash install.sh` there. Keep the old software with its original database. Later readings remain in the folder you moved aside.

## 2. Connect the probes

For multiple probes on a WROOM-32, follow the [multiplexer wiring and setup](FIRMWARE.md#tca9548a-on-esp32-devkit-v1). The D1 mini example below uses one directly connected sensor.

For all board pinouts see [the controller table](FIRMWARE.md#choose-a-controller). Disconnect power. Follow labels on your particular 3.3 V compatible I²C breakout, regardless of pin order.

| D1 mini | SHT41 or SHT45 |
|---|---|
| 3V3 | VCC or 3V3 |
| G | GND |
| D2 (GPIO4) | SDA |
| D1 (GPIO5) | SCL |

Use short wires and a breakout with I²C pull-ups to 3.3 V. Never apply 5 V to the sensor or data pins. Keep the ESP and USB power outside the enclosure if possible. Keep the sensor away from board heat, dryer exhaust and direct contact with sieves. Seal the cable entry. Start with all probes side by side for half an hour and record differences before separating them.

## 3. Build and flash each controller

1. Open **Firmware** on the live dashboard. To prefill a reserved name, open **Sensors** and press **Build firmware** on its card. Choose the controller, sensor and sample interval. For the [six-probe fridge](FIRMWARE.md#tca9548a-on-esp32-devkit-v1), select **ESP32 DevKit V1 · WROOM-32 → Use a TCA9548A multiplexer → Wine fridge preset · 6 probes**.
2. Give each probe a unique name without spaces. For example, use `Upper-Fridge` or `Upper_Fridge` for CH 0. The preset uses `Fridge-Upper`.
3. For Wi-Fi boards, enter your Wi-Fi credentials, the logger's LAN address in **Server URL** (for example, `http://192.168.1.50:8787`) and the [sensor key from Unraid](#get-the-sensor-key-on-unraid). The builder adds `/sample`. Standard Picos require the USB bridge on a connected host.
4. Press **Build & download**. Follow the displayed instructions to flash the full ESP binary at address zero or copy the Pico UF2 in BOOTSEL mode. See [the firmware guide](FIRMWARE.md) for commands and verification.

Keep Wi-Fi downloads private. They contain the password and sensor key. Delete them after flashing.

### Optional manual Arduino IDE workflow for a D1 mini

Copy `TurtleNode/settings.h.example` to `TurtleNode/settings.h` before opening the sketch. Keep that local file private. Manual builds report a generic SHT4x label.

1. Install Arduino IDE 2 from https://www.arduino.cc/en/software/
2. In File → Preferences add https://arduino.esp8266.com/stable/package_esp8266com_index.json to Additional Boards Manager URLs.
3. In Boards Manager install esp8266 by ESP8266 Community 3.1.2. Select LOLIN(WEMOS) D1 R2 & mini. No extra libraries.
4. Open TurtleNode/TurtleNode.ino. Edit the settings.h tab. Enter your 2.4 GHz Wi-Fi credentials, the full endpoint like http://192.168.1.50:8787/sample and SENSOR_KEY. Keep telemetry.h next to the sketch. Escape double quotes and backslashes in C++ strings. Use a unique nodeName such as BoxTurtle, Room or WineFridge. Begin with a letter or digit and use only letters, digits, underscores and dashes, maximum 32 characters. Reusing a name merges histories.
5. Connect via USB data cable, select the COM port and click Upload. Open Serial Monitor at 115200 baud. HTTP 200 with a valid reading means saved. A fault report with `ok=false` can also receive HTTP 200 without adding a measurement. Repeat with a different name per board. Label each board.
6. For 403 check the key. For negative HTTP codes check IP, port, LAN isolation and firewall. For SHT4x errors check power, SDA/SCL and address 0x44. For no COM port check the data cable and USB serial driver for your board.

## Manage projects and sensors

- Use ＋ Project beside the project tabs. Name the project, choose existing sensors or reserve a name, review the move, then create it. You can start empty. Tabs scroll sideways when there are many. A red dot on a tab means one of its sensors needs attention. Settings can rename the selected project.
- Devices have one current project. Unreserved devices first report to the original project even after you rename it. For a new installation, reserve the exact firmware nodeName before powering up a board if you want the first sample in another project.
- Press Sensors for all monitored boards, including offline and reserved boards. Type a sensor or project name, or filter by project. Press **Move** under a card to change its project. Your browser's back button returns to the project. The board appears as waiting until it submits a reading in the new project. A connector failure or power loss does not move past data.
- Changing the project affects future readings. Earlier samples, notes and exports remain in the original project. It is normal for a moved sensor to appear in that project's history after it has left the live cards. Project filters separate data, not access permissions.
- Use ADMIN_KEY for project changes, discovery and notes. It stays in page memory until a reload, and your password manager can fill it in. Changes on the server are shared between browsers. Settings, device limits, and the most recently opened project are local to a browser. Changing a view setting does not change firmware sampling or retention.
- Settings include light or dark appearance, °C or °F, compact cards, chart height and the default range. The offline timeout and live-data check are under Advanced. °F changes only what is on screen. Exports, calibration offsets and stored readings stay in °C. Saving settings returns the chart to the latest time. Changes to the graph metric and window are remembered when switching tabs within the open page.

## Find devices

1. Start with a board running the included firmware on the same IPv4 LAN, or a USB Pico with its bridge running. The attached SHT41 or SHT45 is a wired I²C device at 0x44. Wireless controllers answer LAN queries. USB boards appear through recent reports. A bare board, an unpowered sensor, and unrelated firmware cannot answer this protocol.
2. Open Sensors → Find devices → Search now. The server broadcasts a short discovery query to UDP port 8788 for roughly three seconds. It merges results with authenticated board reports received in the previous 45 seconds. The browser does not need to be on the board's Wi-Fi if it can access the server privately.
3. Check the board ID, IP, signal and SHT4x serial. A wiring fault still permits detection of the controller. LAN results are unauthenticated hints. Confirm the printed board ID in Serial Monitor. Assigning a result reserves the nodeName for incoming readings. It does not write Wi-Fi credentials, the server address or the sensor key onto hardware. A LAN-only result may be configured for another server.
4. A duplicate ID warning refers to two board or channel IDs reporting the same nodeName. Give one a unique name and wait 45 seconds. Same-name reports from two current v2 chips are rejected with HTTP 409 while both remain active. If the board is missing, check guest Wi-Fi isolation, separate VLANs, host firewall and firmware. Search only reaches the local broadcast segment. Unraid with several interfaces may send broadcasts over the default route only. A configured device can still report via HTTP.
5. Firmware responds to same-subnet discovery queries with node name, board ID, sensor serial, health and signal. It never includes the password or key in UDP. Use only on a trusted LAN. The new installer uses Docker host networking for broadcasts. The UI listens on TCP 8787 on the host interfaces. Keep it off the public internet. To use bridge mode instead, replace --network host in install.sh with -p 8787:8787. Recent HTTP check-ins work this way but direct LAN discovery may not.

## Check the sensors before your first enclosure test

1. Open the live project and select **Sensor check → New check**. Select the sensors to include. Pick **15 minutes** for a quick test or **24 hours** for an endurance check. One-hour and six-hour tests are available too.
2. Match each interval to the board. Recent 2.6 devices supply the last reported interval. Confirm it manually for legacy devices or reserved names, which default to two seconds in this form. The collector never changes board settings.
3. Press **Start check** with ADMIN_KEY. You can close the browser and return later. Each project supports one check at a time. The checked nodes stay assigned for the duration. **Stop early** saves the partial result and keeps logging.
4. Reopen **Sensor check**, or press **Refresh** for a new snapshot. Look for gaps, restarts and probe changes. Use **↓ CSV** to save the displayed summary. Select an earlier check from the most recent 50. Reopen the report after any backlog drains, since recovered samples can fill gaps.
5. Start with a short test of the D1 mini and SHT41. At two seconds the target is 450 readings per sensor in 15 minutes and 43,200 per day. A clean result confirms continuity only. Compare probes in the same stable air separately to check accuracy and heat bias.

The report compares elapsed time and expected cadence with actual sample counts. Known faults count as received frames, never valid humidity readings. A gap includes the time before the first valid reading and after the last one. Missing sequence numbers are detectable only between numbered frames from the same board and boot session. A missing first or last frame can escape that count. Restarts are session changes observed for the same board. Delayed readings use estimated replay age, which excludes unmeasured network latency.

## Shared alerts, calibration and diagnostics

- Press **Set limit** on a card, or open **Sensors → Alerts & calibration**. Set an upper RH limit and the offline timeout. The collector evaluates every accepted reading, stores peaks, and checks outages every three seconds, even with the browser closed. First contact starts monitoring. A reservation alone never triggers an offline alert.
- **Alerts** shows up to 100 episodes, unread first. Mark one or all of them as read. A high-humidity alert closes once the reading is 0.5 points below the limit, so hovering at the limit counts as one alert. Replayed high readings are recorded separately. Restarting the collector does not count as a sensor outage. **Alerts → Set device limits** colors cards in one browser without a key. A shared limit overrides a device limit. A saved shared timeout overrides the display timeout.
- Open **Sensors → Technical details** to see hardware ID, probe serial, sample interval, firmware, uptime, sequence and reported queue depth and drops where supported. A sensor fault stays visible until a good report. Duplicate names require separate firmware names.
- **Alerts & calibration → Calibration** stores reference minus probe offsets and a note for the reported serial. First compare probes side by side in the same stable air. The adjusted line on the card is a preview. All graphs, reports, alerts and CSV values stay raw. A serial mismatch deactivates the preview. Save zeros to reset. Profiles require a valid serial.
- **Alerts & calibration → Archive sensor** hides a card and pauses new alerts. **Settings → Backup, storage & archives** can hide a non-default project, restore items, check free space, forget the operator key or download the database. Archiving keeps all raw records and incoming logging. Finish a run before moving or hiding its probes.

### Alerts on your phone

The collector can send a message when a problem starts and another when it clears. This works with [ntfy](https://ntfy.sh), a self-hosted ntfy server, or a Discord webhook. It is off until you add the address yourself.

1. For ntfy, install its app and subscribe to a topic with a long, random name. Anyone who knows the name can read the messages. For Discord, create a webhook in the channel's settings and copy its URL.
2. Add one line to `sensor.env`, without quotes. A protected ntfy topic also needs `NOTIFY_TOKEN=`.

       NOTIFY_URL=https://ntfy.sh/your-long-random-topic

3. Recreate the container so that it reads the new line. Your recordings stay in `data/`.

       docker stop the-desert-tabby && docker rm the-desert-tabby && bash install.sh

4. Open **Alerts → Send a test message**.

Messages contain the sensor name, project, problem and humidity, and they pass through the service you choose. The same problem on the same sensor sends at most one message every 15 minutes. Failed messages are tried three times, then dropped. The alert itself is always kept in **Alerts**.

## A repeatable BoxTurtle test

1. Assign `Box-Inside` and `Room-Air` to the same tab. Keep the inside probe away from the controller, dryer outlet and sieves. Check both live traces.
2. In **Experiments → New experiment**, select the inside probe and optional room reference. Name the run after the seal or setup. Record the dryer state and a recovery target, for example 20% RH.
3. For a sieve test enter a batch ID, basket tare and initial **gross** mass. With 185 g of sieves and a 25 g basket, enter 25 and 210. A run without sieves can omit the mass.
4. Press **Mark door closed** and confirm at each closure. The live strip shows time elapsed and the inside-minus-room difference. The report measures time until the first inside sample at or below target before the next closure or finish. A reading can meet the target immediately. Gaps may overstate recovery.
5. Reopen **Experiments** for a fresh snapshot. Finish with the same basket and scale. Final gross mass minus initial gross mass gives gain. Compare similar loads, starting conditions and targets using the latest 12 runs. Select runs and press **Print selected / Save PDF**. The database keeps older runs. One run can be active per project.
6. The paired difference uses each inside reading and its closest room reading within five seconds. A slower room probe can supply multiple matches. Positive absolute-humidity change can reflect temperature, mixing, leakage or moisture release. It is insufficient to infer a leak rate or filament water content.

## Experiment tools on each tab

- Moisture trend shows first and last absolute humidity and net change per elapsed hour. Select a period of at least 10 minutes. Interpret in the context of ambient humidity, heating, door events, gaps and desiccant. This does not estimate a physical leak rate.
- Compare sensors side by side over a stable period with probes co-located. Pick one reference. The suggestions average the difference between matched time-bin means, with at least five matched bins. They do not establish absolute accuracy or modify measurements. Shorter ranges provide finer comparison.
- Use **Log event** for notes. Set **When** to record something that already happened. **Edit** beside a note corrects or deletes it.
- To follow desiccant informally, use Log event → Sieves added, then Sieves removed. Weigh the same basket with the same tare. Each removal is paired with the most recent unmatched addition in the visible window. The tool reports mass change and elapsed time, without predicting exhaustion.
- Choose Print or save as PDF to generate a report for the selected project, interval and metric using your browser's print dialog. Check the selected sensors and reference first. Use **Everything (ZIP)** for a ZIP of raw samples, notes, faults, episodes and overlapping runs. The ZIP uses UTC epoch seconds. CSV and event JSON also download separately.

## 4. Run a test

Set the range to 1 hour, select RH and check both Room and BoxTurtle. Use Log event to mark door closure. Compare absolute humidity during heating as well as RH. Absolute humidity is an indoor approximation, affected by air exchange and temperature. It cannot directly measure filament moisture. Export CSV before changing setups.

### How to read the dashboard

- The default interval for newly built firmware is two seconds. Use one second for short, fast tests, five or ten seconds for lighter logging. Changing this setting requires a new firmware download and flash. It sets a target. Network calls, actual sensor response and airflow can add delay.
- Cards follow the latest data while the graph is paused. Server-sent events push changes. The viewer falls back to one-second polling on stream loss and resynchronizes after reconnect. A failed board stays flagged. A lost server connection flags stale cards. Dew point uses an indoor approximation and is undefined at zero RH.
- Choose 15 minutes or one hour for raw points. Longer windows use weighted interval means and min–max shading. Short gaps can be hidden in a bin. Hover, tap or use arrow keys for sample times. The live plot periodically reconciles with SQLite. Use the CSV for exact analysis. Both endpoints are included. Deduplicate adjacent downloads by sample ID within this database.
- Use **Log event** for notes, heater settings or manual mass entries. Exported files include unchecked sensors. Time on cards uses the browser's zone. Keep server and bridge clocks synchronized. Wi-Fi replay times are estimates from elapsed board time. A late upload at a project boundary can be uncertain by the transport delay.

## Storage and recovery

SQLite retains raw readings indefinitely. Four boards at two seconds produce 172,800 rows per day. The test database used about 1 GiB for 30 days including indexes and summaries. Budget extra for live writes, backups, migrations and temporary ZIPs. Archiving does not reclaim disk space.

**Online backup** · Use Settings → Backup, storage & archives → Download backup with ADMIN_KEY. Store sensor.env and application files separately. For a large database use a stopped folder copy or the Python utility below. Keep snapshots private.

**Restore drill** · On a computer with Python 3.10+ and enough space, verify a backup and create a fresh file. Replace the example name with your download.

    python3 backup.py Tabby-backup.db
    python3 backup.py Tabby-backup.db restored/readings.db

Create the empty `restored` folder first. The second command verifies the source and destination and refuses to overwrite an existing file. To activate a verified copy, stop the collector, move the entire existing data directory aside, then use the restored directory as `data/`. Recreate the container with its matching sensor.env and app files. Confirm history, notes, projects and a fresh reading before relying on it. Keep the old directory until verified.

## Development

Use Python 3.10+ with long random SENSOR_KEY and ADMIN_KEY values. Run `python3 server.py` from the extracted folder. See [HANDOFF.md](HANDOFF.md) for isolated tests and upgrade details, and [FIRMWARE.md](FIRMWARE.md) for board builds and flashing.
