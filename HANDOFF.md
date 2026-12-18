# The Desert Tabby 2.1 — engineering and operations handoff

## Start here

The system tracks humidity and temperature in multiple enclosures. The original application is monitoring a BoxTurtle filament enclosure against room air, with separate tabs for other projects such as a wine fridge. Each D1 mini controls one wired SHT41. A local server collects samples even when every browser is closed.

This repository starts with the 2.1 dashboard and the 2.0-compatible firmware and server protocol. The dashboard, test suite and packaged downloads are ready for a bench trial. A real D1 mini, sensor, LAN broadcast and Unraid installation still need field validation. Start with one board, confirm its data path, then bring up the other probes.

- [Installation, wiring, upgrades and operator guide](README.md)
- [Standalone demo](The-Desert-Tabby-2.1-Demo.html) — download and open locally. All discovery and readings here are simulated.
- [Original installation package](downloads/The-Desert-Tabby-2.1.zip) — extract on a PC and follow the included guide.

## What changed across releases

| Version | Behavior to preserve |
| --- | --- |
| 1.0 | One sensor per board, ten-second reporting, local collection, SQLite, graphs and raw CSV. |
| 1.1 | Separate live and history requests, historical navigation, interval extrema, event notes, browser-local RH limits and offline demo. |
| 2.0 | Project tabs, assignments, discovery, fault reporting, sensor comparison, desiccant events and printable reports. |
| 2.1 | The Desert Tabby branding, embedded cat badge, desert palette, revised mobile controls and export names. |

**Compatibility matters.** The `TURTLELOG/2` discovery prefix, `TurtleNode` sketch folder, earlier browser storage keys and original installation paths are intentional. Renaming them without a migration would disconnect older devices, break the sketch layout or reset browser preferences. Upgrading a running 2.0 system only requires replacing the dashboard and restarting the existing container. No reflash is needed for that upgrade.

## Repository map

| Path | Responsibility |
| --- | --- |
| [server.py](server.py) | Standard-library HTTP service, request validation, discovery client, database setup, aggregation and CSV streaming. |
| [index.html](index.html) | Live dashboard with embedded styles, JavaScript, WebP badge, canvas plots and a simulated mode. Served from memory. Restart after edits. |
| [TurtleNode/TurtleNode.ino](TurtleNode/TurtleNode.ino) | Arduino sketch. Reads the SHT4x, checks CRCs, reports board health and answers discovery queries. |
| [TurtleNode/settings.h.example](TurtleNode/settings.h.example) | Copy to `TurtleNode/settings.h` in a checkout. Set a unique ID, Wi-Fi credentials, full sample URL and shared key locally. |
| [install.sh](install.sh) | Creates or reuses the key and data directory. Launches the Docker container on the host network. |
| [test.py](test.py) | Isolated HTTP, SQLite, simulated discovery and optional Chromium tests. |
| [test_migration.py](test_migration.py) | Builds a temporary 1.1 database, upgrades it and checks ownership and history again after a module reload. |
| [.gitignore](.gitignore) | Excludes private settings, recordings, database sidecars, keys, bytecode and firmware build products. |

The installation ZIP contains the original placeholder `settings.h`. The source tree deliberately tracks only the example header. The original ZIP retains its release README. Use the repository README for changes specific to a Git checkout.

## How a reading reaches the chart

1. The ESP8266 uses GPIO4 (D2) for SDA and GPIO5 (D1) for SCL. Its SHT41 is powered at 3.3 V and addressed at `0x44`. The board reads the serial with `0x89` and a high-precision measurement with `0xFD`. Each returned word has a CRC using polynomial `0x31` and initial value `0xFF`.
2. Each loop targets ten seconds. The firmware converts the sensor words to Celsius and percent RH, clamps RH to 0–100 and posts JSON to the configured server. A failed measurement sends board status with `ok=false`. No substitute zero humidity reading should enter the database.
3. The server authenticates the POST, validates values, computes absolute humidity, timestamps receipt and resolves the active project when saving. Time is whole Unix seconds. A long Wi-Fi outage leaves a gap because nodes have no store-and-forward queue.
4. The browser polls current state separately from the selected historical range. Cards continue to show current state while the graph is paused. Project owners determine which cards appear. Stored sample ownership determines which history and CSV data appear.

### Three identifiers with different jobs

