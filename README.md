# The Desert Tabby 2.10.0 | Multi-project humidity monitor

Monitor temperature and relative humidity in filament dry boxes and other enclosures. Assign boards to projects, graph them together, mark experiments and export measurements. A local Python and SQLite logger collects data even with the browser closed.

**[Install on Unraid from the command line](#1-start-the-logger-on-unraid)** · [Upgrade an existing logger](#upgrade-an-existing-installation-first) · [Download the current source ZIP](https://github.com/RyuNinja00/The-Desert-Tabby/archive/refs/heads/main.zip)

**New in 2.10.0** · [Calibrate against one or more references](#calibrate-against-multiple-probes) from a shared time window. Apply humidity, temperature or both in one step. Existing saved profiles now affect the displayed readings, history, alerts, exports and experiments for the matching probe. Review older offsets and alert limits when upgrading. All samples stay intact. No board reflash is needed.

**New in 2.9.1** · Connect up to eight SHT41 or SHT45 probes to a **Raspberry Pi Pico W** using a TCA9548A. Follow the [Keyestudio KS3017 wiring diagram](Pico-W-wiring.svg) and [Pico W setup](FIRMWARE.md#pico-w-with-keyestudio-ks3017). This uses the shield’s I²C0 header, GP20 and GP21. Direct Pico W builds still use GP4 and GP5.

**Upgrading from 2.9.x?** Use [Settings → Software updates](#update-from-settings) after the new release reaches main. Make a database backup first, then refresh the browser when the update finishes. Calibration runs on the logger. A 2.9.0 logger accepts Pico W readings but its firmware shortcut assumes a multiplexed ESP32. Use a 2.9.1 or later builder for Pico W multiplexing.

**New in 2.9** · Flash one WROOM-32 to [automatically scan eight TCA9548A channels](FIRMWARE.md#tca9548a-on-esp32-devkit-v1). Open **Sensors** to give each probe a name like `Upper Fridge`, choose SHT41 or SHT45 and assign its project. Move a probe to a different port and its history, alerts and calibration follow its serial number. [Software updates](#update-from-settings) are now available in Settings.

**Coming from 2.8?** Run the [Unraid upgrade](#upgrade-an-existing-installation-first) once, then rebuild and flash your multiplexed ESP32. Previous channel names remain separate historical streams. Automatic probe IDs start new streams. Set the display names, models, projects, limits and calibration for the newly discovered probes. Direct single-probe boards do not need reflashing for this feature.

**From 2.7** · A status line tells you at a glance whether every sensor is fine. Cards show the change over the last hour, and limits are set directly on the card. Notes can be backdated, corrected and deleted. Alerts can reach your phone. There is a dark mode, a °F option and a phone layout with the main pages at the bottom of the screen. Several alert, live-update and USB bridge faults are fixed. Existing 2.6 boards need no reflash.

**From 2.6.1** · Use **Sensor check** for a timed continuity report, including sequence gaps, probe faults and recovered data. The USB bridge prioritizes recent readings during recovery.

**Included from 2.6** · Live updates, configurable intervals, outage recovery, shared alerts, backup and restore, calibration profiles, and named enclosure experiments. The monitoring service runs on a private LAN. The single-file firmware builder works offline.

**Firmware** builds a downloadable file for a direct SHT41 or SHT45 on every supported board, plus automatic multiplexing on WROOM-32 and Pico W. Choose an ESP8266 D1 mini, ESP32 DevKit V1, ESP32-C2/C3/C5/C6/C61, Raspberry Pi Pico or Pico 2. The W variants report over Wi-Fi. Standard Picos require the included USB bridge. All 12 controller profiles compiled and passed browser download checks with both models. Physical board validation is pending.

| Start here | What to do |
| --- | --- |
| [Firmware guide](FIRMWARE.md) | Select the exact board, check the pin table and flash the downloaded file. |
| [Unraid installation](#1-start-the-logger-on-unraid) | Install the logger, dashboard and all 12 firmware templates together from `main`. Skip the historical 2.1 release, ZIP and demo. |
| [Developer and operator handoff](HANDOFF.md) | Architecture, storage, protocols, verification, limitations and field testing. |

## Preview before installing

Open index.html in a modern browser for simulated sensors, charts and projects. Try Sensors → Find devices → Search now, then assign DryerProbe. Use ＋ Project for a third project. Changes in the demo use local browser storage. Firmware downloads are real even in demo mode. For a single-file offline builder run `python3 make_offline.py` from a separate source checkout to create `The-Desert-Tabby-2.10.0-Firmware.html`. Live monitoring, timed checks, shared alerts, named experiments, profiles, backups and archiving require the running logger.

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

Expect **Tabby 2.10.0 ready on port 8787**. The container is named `the-desert-tabby` and restarts unless stopped. The logger stores readings in `/mnt/user/appdata/TheDesertTabby/data/readings.db`. [Continue to the checks](#check-the-logger).

### Upgrade an existing installation first

For the first upgrade to 2.9, run the commands in the **Unraid terminal**. A Docker restart alone cannot add the new launcher and release folder. Finish any active experiment or sensor check first. The commands below install the published version on `main`. The in-app checker needs the 2.9 release manifest on that branch. For a pre-merge trial, replace the archive URL with the tarball for the reviewed commit, `https://github.com/RyuNinja00/The-Desert-Tabby/archive/COMMIT_SHA.tar.gz`, using the full commit ID.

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
  envfile="$app/sensor.env"
  if [[ $(grep -c '^SENSOR_KEY=' "$envfile") != 1 ]] || ! grep -Eq '^SENSOR_KEY=[!-~]{16,96}$' "$envfile"; then
    echo "Check SENSOR_KEY in sensor.env"
    exit 1
  fi
  if grep -q '^ADMIN_KEY=' "$envfile"; then
    if [[ $(grep -c '^ADMIN_KEY=' "$envfile") != 1 ]] || ! grep -Eq '^ADMIN_KEY=[!-~]{16,96}$' "$envfile" ||
       [[ $(sed -n 's/^SENSOR_KEY=//p' "$envfile") == "$(sed -n 's/^ADMIN_KEY=//p' "$envfile")" ]]; then
      echo "Check for one separate ADMIN_KEY in sensor.env"
      exit 1
    fi
  fi
  stage=$(mktemp -d)
  trap 'rm -rf -- "$stage"' EXIT
  curl -fsSL https://github.com/RyuNinja00/The-Desert-Tabby/archive/refs/heads/main.tar.gz |
    tar -xz -C "$stage" --strip-components=1
  cd "$stage"
  files=(server.py fieldcheck.py storage.py lab.py notify.py updates.py backup.py index.html install.sh release.json README.md FIRMWARE.md HANDOFF.md)
  templates=(firmware/*.json)
  if (( ${#templates[@]} < 12 )); then echo "Incomplete firmware folder"; exit 1; fi
  for file in "${files[@]}" "${templates[@]}" firmware/esp32.json firmware/picow.json; do
    test -s "$file" || { echo "Missing $file"; exit 1; }
  done
  grep -q '"mux":2' firmware/esp32.json || { echo "Expected a 2.9 automatic ESP32 template"; exit 1; }
  grep -q '"mux":2' firmware/picow.json || { echo "Expected a 2.9.1 automatic Pico W template"; exit 1; }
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

### Update from Settings

Once you have installed 2.9 with `install.sh`, open **Settings → Software updates → Check for updates**. Enter the operator key if prompted. The check contacts GitHub only when requested. It compares the running version with the numbered release on `main`. A newer compatible version enables **Update to …**. Confirm when logging can pause briefly.

The updater downloads the specific commit shown, checks the release manifest, tests startup, saves a verified SQLite snapshot under `releases/before-*.db`, and restarts the app inside the container. The dashboard reloads on success. Check the version, the most recent reading and available storage. Keep a separate backup of the app folder and `sensor.env`. Old downloads and snapshots use disk space.

The button updates the logger, web interface and bundled firmware templates. It leaves flashed boards, the Docker base image, container mounts and environment alone. Use the terminal for changes to the installer or container layout. The container has no Docker socket. Keep `releases/` private and writable only by the service and trusted administrators. The updater trusts the project's GitHub `main` branch over HTTPS. Allow outbound HTTPS to `api.github.com`, `raw.githubusercontent.com` and `codeload.github.com` for updates.

### Check the logger

Use the actual install folder below. These checks compare the running dashboard, ESP32 and Pico W templates with the downloaded files, even when two builds share a version number.

```bash
(
  set -euo pipefail
  cd /mnt/user/appdata/TheDesertTabby
  curl -fsS http://127.0.0.1:8787/health
  echo
  # Use the active downloaded release after an in-app update.
  release=$(docker exec the-desert-tabby python -c 'import json,urllib.request as u; print(json.load(u.urlopen("http://127.0.0.1:8787/health"))["release"] or "")')
  if [[ $release =~ ^[0-9a-f]{40}$ ]]; then cd "releases/$release"; fi
  curl -fsS http://127.0.0.1:8787/ | cmp - index.html
  curl -fsS http://127.0.0.1:8787/firmware/esp32.json | cmp - firmware/esp32.json
  curl -fsS http://127.0.0.1:8787/firmware/picow.json | cmp - firmware/picow.json
  echo "Dashboard and both automatic templates match."
)
```

Look for `"version":"2.10.0"`, `"separateKeys":true` and positive `free` bytes. A subsequent update shows its newer version and commit in `release`. If readiness times out, check `docker logs --tail 30 the-desert-tabby` and disk space. Let a large migration finish before retrying the checks. Running the installer again will refuse an existing container.

Open `http://YOUR-UNRAID-IP:8787/` on your LAN. “Waiting for the first reading” is normal on a fresh install.

After an upgrade, hard-refresh the dashboard, confirm project assignments, compare a fixed historical CSV window and check for new readings. Existing single-probe boards can keep reporting. For a USB Pico, stop the old bridge and update `pico_bridge.py` on its host before reflashing. Keep the same account, port and endpoint for queued readings. Refresh any offline builder too.

### Get the sensor key on Unraid

The installer saves the logger's `SENSOR_KEY` in `sensor.env`. In a **private Unraid terminal**, run this command to print just the value. Substitute your actual app folder if you used a different path.

```bash
sed -n 's/^SENSOR_KEY=//p' /mnt/user/appdata/TheDesertTabby/sensor.env
```

Copy the output into **Firmware → Sensor key**. The command already strips `SENSOR_KEY=`. Enter the key once per Wi-Fi board, even when one Pico W or ESP32 handles all six probes. For a USB Pico, enter it at the bridge prompt. If the command prints nothing, check the path and the original `sensor.env` before building.

The dashboard uses a separate **operator key** for edits, device searches and backups. To retrieve it privately, run the same command with `ADMIN_KEY` in place of `SENSOR_KEY`. Keep both keys out of screenshots and never put the operator key in firmware.

### Recovery

- **Update check or download failed.** Check the GitHub connection, free space and `docker logs --tail 50 the-desert-tabby`. A failed verification leaves the running version untouched. If the new process exits before opening the server, the next container start uses the previous selection. If needed, use `docker start the-desert-tabby` and verify `/health`. A database change may require restoring a matching backup.
- **Return to the installed base version.** Stop the container, back up the whole stopped folder, and move the `releases/current` and `releases/pending` files aside if present. Before starting the container, restore the matching database from a verified snapshot if the schema changed. Keep later readings separately.

- **Backup failed before container removal.** The old files and container are still in place. Use `docker start the-desert-tabby` with the original name to resume logging while you investigate.
- **Container missing.** Confirm with `docker ps -a`. Back up the whole app folder first. If the matching code, `sensor.env` and `data/` are intact, change into that folder and run `bash install.sh`. If recordings exist but the key file is missing, restore the original `sensor.env` first.
- **Roll back after migration.** Stop and remove the replacement container, move its whole folder aside, and restore the verified archive into an empty folder at the original path with `tar -xf /path/to/verified-backup.tar -C /path/to/empty-folder`. Run the restored `bash install.sh` there. Keep the old software with its original database. Later readings remain in the folder you moved aside.

## 2. Connect the probes

For multiple probes, follow the wiring and setup for [Pico W](FIRMWARE.md#pico-w-with-keyestudio-ks3017) or [WROOM-32](FIRMWARE.md#tca9548a-on-esp32-devkit-v1). The D1 mini example below uses one directly connected sensor.

For all board pinouts see [the controller table](FIRMWARE.md#choose-a-controller). Disconnect power. Follow labels on your particular 3.3 V compatible I²C breakout, regardless of pin order.

| D1 mini | SHT41 or SHT45 |
|---|---|
| 3V3 | VCC or 3V3 |
| G | GND |
| D2 (GPIO4) | SDA |
| D1 (GPIO5) | SCL |

Use short wires and a breakout with I²C pull-ups to 3.3 V. Never apply 5 V to the sensor or data pins. Keep the ESP and USB power outside the enclosure if possible. Keep the sensor away from board heat, dryer exhaust and direct contact with sieves. Seal the cable entry. Start with all probes side by side for half an hour and record differences before separating them.

## 3. Build and flash each controller

1. Open **Firmware** and select your exact controller. On a **Raspberry Pi Pico W** or **ESP32 DevKit V1 · WROOM-32**, enable **Auto-detect probes on a TCA9548A multiplexer** if fitted. Check the switch address (usually 0x70) and choose the reading interval. No channel list is needed.
2. For a direct sensor, select its model and enter a unique hardware ID without spaces, such as `Upper-Fridge`. Use **Sensors → Build firmware** to prefill an existing ID. You can change the display name later.
3. For Wi-Fi, enter your 2.4 GHz credentials, the logger's LAN address in **Server URL** (for example, `http://192.168.1.50:8787`) and the [sensor key from Unraid](#get-the-sensor-key-on-unraid). Replace a prefilled Tailscale address with your LAN address. The builder adds `/sample`. Standard Picos use the USB bridge.
4. Press **Build & download**. Flash the [Pico](FIRMWARE.md#flash-a-raspberry-pi-pico) or [ESP](FIRMWARE.md#flash-one-esp-board) once for all eight ports.
5. Open **Sensors**. Each switch shows CH 0–7. Choose a connected probe, enter a display name such as **Upper Fridge**, select its model from the physical label and choose a project. Save with the operator key. New probes start as SHT4x in the first project. Earlier readings stay in the project that received them.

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
- Use **Edit probe** or **Rename** to change a display name without changing the underlying ID. CSV uses stable IDs. Devices have one current project. Unreserved devices first report to the original project even after you rename it. For a direct probe, reserve the exact firmware nodeName before powering up a board if you want the first sample in another project.
- Press Sensors for all monitored boards, including offline and reserved boards. Type a sensor or project name, or filter by project. Press **Move** under a card to change its project. Your browser's back button returns to the project. The board appears as waiting until it submits a reading in the new project. A connector failure or power loss does not move past data.
- Changing the project affects future readings. Earlier samples, notes and exports remain in the original project. It is normal for a moved sensor to appear in that project's history after it has left the live cards. Project filters separate data, not access permissions.
- Use ADMIN_KEY for project changes, discovery and notes. It stays in page memory until a reload, and your password manager can fill it in. Changes on the server are shared between browsers. Appearance, display preferences and the most recently opened project are local to a browser. Saved alert rules and sensor labels are shared. Changing a view setting does not change firmware sampling or retention.
- Settings include light or dark appearance, °C or °F, compact cards, chart height and the default range. The offline timeout and live-data check are under Advanced. °F changes only what is on screen. Exports, calibration offsets and stored readings stay in °C. Saving settings returns the chart to the latest time. Changes to the graph metric and window are remembered when switching tabs within the open page.

## Find devices

Multiplexed probes appear automatically under **Sensors** as soon as the server receives a scan. No search is necessary. If you replace a probe, its new serial gets a new stream. The displaced probe appears as missing until it returns or you archive it. Power down before rewiring. A disconnected switch or incorrect address produces a switch error.

1. Start with a board running the included firmware on the same IPv4 LAN, or a USB Pico with its bridge running. The attached SHT41 or SHT45 is a wired I²C device at 0x44. Wireless controllers answer LAN queries. USB boards appear through recent reports. A bare board, an unpowered sensor, and unrelated firmware cannot answer this protocol.
2. Open Sensors → Find devices → Search now. The server broadcasts a short discovery query to UDP port 8788 for roughly three seconds. It merges results with authenticated board reports received in the previous 45 seconds. The browser does not need to be on the board's Wi-Fi if it can access the server privately.
3. Check the board ID, IP, signal and SHT4x serial. A direct board can answer with a wiring fault. Automatic discovery lists only identified probes. Check the switch map for a missing probe or switch error. LAN results are unauthenticated hints. Confirm the printed board ID in Serial Monitor. Assigning a result reserves the nodeName for incoming readings. It does not write Wi-Fi credentials, the server address or the sensor key onto hardware. A LAN-only result may be configured for another server.
4. A duplicate ID warning refers to two board or channel IDs reporting the same nodeName. Give one a unique name and wait 45 seconds. Same-name reports from two current v2 chips are rejected with HTTP 409 while both remain active. If the board is missing, check guest Wi-Fi isolation, separate VLANs, host firewall and firmware. Search only reaches the local broadcast segment. Unraid with several interfaces may send broadcasts over the default route only. A configured device can still report via HTTP.
5. Firmware responds to same-subnet discovery queries with node name, board ID, sensor serial, health and signal. It never includes the password or key in UDP. Use only on a trusted LAN. The new installer uses Docker host networking for broadcasts. The UI listens on TCP 8787 on the host interfaces. Keep it off the public internet. To use bridge mode instead, replace --network host in install.sh with -p 8787:8787. Recent HTTP check-ins work this way but direct LAN discovery may not.

## Check the sensors before your first enclosure test

1. Open the live project and select **Sensor check → New check**. Select the sensors to include. Pick **15 minutes** for a quick test or **24 hours** for an endurance check. One-hour and six-hour tests are available too.
2. Match each interval to the board. Recent 2.6 devices supply the last reported interval. Confirm it manually for legacy devices or reserved names, which default to two seconds in this form. The collector never changes board settings.
3. Press **Start check** with ADMIN_KEY. You can close the browser and return later. Each project supports one check at a time. The checked nodes stay assigned for the duration. **Stop early** saves the partial result and keeps logging.
4. Reopen **Sensor check**, or press **Refresh** for a new snapshot. Look for gaps, restarts and probe changes. Use **↓ CSV** to save the displayed summary. Select an earlier check from the most recent 50. Reopen the report after any backlog drains, since recovered samples can fill gaps.
5. Start with a short test of the D1 mini and SHT41. At two seconds the target is 450 readings per sensor in 15 minutes and 43,200 per day. A clean result confirms continuity only. Compare probes in the same stable air separately to check accuracy and heat bias.

The report compares elapsed time and expected cadence with actual sample counts. Known faults count as received frames, never valid humidity readings. A gap includes the time before the first valid reading and after the last one. Missing sequence numbers are detectable only between numbered frames from the same board and boot session. A missing first or last frame can escape that count. Restarts are session changes observed for the same board. Delayed readings use estimated replay age, which excludes unmeasured network latency.

## Calibrate against multiple probes

1. Put the probes together in the same stable air, away from the controller and heat sources. Allow them to settle. On their shared project tab, select the stable period in **History**, for example the last 6 hours of an overnight test. Keep all participating sensors visible in the legend.
2. Under **Tests and tools → Compare sensors side by side**, check the reference probes. For example, choose two SHT45s to establish a common baseline for those two probes and a third SHT41. The selection can include just one reference.
3. Check the comparison timestamp and pair counts. **Refresh comparison** captures the latest window. A pair is a time interval containing the target and every selected reference. At least five such intervals are required. Each reference contributes one mean per interval, even when sampling rates differ. Each eligible interval has equal weight.
4. Under **Apply**, select the sensors to adjust. With multiple references you can align the references themselves to the group mean. Uncheck any probe that was in a different enclosure. Choose **Humidity**, **Temperature** or both. A measurement you leave unchecked retains its previous correction. Offsets use percentage points of RH and °C even when the display uses °F.
5. Choose **Review calibration**. Verify the serials and old → new offsets, enter an optional note and choose **Apply calibration**. Enter the operator key if prompted. The server verifies the window and saves the whole selection together. If a probe changed, select a stable period after the change. The offline demo previews comparisons only.

The comparison always starts with raw readings. For instance, if the two references average 35.80 and 35.58% RH in each interval, their mean is 35.69%. Adjustments are −0.11 and +0.11 RH points. A third probe at 38.73% receives −3.04 points. The saved offsets stay fixed when probes move to different shelves. Repeating the calibration replaces the selected offsets. This establishes relative agreement in the tested conditions. Absolute accuracy requires a known standard.

**Verify or undo.** Live cards show calibrated values with the original RH and temperature underneath. **Show raw history** changes the chart, summary and trends for inspection. **Sensors → Alerts & calibration → Calibration** lets you edit a single probe or select **Reset both offsets to zero**, then **Save calibration**. Calibration follows the sensor ID and serial. A replacement with another serial does not inherit the correction.

**What changes.** Saved offsets apply to existing and future readings for the matching probe, including replays, summaries, chart ranges, dew point, water in air, experiments and printed reports. Corrected RH is limited to 0–100% before calculating water in air. Alerts and notifications use corrected humidity. Previously recorded alert peaks and closed episodes keep the values at the time of the event. Export a report before recalibrating if you need a fixed copy of its results.

**What stays raw.** Original samples remain in SQLite and backups. Readings CSV includes the current calibrated values, corresponding `raw_temp_c`, `raw_rh_percent`, `raw_absolute_g_m3` and `profile_id`. Everything ZIP retains the original `samples.csv` and adds `calibrated.csv` joined by `sid`. `window.json` records profiles and calibration batches with reference sensors and time windows.

## Shared alerts, calibration and diagnostics

- Press **Set limit** on a card, or open **Sensors → Alerts & calibration**. Set an upper RH limit and the offline timeout. The collector evaluates every accepted reading, stores peaks, and checks outages every three seconds, even with the browser closed. First contact starts monitoring. A reservation alone never triggers an offline alert.
- **Alerts** shows up to 100 episodes, unread first. Mark one or all of them as read. A high-humidity alert closes once the reading is 0.5 points below the limit, so hovering at the limit counts as one alert. Replayed high readings are recorded separately. Restarting the collector does not count as a sensor outage. **Alerts → Set device limits** colors cards in one browser without a key. A shared limit overrides a device limit. A saved shared timeout overrides the display timeout.
- Open **Sensors → Technical details** to see hardware ID, probe serial, sample interval, firmware, uptime, sequence and reported queue depth and drops where supported. A sensor fault stays visible until a good report. Duplicate names require separate firmware names.
- Use [automatic calibration](#calibrate-against-multiple-probes) on the project tab or **Alerts & calibration → Calibration** for manual offsets. Check the raw readings and review alert limits after updating an offset.
- **Alerts & calibration → Archive sensor** hides a card and pauses new alerts. **Settings → Backup, storage & archives** can hide a non-default project, restore items, check free space, forget the operator key or download the database. Archiving keeps all raw records and incoming logging. Finish a run before moving or hiding its probes.

### Alerts on your phone

The collector can send a message when a problem starts and another when it clears. This works with [ntfy](https://ntfy.sh), a self-hosted ntfy server, or a Discord webhook. It is off until you add the address yourself.

1. For ntfy, install its app and subscribe to a topic with a long, random name. Anyone who knows the name can read the messages. For Discord, create a webhook in the channel's settings and copy its URL.
2. Add one line to `sensor.env`, without quotes. A protected ntfy topic also needs `NOTIFY_TOKEN=`.

       NOTIFY_URL=https://ntfy.sh/your-long-random-topic

3. Recreate the container so that it reads the new line. Your recordings stay in `data/`.

       cd /mnt/user/appdata/TheDesertTabby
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
- Compare sensors side by side over a stable period with probes co-located. Select one or more references. [Review and apply the offsets](#calibrate-against-multiple-probes) only after confirming the probes shared the same air.
- Use **Log event** for notes. Set **When** to record something that already happened. **Edit** beside a note corrects or deletes it.
- To follow desiccant informally, use Log event → Sieves added, then Sieves removed. Weigh the same basket with the same tare. Each removal is paired with the most recent unmatched addition in the visible window. The tool reports mass change and elapsed time, without predicting exhaustion.
- Choose Print or save as PDF to generate a report for the selected project, interval and metric using your browser's print dialog. Check the selected sensors and reference first. Use **Everything (ZIP)** for a ZIP of original and calibrated samples, notes, faults, episodes and overlapping runs. The ZIP uses UTC epoch seconds. CSV and event JSON also download separately.

## 4. Run a test

Set the range to 1 hour, select RH and check both Room and BoxTurtle. Use Log event to mark door closure. Compare absolute humidity during heating as well as RH. Absolute humidity is an indoor approximation, affected by air exchange and temperature. It cannot directly measure filament moisture. Export CSV before changing setups.

### How to read the dashboard

- The default interval for newly built firmware is two seconds. Use one second for short, fast tests, five or ten seconds for lighter logging. Changing this setting requires a new firmware download and flash. It sets a target. Network calls, actual sensor response and airflow can add delay.
- Cards follow the latest data while the graph is paused. Server-sent events push changes. The viewer falls back to one-second polling on stream loss and resynchronizes after reconnect. A failed board stays flagged. A lost server connection flags stale cards. Dew point uses an indoor approximation and is undefined at zero RH.
- Choose 15 minutes or one hour for individual points. Longer windows use weighted interval means and min–max shading. Short gaps can be hidden in a bin. Hover, tap or use arrow keys for sample times. The live plot periodically reconciles with SQLite. Use the CSV for exact analysis. Both endpoints are included. Deduplicate adjacent downloads by sample ID within this database.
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
