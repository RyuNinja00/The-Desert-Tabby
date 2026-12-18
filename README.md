# The Desert Tabby 2.2 | Multi-project humidity monitor

Monitor temperature and relative humidity in filament dry boxes and other enclosures. Assign boards to projects, graph them together, mark experiments and export measurements. A local Python and SQLite logger collects data even with the browser closed.

**Firmware** builds a downloadable file for one SHT41 or SHT45 per board. Choose an ESP8266 D1 mini, ESP32 DevKit V1, ESP32-C2/C3/C5/C6/C61, Raspberry Pi Pico or Pico 2. The W variants report over Wi-Fi. Standard Picos require the included USB bridge. All 12 controller profiles compiled and passed browser download checks with both models. Physical board validation is pending.

| Start here | What to do |
| --- | --- |
| [Firmware guide](FIRMWARE.md) | Select the exact board, check the pin table and flash the downloaded file. |
| [Full 2.2 source and board templates](https://github.com/RyuNinja00/The-Desert-Tabby/archive/refs/heads/firmware-2.2.zip) | Extract the archive and follow the installation steps below. The versioned 2.1 artifacts in Git are historical. |
| [Developer and operator handoff](HANDOFF.md) | Architecture, storage, protocols, verification, limitations and field testing. |

## Preview before installing

Open index.html in a modern browser for simulated sensors, charts and projects. Try Sensors → Find devices → Search now, then assign DryerProbe. Use + Tab for a third project. Changes in the demo use local browser storage. Firmware downloads are real even in demo mode. For a single-file offline builder run `python3 make_offline.py` or open the supplied `The-Desert-Tabby-2.2-Firmware.html`. Live monitoring requires the running logger.

## Upgrade from The Desert Tabby 2.1 or TurtleLog 2.0

The 2.2 dashboard needs the matching server and a new read-only firmware directory mount. Existing boards continue to report using the same URL and key.

1. Identify the running container and its installation folder. A standard installation uses `the-desert-tabby` and `/mnt/user/appdata/TheDesertTabby`. Older TurtleLog installations may use `turtlelog` and `/mnt/user/appdata/TurtleLog`.
2. Stop that container. Back up the entire installation folder privately, including `data/`, `sensor.env` and any custom settings. Verify the data and key are on the host before removing a container.
3. Copy the new `server.py`, `index.html`, `install.sh` and complete `firmware/` directory into the existing folder. Keep the existing database, key and any customized headers.
4. Remove only the stopped container and recreate it from that same folder. For a standard installation use the following commands after completing steps 1–3. Substitute the old name and path if necessary.

       cd /mnt/user/appdata/TheDesertTabby
       docker rm the-desert-tabby
       bash install.sh

5. Reload the dashboard, check existing projects and confirm that a fresh sample arrives. Open Firmware and verify the selected template downloads. If needed, restore the complete stopped backup and its original container configuration.

## Upgrading from TurtleLog 1.0 or 1.1

1. Stop the container with `docker stop turtlelog`. Back up the whole TurtleLog directory, including data, sensor.env and your customized TurtleNode/settings.h.
2. Copy the new server.py, index.html, firmware directory and install.sh into /mnt/user/appdata/TurtleLog. Keep your original data folder and sensor.env. Run the following commands to recreate the stopped container with the updated mounts and network settings.

       cd /mnt/user/appdata/TurtleLog
       docker rm turtlelog
       bash install.sh

3. Reload the web address. Existing readings and events are assigned to the first project, BoxTurtle. Rename it in Settings if appropriate. To roll back, restore the complete backup including the pre-upgrade database, since 2.0 adds columns.
4. Older firmware still logs. Update the server first, then flash the new TurtleNode.ino alongside your existing settings.h on the PC to enable LAN discovery, chip IDs and sensor diagnostics. Use a unique nodeName per board. No board changes are needed when moving between tabs.

## 1. Start the logger on Unraid

Extract the installation ZIP on your PC. Copy the folder named TheDesertTabby into the appdata share so that install.sh is directly inside /mnt/user/appdata/TheDesertTabby. If using a checkout or GitHub’s source archive, copy the repository contents into that same directory. Keep a separate PC copy for Arduino. Enable Docker. Choose a stable LAN address for Unraid and make sure port 8787 is free. In the Unraid terminal run

    cd /mnt/user/appdata/TheDesertTabby
    bash install.sh

Save the printed sensor key privately. You can retrieve it with `cat sensor.env`. Open http://YOUR-UNRAID-IP:8787 on your LAN. The waiting message is normal before the first upload. First install needs internet to pull Python. No MQTT or cloud account needed.

Only use on a trusted private network. HTTP is unencrypted. The dashboard and CSV are readable by anyone who can reach this port. The shared key controls writes and active discovery. Keep the port off the public internet. Keep settings.h, flashed boards and sensor.env private.

## 2. Connect one breakout per board

For all board pinouts see [the controller table](FIRMWARE.md#choose-a-controller). Disconnect power. Follow labels on your particular 3.3 V compatible I²C breakout, regardless of pin order.

| D1 mini | SHT41 or SHT45 |
|---|---|
| 3V3 | VCC or 3V3 |
| G | GND |
| D2 (GPIO4) | SDA |
| D1 (GPIO5) | SCL |

Use short wires and a breakout with I²C pull-ups to 3.3 V. Never apply 5 V to the sensor or data pins. Keep the ESP and USB power outside the enclosure if possible. Keep the sensor away from board heat, dryer exhaust and direct contact with sieves. Seal the cable entry. Start with all probes side by side for half an hour and record differences before separating them.

## 3. Build and flash each controller

Open **Firmware** on the live dashboard. Choose the controller and sensor, enter a unique node name, then fill in any required network settings. Press **Build & download**. Follow the displayed instructions to flash the full ESP binary at address zero or copy the Pico UF2 in BOOTSEL mode. Standard Picos require the USB bridge on a connected host. See [the firmware guide](FIRMWARE.md) for commands, credentials and verification.

Keep Wi-Fi downloads private. They contain the password and sensor key. Delete them after flashing.

### Optional manual Arduino IDE workflow for a D1 mini

Copy `TurtleNode/settings.h.example` to `TurtleNode/settings.h` before opening the sketch. Keep that local file private. Manual builds report a generic SHT4x label.

1. Install Arduino IDE 2 from https://www.arduino.cc/en/software/
2. In File → Preferences add https://arduino.esp8266.com/stable/package_esp8266com_index.json to Additional Boards Manager URLs.
3. In Boards Manager install esp8266 by ESP8266 Community 3.1.2. Select LOLIN(WEMOS) D1 R2 & mini. No extra libraries.
4. Open TurtleNode/TurtleNode.ino. Edit the settings.h tab. Enter your 2.4 GHz Wi-Fi credentials, the full endpoint like http://192.168.1.50:8787/sample and the installer key. Escape double quotes and backslashes in C++ strings. Use a unique nodeName such as BoxTurtle, Room or WineFridge. Begin with a letter or digit and use only letters, digits, underscores and dashes, maximum 32 characters. Reusing a name merges histories.
5. Connect via USB data cable, select the COM port and click Upload. Open Serial Monitor at 115200 baud. HTTP 200 with a valid reading means saved. A fault report with `ok=false` can also receive HTTP 200 without adding a measurement. Repeat with a different name per board. Label each board.
6. For 403 check the key. For negative HTTP codes check IP, port, LAN isolation and firewall. For SHT4x errors check power, SDA/SCL and address 0x44. For no COM port check the data cable and USB serial driver for your board.

## Manage projects and sensors

- Use + Tab next to The Desert Tabby. Name the project, choose existing boards or reserve one by ID, review the move, then create it. You can start empty. Project tabs scroll sideways when there are many. Use the gear to rename the selected project.
- Devices have one current project. Unreserved devices first report to the original project even after you rename it. For a new installation, reserve the exact firmware nodeName before powering up a board if you want the first sample in another project.
- Press Sensors for all monitored boards, including offline and reserved boards. Type a sensor or project name, or filter by project. Click the assignment under a card to move it. Press Sensors again to return. The board appears as waiting until it submits a reading in the new project. A connector failure or power loss does not move past data.
- Changing the project affects future readings. Earlier samples, notes and exports remain in the original project. It is normal for a moved sensor to appear in that project's history after it has left the live cards. Project filters separate data, not access permissions.
- Use the same private sensor key from sensor.env for project changes, discovery and event logging. It stays in page memory until a reload. Changes on the server are shared between browsers. Settings, RH limits, and the most recently opened project are local to a browser. Changing a view setting does not change firmware sampling or retention.
- Gear settings include compact cards, live refresh interval, offline timeout, chart height and the default range. Saving settings returns the chart to the latest time. Changes to the graph metric and window are remembered when switching tabs within the open page.

## Find devices

1. Start with a board running the included firmware on the same IPv4 LAN, or a USB Pico with its bridge running. The attached SHT41 or SHT45 is a wired I²C device at 0x44. Wireless controllers answer LAN queries. USB boards appear through recent reports. A bare board, an unpowered sensor, and unrelated firmware cannot answer this protocol.
2. Open Sensors → Find devices → Search now. The server broadcasts a short discovery query to UDP port 8788 for roughly three seconds. It merges results with authenticated board reports received in the previous 45 seconds. The browser does not need to be on the board's Wi-Fi if it can access the server privately.
3. Check the board ID, IP, signal and SHT4x serial. A wiring fault still permits detection of the controller. LAN results are unauthenticated hints. Confirm the printed board ID in Serial Monitor. Assigning a result reserves the nodeName for incoming readings. It does not write Wi-Fi credentials, the server address or the sensor key onto hardware. A LAN-only result may be configured for another server.
4. A duplicate ID warning refers to two different board chips reporting the same nodeName. Give one a unique name and wait 45 seconds. Same-name reports from two current v2 chips are rejected with HTTP 409 while both remain active. If the board is missing, check guest Wi-Fi isolation, separate VLANs, host firewall and firmware. Search only reaches the local broadcast segment. Unraid with several interfaces may send broadcasts over the default route only. A configured device can still report via HTTP.
5. Firmware responds to same-subnet discovery queries with node name, board ID, sensor serial, health and signal. It never includes the password or key in UDP. Use only on a trusted LAN. The new installer uses Docker host networking for broadcasts. The UI listens on TCP 8787 on the host interfaces. Keep it off the public internet. To use bridge mode instead, replace --network host in install.sh with -p 8787:8787. Recent HTTP check-ins work this way but direct LAN discovery may not.

## Experiment tools on each tab

- Moisture trend shows first and last absolute humidity and net change per elapsed hour. Select a period of at least 10 minutes. Interpret in the context of ambient humidity, heating, door events, gaps and desiccant. This does not estimate a physical leak rate.
- Compare sensors side by side over a stable period with probes co-located. Pick one reference. The suggestions average the difference between matched time-bin means, with at least five matched bins. They do not establish absolute accuracy or modify measurements. Shorter ranges provide finer comparison.
- For one desiccant batch at a time, use Log event → Sieves added, then Sieves removed. Weigh the same basket with the same tare. Each removal is paired with the most recent unmatched addition in the visible window. The tool reports mass change and elapsed time, without predicting exhaustion.
- Choose Print / Save PDF to generate a report for the selected project, interval and metric using your browser's print dialog. Check the selected sensors and reference first. Raw CSV and event JSON downloads are separate.

## 4. Run a test

Set the range to 1 hour, select RH and check both Room and BoxTurtle. Use Log event to mark door closure. Compare absolute humidity during heating as well as RH. Absolute humidity is an indoor approximation, affected by air exchange and temperature. It cannot directly measure filament moisture. Export CSV before changing setups.

### How to read the dashboard

- Sensor cards always show the latest available measurement, even during historical playback. Sensors report about every 10 seconds. By default the viewer checks cards every 5 seconds and marks readings older than 35 seconds offline. A lost connection to the server marks cards stale. On the cards, dew point is estimated with the Magnus approximation over liquid water for indoor comparisons. It is undefined at 0% RH.
- RH limits lets you set a separate upper threshold for each sensor. A High RH badge is visible only on this browser while the page is open. Settings stay in local browser storage. No notifications are sent. You can leave the room monitor without a limit.
- Choose 15 min, 1 hour, 6 hours, 12 hours, 24 hours, 7 days or 30 days. Arrows page through earlier experiments. Latest resumes automatic scrolling. Graph refresh intervals are 5 seconds through 6 hours, 15 seconds through 24 hours and 60 seconds for longer ranges.
- Hover, tap or focus the graph and use arrow keys to inspect the nearest values. Checkboxes control both the plot and summary. At 15 min and 1 hour the plot shows raw samples. Longer views plot interval means at each interval's last measurement with a shaded min–max range. Gaps inside one interval can be hidden. The summary shows raw extrema and sample counts, the sample-weighted mean and the first-to-last change. A change of 20% to 25% RH is +5 percentage points.
- Use Log event with your installer key to mark sieve mass, heater changes, spool swaps and sealing work. Notes are shared with everyone who can see this dashboard. They are timestamped when saved, apply to the active project and return the plot to Latest. The key stays in page memory until reload. Export notes for the displayed window using the JSON button under the events. No editing or deletion through the UI.
- CSV exports every sensor that recorded in the active project, including unchecked ones, with raw readings in the displayed time window. Both endpoints are inclusive, so deduplicate by sensor and UTC time if combining adjacent windows. The server timestamps readings on arrival. Keep Unraid time synchronized. Network or server outages leave gaps with no backfill.

SQLite retains data indefinitely in data/readings.db. Allow roughly 3.15 million rows per board per year. Monitor disk space. For a backup, stop the-desert-tabby, copy the entire directory, then start it again. For troubleshooting use `docker logs --tail 30 the-desert-tabby`. To recreate the container, run `docker stop the-desert-tabby && docker rm the-desert-tabby` then rerun install.sh in the same folder. Leave data and sensor.env intact.

## Development

From this folder run python3 test.py with Python 3.10+ for isolated HTTP tests. Optional browser checks use BROWSER_TEST=1 with Playwright and Chromium installed. Set CHROME to a browser executable if needed. For local hosting set SENSOR_KEY to a long random secret and run python3 server.py. The working directory must be writable.

See the [D1 mini pinout](https://www.wemos.cc/en/latest/d1/d1_mini.html) and [firmware build and test guide](FIRMWARE.md).

Run `python3 test_migration.py` from the extracted folder to check a temporary 1.1 database upgrade and restart. The main test suite includes a simulated UDP device using only loopback.