| Identifier | Meaning | When it changes |
| --- | --- | --- |
| `nodeName` / JSON `id` | Logical stream, case-sensitive, 1–32 ASCII letters, digits, underscores or dashes, starting with a letter or digit | Changing firmware settings starts a different stream. Reusing an old name continues its history. |
| `board` | ESP chip ID as eight uppercase hexadecimal digits | Replacing the controller can change it. Duplicate reporting IDs are checked against this value. |
| `serial` | SHT4x serial as eight uppercase hexadecimal digits | Replacing the probe changes it. All zeros indicates an unavailable serial in the current UI. |

The board table stores the latest hardware metadata. The samples table does not record a hardware serial per measurement. When replacing a board or probe, log the old and new identifiers as an event if historical traceability matters.

## Running and testing a checkout

Work from the repository root. Use Python 3.10 or later. The live server has no pip dependencies. These commands start a temporary development instance with a random key and a disposable database. The HTTP listener binds all interfaces, so run it on a trusted network.

```bash
export SENSOR_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
export DB="$(mktemp -d)/readings.db"
python3 server.py
```

Visit `http://127.0.0.1:8787/` for the development server or `http://127.0.0.1:8787/?demo=1` for simulated operation. Opening `index.html` as a local file also selects demo mode. To use a physical board, configure its endpoint with the server's LAN IP and the same key. The device cannot reach the host through the host's loopback address.

Run these checks from a second shell. They use temporary data and an ephemeral loopback port.

```bash
bash -n install.sh
python3 test_migration.py
python3 test.py
```

For full browser checks in a disposable development environment with Playwright available, run the following.

```bash
python3 -m playwright install chromium
BROWSER_TEST=1 python3 test.py
```

If Chromium is already installed, set `CHROME` to its absolute executable path. The tests launch the browser with sandboxing disabled. Use them only with trusted local fixtures in an isolated environment. A chart test checks pixels of the first series. When changing that color, update the expected RGB and verify that hiding the series removes those pixels.

For the firmware, install the ESP8266 Community core 3.1.2 as described in the README. In a fresh checkout, prepare the header once. The example configuration is enough for a compile check.

```bash
test -f TurtleNode/settings.h || cp TurtleNode/settings.h.example TurtleNode/settings.h
arduino-cli compile --fqbn esp8266:esp8266:d1_mini TurtleNode
```

## HTTP contract

The default port is TCP 8787. GETs are unauthenticated. POSTs require the shared `X-Key` header and a JSON object. Use a trusted private LAN. HTTP transmits the key in cleartext. Do not publish the live instance on an internet-facing port. The standalone demo can be shared without sharing the live database.

| Method and path | Payload or result |
| --- | --- |
| `GET /` | The embedded dashboard loaded at server startup. |
| `GET /live` | Server time, latest readings, project names, owners, configuration revision, recently reporting boards and the project of each last reading. |
| `GET /data` | Time window, bucket size, per-node graph rows, raw first and last samples, and event notes. |
| `GET /log.csv` | Raw readings for all nodes recorded in the project and time window, including series hidden in the UI. UTC timestamps. |
| `POST /sample` | Valid reading or health-only report. Legacy payloads without board metadata remain accepted for valid readings. |
| `POST /event` | A project ID and note with 1–140 trimmed characters. Timestamp supplied by server. |
| `POST /projects` | Action `create`, `rename` or `move`, with the latest revision. Returns the affected project and updated configuration. |
| `POST /discover` | Send an empty JSON object. Returns discovered devices, recent reports and a warning if broadcast is unavailable. |

The history and CSV endpoints accept `project` (default 1), `seconds` (900, 3600, 21600, 43200, 86400, 604800 or 2592000) and optional `end` (Unix time no later than the server clock). Both boundaries are inclusive. Deduplicate by node and UTC second if combining adjacent exports.

Example valid reading with fictitious IDs

```json
{"id":"UpperTray","t":21.4,"h":17.2,"signal":-57,"board":"0012ABCD","serial":"ABC01234","ok":true}
```

Example project creation using a sample revision. Read the current revision from `/live` before submitting.

```json
{"action":"create","name":"Cabinet","sensors":["UpperTray"],"revision":1}
```

Project writes run in an immediate transaction. A stale revision returns 409. Reload before retrying so changes from another browser are preserved. Request size limits are 32 KiB for project changes and 1 KiB for the other POSTs.

### Time series format

The live node value is `[timestamp, temp_C, RH_percent, AH_g_m3, RSSI_dBm]`. A history row uses the positions below. Keep server and dashboard changes synchronized.

| Array indices | Values |
| --- | --- |
| 0 | Last sample timestamp in bucket |
| 1–3 | Mean temperature, RH and absolute humidity |
| 4–5 | First sample timestamp and sample count |
| 6–7 | Temperature minimum and maximum |
| 8–9 | RH minimum and maximum |
| 10–11 | Absolute humidity minimum and maximum |

The two shortest views group at one-second resolution. Longer ranges use the selected duration divided by 720. Summary means are weighted by sample count. The first and last raw readings provide the change. Gaps contained inside one bucket may be invisible. Check the raw CSV for short transients. Absolute humidity and dew point use indoor approximations. Neither establishes how much water is in a filament spool.

## Data integrity and migrations

SQLite runs in WAL mode. The default local file is `readings.db`. Docker sets `DB=/data/readings.db` and mounts the installation's data directory there.

| Table | Operational rule |
| --- | --- |
| `samples` | Primary key is node ID and second. Same-project retries within that second can update the row. A cross-project collision returns 409. |
| `events` | Notes are project-scoped. The interface records assignment changes and manual notes. |
| `projects` | Project 1 is the original default, initially titled BoxTurtle. Renaming does not change its ID. |
| `owners` | Current assignments and reservations. Missing names default to project 1. |
| `revision` | Single counter for optimistic concurrency on project changes. |
| `boards` | Latest metadata per controller. Recent check-ins are visible for 45 seconds. |

Moving a sensor changes future writes. Never rewrite the prior project's samples to follow the new owner. Before an unassigned board reports for the first time, reserve its exact name to place the first reading in the intended project. Pre-project databases acquire a default project column on samples and events during startup. Test migrations on a copy, and preserve a complete pre-upgrade backup.

## Discovery and fault handling

The server sends a short IPv4 broadcast query on UDP 8788 with a random token for about 3.2 seconds. Each compatible controller answers the requester on the local subnet. Responses must match the active token and expected field formats. The token correlates replies and provides no proof of identity. A response is a discovery hint only. Search also includes authenticated check-ins from the previous 45 seconds.

A reservation cannot set a board's Wi-Fi, key or server address. A LAN-only device may be reporting elsewhere. Check the board ID using the serial monitor at 115200 baud. Same-subnet discovery may fail with guest isolation, multiple server interfaces, separate VLANs or Docker bridge mode. HTTP collection can still work independently.

| Symptom | Check first |
| --- | --- |
| Dashboard shows simulated data | Open the Unraid URL without the demo query. The downloaded HTML file always simulates readings. |
| HTTP 200 but no sample | Check the serial JSON for `ok=false`. Verify power, SDA/SCL, pull-ups and address 0x44. |
| HTTP 400 or 403 | Check the node ID, value ranges, metadata format, then compare the local key with sensor.env privately. |
| HTTP 409 during reporting | Check for duplicate node names on two boards. Rename one, allow 45 seconds for stale metadata to expire, and retry. A move within one second can also cause a collision. |
| HTTP 422, 429 or 503 | Respectively check for a duplicate project title, an active discovery request, or a database/storage error. |
| Cards move but old points remain | Expected. Current ownership and historical ownership are separate. |
| Edits to HTML have no effect | Verify the mounted file, restart the server and hard-refresh. Recreate the container if its file mounts still point at old files. |
| High RH warning appears on one screen | Limits and display preferences are browser-local. There is no background notification service. |

## Unraid operations

The installer starts `the-desert-tabby` with host networking and a restart policy of `unless-stopped`. It mounts the application files read-only, mounts the data directory read-write, and generates a private key in `sensor.env` on first install. It expects Docker, OpenSSL, a free TCP port 8787 and internet access for the initial Python image pull. Do not run it a second time against a container with the same name. A legacy installation that only swapped HTML still uses its original container name and host directory.

**Backup.** Stop collection, copy the complete installation directory to a private backup location, including the database directory, WAL sidecars, installer key and deployed source, then restart the container. Back up customized firmware settings separately from the PC. Keep these backups outside Git. Periodically verify a restored copy using a separate development instance. Use `PRAGMA integrity_check` on the copy and compare project counts and a known CSV window.

**Restore.** Stop the running container, retain the current directory as a fallback and restore the matching application and data backup. Check that sensor.env still matches the boards. Recreate the container from the restored directory if file mounts or schema versions changed. Confirm the live view, sample and event counts, and fresh writes from one probe before introducing the rest. Downgrading across schema changes requires the matching pre-migration database.

**Capacity.** Ten-second reports generate about 3.15 million rows per board per year. No automatic purge or archive exists. Monitor the database and disk space before scaling up. The installer limits Docker log sizes independently of measurement storage. Device downtime, host restarts and network outages leave measurement gaps.

## Verification and outstanding work

Checks performed during 2.1 development and repository preparation

- The ESP8266 sketch compiled against the D1 mini target during 2.0 development. The packaged sketch and settings template are unchanged in 2.1.
- The installer passed a shell syntax check. The HTTP, database, migration and headless Chromium tests passed against a clean extraction. Those tests use simulated readings and a loopback discovery responder.
- Desktop and narrow mobile layouts were inspected. Browser checks cover chart pixels, series visibility, time ranges, data downloads, settings, event creation, project switching, assignments and demo discovery.
- The standalone demo matches the supplied 2.1 HTML. Its badge is embedded. It requires no external image server.

### First hardware acceptance run

1. Install on a trusted LAN with a stable host address. Check the server clock and confirm the live dashboard starts empty. Verify the printed key stays private.
2. Connect one SHT41 to one D1 mini and flash a unique name. Keep controller heat away from the sensor. Confirm at least ten valid HTTP 200 reports with increasing timestamps and plausible readings.
3. Run Find devices and compare the board ID and serial with the serial monitor. Record whether the result is broadcast, check-in or both. Verify an ordinary HTTP check-in when broadcast is unavailable.
4. Disconnect power before changing wiring. Boot once without the sensor and confirm the diagnostic state with no false 0% reading. Restore the sensor, then verify recovery. Test a Wi-Fi interruption and the offline indicator.
5. Add a second board. Co-locate probes for a stable interval before interpreting offsets. Log a door opening, then move one board between tabs and verify old and new CSV windows independently.
6. Restart the container, check historical data and event retention, and confirm live readings resume. Test restoring a backup separately. Record firmware/core version, observed reporting cadence and any gaps without publishing credentials or network identifiers.

### Experiment interpretation

For a humidity recovery test, record a room reference and the enclosure under comparable temperatures. Log the time of door closure, heater changes, desiccant addition and removal. Compare both RH and absolute humidity over the same interval. The moisture trend is net absolute-humidity change per elapsed hour with a ten-minute minimum. It cannot separate air exchange, surface moisture, temperature effects and active drying.

The comparison tool averages paired time-bin differences using reference minus sensor. It requires at least five paired bins. It suggests relative offsets only. The original readings remain unchanged. Co-locate sensors before applying any interpretation. The desiccant tool pairs a removal with the most recent unmatched addition inside the selected window. Use one batch at a time, the same container and the same tare. A measured mass gain alone does not establish remaining drying capacity.

### Suggested next work in priority order

1. Complete the physical acceptance run. Record results before changing the firmware, discovery transport or sampling rate.
2. Add a private backup and restore workflow with schema checks and a storage health indicator. Exercise recovery with multi-project fixtures.
3. Add opt-in, time-versioned calibration linked to probe serials, preserving raw CSV values and making adjusted views explicit. Track serial changes historically first.
4. Add structured experiment and batch identifiers if parallel desiccant trials are needed. Preserve the existing text-event format for import and rollback.
5. Evaluate longer-term aggregation, offline buffering and remote alerts only after measuring the relevant gaps. Backfill requires stable device timestamps and a plan for ownership across project moves.

## Release checklist

- Treat index.html as the working dashboard. The separately named demo forces simulation and omits the exit-to-live link. Regenerate and test both when releasing a new UI.
- Run the test commands above. Check first boot, a populated older database and a second restart. Confirm failed sensor reports cannot appear as measurements.
- Assemble a new versioned archive from an explicit allowlist of source files. Populate its settings.h from settings.h.example. Never archive an operator's working directory, local environment, generated binaries or private logs.
- Verify that the demo opens without network access, that the archive extracts into one directory and that the README download links point at the intended version. Preserve original versioned artifacts.

### Original distribution checksums

| File | SHA-256 |
| --- | --- |
| The-Desert-Tabby-2.1.zip | `dc57b6a94712d782a49e456106412f43cd3e5bdbd053169a97515e746e3c242b` |
| The-Desert-Tabby-2.1-Demo.html | `84446c20f524f5b07531bb82f10475b51b23eb4c51dddce6e86aa5bf0be234c0` |
