# The Desert Tabby 2.10.0 · engineering and operations handoff

## Start here

The system tracks humidity and temperature in multiple enclosures. The original application is monitoring a BoxTurtle filament enclosure against room air, with separate tabs for other projects such as a wine fridge. Each direct probe uses 0x44. A WROOM-32 or Pico W can also select up to eight independent 0x44 probes through one TCA9548A. A local server collects samples even when every browser is closed.

Use the top-level files on main for the complete service. Upgrade the collector before changing the bridge or flashing boards. This implementation has been compiled and exercised against synthetic readings in local browsers. Physical boards, deployed Unraid and a long hardware soak remain open verification tasks.

- [Installation, wiring, upgrades and operator guide](README.md)
- [Firmware matrix, flashing, USB bridge and reproduction guide](FIRMWARE.md)

## What changed across releases

| Version | Behavior to preserve |
| --- | --- |
| 1.0 | One sensor per board, ten-second reporting, local collection, SQLite, graphs and raw CSV. |
| 1.1 | Separate live and history requests, historical navigation, interval extrema, event notes, browser-local RH limits and offline demo. |
| 2.0 | Project tabs, assignments, discovery, fault reporting, sensor comparison, desiccant events and printable reports. |
| 2.1 | The Desert Tabby branding, embedded cat badge, desert palette, revised mobile controls and export names. |
| 2.2 | Local firmware builder, twelve profiles, SHT41 and SHT45 labels, USB bridge and offline builder. |
| 2.3 | Independent sample identity, persistent fault status, server-sent events and fallback polling. |
| 2.4 | Selectable acquisition cadence, RAM replay, USB spool and indexed SQLite summaries. |
| 2.5 | Provisioning from reservations, separate keys, persistent alerts, diagnostics, reversible archives and backup tooling. |
| 2.6 | Paired enclosure comparisons, named runs, mass tracking, door recovery and serial-specific adjustment previews. |
| 2.7 | Status line, card trends, editable notes, phone notifications, themes, °F display, address routing and the fixes below. |
| 2.8 | WROOM-32 TCA9548A profile, independent channel histories and mixed-model wine fridge preset. |
| 2.9 | Automatic eight-port scans, serial-based identity, editable display names and application updates. |
| 2.9.1 | Pico W TCA9548A discovery, shield wiring and controller-aware firmware rebuilds. |
| 2.10.0 | Multiple equal-weight references, atomic profile updates, calibrated history and dual exports. |

## 2.10.0 Calibration

- Read [the operator walkthrough](README.md#calibrate-against-multiple-probes). A window is pinned when a comparison is fetched. Refresh to include new readings. The mean uses the intersection of all reference time slots. A target can use only its own subset of that intersection. Each slot weighs all reference means equally, regardless of sample count.
- `GET /comparison` takes the same project, seconds and end as History plus repeated `sensor` and `ref` keys. `POST /control` with `op=calibrate` takes the returned `preview`, the project, target IDs, axes (`t`, `h` or `th`) and optional note. The writer recomputes the preview, validates serials, current ownership and matching intervals, then saves the selected profiles and audit entry atomically. It refuses stale previews. The dashboard performs this once on operator confirmation. It never rebalances sensors automatically after separation.
- The schema stays at 29 with an additive `calibrations` table and profile lookup index. Keep `samples` and `bins` raw. `storage.correct` adjusts temperature and RH once per sample and derives absolute humidity before aggregating. The bounded in-process cache uses the database, project, sensor, profile versions and raw bucket boundaries and counts. Append-only replay changes a count. Profile edits invalidate the cached results. The first long calibrated query after a restart can take longer.
- Run `BROWSER_TEST=1 python3 test_calibration.py` along with the regression suite. This tests differing rates, a missing reference, serial replacement, frozen windows, raw data retention, CSV and ZIP, replay, alerts, runs, and a humidity-only application on desktop and mobile layouts.

## 2.9.1 Pico W

- See [Pico W setup](FIRMWARE.md#pico-w-with-keyestudio-ks3017). Build `picow` for RP2040 with Arduino-Pico 5.5.0. GP20/GP21 go to I²C0 for automatic scans. Direct mode retains GP4/GP5. The Pico 2 W is a separate target.
- The Pico W includes `controller: "picow"` on each channel. The logger stores it in the scan details and assumes `esp32` when absent. The 2.9.0 collector accepts both payloads but its Build firmware shortcut assumes an ESP32.
- After sketch changes run `python3 build_images.py --target picow`. For distribution, use a clean toolchain path or map its prefix with `-ffile-prefix-map` on C and C++ compilation. Rebuild the cached core too. Check the UF2 payload for local paths in diagnostic strings before publishing. After changing `Pico-W-wiring.svg` or templates run `python3 make_offline.py` to embed the diagram, then `python3 updates.py manifest`. The live builder serves the diagram inside `index.html`.
- Run the served and standalone browser checks with `TEST_EXPORT` set to a temporary directory. Pass the resulting `mux.profile` and `picow.profile` paths to `test_mux.py` via `TEST_MUX_PROFILE` and `TEST_PICOW_PROFILE`. The sketch tests simulate the bus. Check power, Wi-Fi, discovery and actual probe reads on a physical shield before unattended use.

## 2.9.0 discovery and updates

- The [firmware guide](FIRMWARE.md#tca9548a-on-esp32-devkit-v1) covers the 512-byte `TABBYA1` profile for the original ESP32. The 2.9.0 release rebuilt only `firmware/esp32.json`. Direct profiles still use the 2.6 template format.
- `POST /sample` carries a switch address in `mux`, a switch fault bitmask in `errors` and exactly eight ordered `channels` sharing chip, boot and sequence. An all-zero serial with `ok=false` marks an unidentified port. Skip it while still draining prior frames. The acknowledgement mask is 255 after a complete commit. Old fixed-channel posts stay separate.
- A physical port owns its RAM queue. Each queued frame carries the serial at capture. Store a stable stream ID `SHT-XXXXXXXX` and board key `chip-serial` with the original boot and sequence. Replayed samples, calibration, alerts, project ownership and reports use this ID. Never look up a past frame using the current port occupant. An unplugged probe stays in history. API snapshots include the latest port map, missing flags and display names.
- Schema 29 adds `muxes` (last scan by chip) and `identities` (label and optional model by stable ID). The operator action `identify` edits these settings and may move the probe to a project in the same transaction. It does not rewrite history. Names from fixed-channel 2.8 boards do not automatically migrate to a serial ID.
- The read-only bootstrap runs `updates.py launch`. A check uses the public GitHub main ref and reads a versioned manifest from that commit. Installation checks the ref again, extracts only known app files from the pinned ZIP, verifies SHA-256 values, tests a disposable database and snapshots the live database. The launcher consumes `pending` once and promotes the trial to `current` after binding HTTP. A failed trial leaves the previous selection. The launcher also checks downloaded files against the saved manifest before selecting them again. See [operator recovery](README.md#recovery).
- To publish a compatible update, bump the numeric version in server.py, dashboard footer and docs. Generate any changed templates, run `python3 make_offline.py`, then `python3 updates.py manifest` and commit `release.json` with the matching files. A new installer, incompatible schema or different file list needs a manual upgrade and a new manifest format. GitHub main is the trusted source. Checksums protect against mixed files, not a compromised source repository. Do not include secrets or recordings.
- Run `python3 test_29.py`, `python3 test_updates.py`, `python3 test_mux.py` and `BROWSER_TEST=1 python3 test_29.py` in addition to the existing checks. Verify on real Unraid and hardware before relying on a long experiment.

## 2.7.0 reliability and interface pass

Every Python module, the bridge, the dashboard, both firmware sources and the installer were read line by line. The firmware sources, board templates and database schema did not change. A 2.6 database opens as is, and 2.6.1 can still open it afterwards. `notify.py` is a new module, so the container must be recreated to mount it.

**Faults fixed.** test_27.py checks each one, except the bridge key check and its SQLite error message.

| Fault in 2.6.1 | Now |
| --- | --- |
| A reading hovering at its limit opened and closed an alert on every crossing. | `storage.humid` closes at 0.5 points below the limit, or 10% of a limit under 5. |
| Restarting the collector raised Offline for every sensor within three seconds. | `watchdog` measures silence from the later of last contact and collector start. |
| Replacing the cards between press and release swallowed the click. | `cards()` waits until the pointer is up. |
| An HTTP error on `/stream` left the page on one-second polling until reload. | A closed EventSource is replaced after five seconds. |
| Older saved settings without a `rate` produced a zero-delay request loop. | Missing or mistyped settings fall back to defaults. |
| Lifting a finger cleared the chart readout on phones. | Touch keeps it until a tap elsewhere. |
| A database error during a CSV download appended an HTML page to the file. | The connection closes instead. Known sizes send Content-Length. |
| A full temporary disk during ZIP export dropped the connection without an answer. | 503 with a reason. |
| The bridge's delivery thread could end on a damaged entry or a bad key, and its reader could end on a SQLite error. | The damaged entry alone is skipped, the key is checked at start, and queue errors are reported. |
| `docker stop` waited ten seconds and killed the process. | SIGTERM finishes the current write and exits. |
| Malformed `aid`, `cid` or `rid` returned 503. | 400. |

**Contract changes, all additive for boards.**

- Refusals are JSON `{"error": "…"}` with the same status codes. The dashboard shows that text. Raise `lab.Conflict`, `lab.NameTaken` or `storage.check(value, message)` with wording an operator can act on.
- `server.change` raises instead of returning a status number.
- `/live` adds `hourAgo`, the ten-minute mean of temperature, RH and absolute humidity from about an hour earlier, read by primary key from `bins`. It is absent when that slot is empty.
- `/data` adds `eventIds`, parallel to `events`.
- `/event` accepts an optional past `ts`. `/control` adds `noteEdit`, `noteDelete` and `ackAll`. `ackAll` takes `upto`, the newest alert the operator saw.
- `/health` adds `notify` with `on`, `ok` and `at`. It never returns the destination. `POST /notify` sends one test message.
- NOTIFY_URL and NOTIFY_TOKEN come from the environment only. Accepting them over HTTP would let anyone with the operator key aim the server at any address.

**Interface structure.** `condition(n)` is the single source of a sensor's state for cards, tab dots and the status line. `accept(state)` handles both the stream and polling. `send(path, body)` is the only function that posts and owns the operator key. Colors live in CSS variables that the canvas also reads. Values stay in °C until `shown()` or `temp()` draws them. The view is in the address as `#project-1`, `#sensors` or `#firmware`.

**Not tested.** A real Unraid container, physical boards, a real phone, and delivery through the public ntfy or Discord services. Notifications were tested against a local stand-in server, and the installer against a stand-in docker command.

**After editing pico_bridge.py** run `python3 make_offline.py`. It refreshes the copy inside index.html as well as the offline page. test_27.py fails if they differ or if the version numbers disagree.

## 2.6.1 continuity checks and USB recovery

The server, dashboard, installer and USB bridge changed. The compiled templates remain at 2.6. Mount fieldcheck.py alongside the existing modules. The additive checks table and fault index are created at startup. The 2.6 schema and backup reader remain compatible.

**Sensor check** is independent of experiments. The collector records the project, selected node intervals, start and deadline. A stop request records the actual end. Expiration follows collector time, including time when the server was down. Active checks protect selected sensors against reassignment and archiving, with no background sampling changes. An open check survives restart. Summary calculations run only when requested.

- POST /control accepts `checkStart` with project, duration (900, 3600, 21600 or 86400 seconds) and a sensors object mapping up to 32 names to expected periods (1, 2, 5 or 10 seconds). The reply includes cid. Use `checkStop` with project and cid to stop early.
- GET /checks?project=1 returns the latest report and 50 recent check headers. Add &cid= for a particular ID. The client exports that exact snapshot. Raw data stays in SQLite and the regular window export.
- The window includes the start and excludes the end. Nominal counts round elapsed seconds divided by target interval. Gaps use valid measurements and both edges. Missing sequences use the span within each board and boot minus distinct readings and faults. New boot IDs on one board indicate observed restarts. Legacy frames without identities cannot establish continuity. Multiple independent sequence-1 frames alone are ambiguous because the older USB bridge synthesizes identities.
- Review flags include no readings, faults, missing sequences, restarts, multiple chip IDs, probe changes, gaps above 2.5 times the expected period, incomplete metadata and deviations over 1% with one frame of tolerance. These are diagnostic thresholds. They do not guarantee uninterrupted capture or calibration. Delay counts require estimated age at least one period. Replays may revise a completed report. Never treat the interval as a sensor response measurement.
- The bridge prioritizes frames younger than 12 seconds, batching up to six older entries with matching node, board, boot and sensor type. It alternates with oldest-first service, retains data after transport failures and isolates rejected records. The forwarding URL and key stay under host control.

**Verification** · An accelerated four-node day exercised the ingestion and summary code with 172,800 simulated inputs. A separate fixture introduced resets, faults, missing sequences, changed serials, silence and delayed delivery. A Linux pseudo-terminal drove the actual bridge process through HTTP 503, restart and recovery of 16 frames including one fault. The browser check covers mobile display, reload, CSV, partial stop and older results. None of these tests used physical boards.

## Repository map

| Path | Responsibility |
| --- | --- |
| [server.py](server.py) | Standard-library HTTP service, request validation, discovery client, database setup, aggregation and CSV streaming. |
| [index.html](index.html) | Live dashboard with embedded styles, JavaScript, WebP badge, canvas plots and a simulated mode. Served from memory. Restart after edits. |
| [TurtleNode/TurtleNode.ino](TurtleNode/TurtleNode.ino) | Arduino sketch. Reads the SHT4x, checks CRCs, reports board health and answers discovery queries. |
| [TurtleNode/settings.h.example](TurtleNode/settings.h.example) | Copy to `TurtleNode/settings.h` in a checkout. Set a unique ID, Wi-Fi credentials, full sample URL and SENSOR_KEY locally. |
| [idf_node](idf_node) | Native ESP-IDF implementation for C2 and C61. Both implementations share the profile layout and JSON and UDP contracts. |
| [partitions.csv](partitions.csv) | Custom ESP32 flash map for both toolchains. Keep it in version control. |
| [build_images.py](build_images.py) | Compile and validate neutral templates under firmware/. |
| [make_offline.py](make_offline.py) | Bundle the UI, demo, notices and all templates into one local page. |
| [pico_bridge.py](pico_bridge.py) | Forward serial JSON to a fixed URL with the sensor key. Run make_offline.py after edits to refresh the copy in index.html. |
| [notify.py](notify.py) | Optional ntfy or Discord messages for alert episodes. Delivery runs in its own thread. |
| [test_27.py](test_27.py) | 2.7 fault regressions, notes, notifications and interface. Set BROWSER_TEST=1 for the browser part. |
| [test_sensor.py](test_sensor.py) | Exercise the Arduino sketch on a host with simulated I²C frames. |
| [test_firmware.py](test_firmware.py) | Inspect downloads from Chromium, verify configuration, exercise bridge uploads and confirm secrets stay out of builder requests. |
| [install.sh](install.sh) | Creates or reuses the key and data directory. Launches the Docker container on the host network. |
| [test.py](test.py) | Isolated HTTP, SQLite, simulated discovery and optional Chromium tests. |
| [test_migration.py](test_migration.py) | Builds a temporary 1.1 database, upgrades it and checks ownership and history again after a module reload. |
| [.gitignore](.gitignore) | Excludes private settings, recordings, database sidecars, keys, bytecode and firmware build products. |
| [fieldcheck.py](fieldcheck.py) | Per-project check windows, continuity assessment and check history. |
| [test_fieldcheck.py](test_fieldcheck.py) | Clock-controlled tests and optional accelerated day and UI. |
| [test_usb.py](test_usb.py) | Linux pseudo-terminal or Windows byte pipe with HTTP outage recovery. |
| [storage.py](storage.py) | Transactional conversion, sample validation, deduplication, summaries and offline detection. |
| [lab.py](lab.py) | Operator actions, alert history, profiles, experiments, database backup and window ZIP. |
| [TurtleNode/telemetry.h](TurtleNode/telemetry.h) | Shared C/C++ packet encoder, interval selection and bounded retransmission queue. |
| [backup.py](backup.py) | Check an offline snapshot and optionally make a verified copy at a new path. |
| [test_26.py](test_26.py) | Data integrity, recovery, operator actions, backup, USB and UI regressions. |
| [benchmark.py](benchmark.py) | Synthetic storage and two-viewer latency workload. |

Keep telemetry.h and settings.h.example in a clean checkout. Exclude personalized settings.h. The browser builder requires no local settings header. The live server serves neutral images from a fixed allowlist. The standalone HTML contains the same templates with simulation forced on. Do not release personalized firmware.

## How a reading reaches the chart

1. For example, the ESP8266 uses GPIO4 (D2) for SDA and GPIO5 (D1) for SCL. Its SHT41 or SHT45 is powered at 3.3 V and addressed at `0x44`. The board reads the serial with `0x89` and a high-precision measurement with `0xFD`. Each returned word has a CRC using polynomial `0x31` and initial value `0xFF`.
2. The firmware requests the probe serial and a high-repeatability measurement, checking both word CRCs. Reading the serial each cycle preserves immediate swap detection. The profile's interval byte at offset 426 accepts 1, 2, 5 or 10 seconds. Unknown values use 2. An older flashed image retains its previous cadence.
3. Wi-Fi sends a fresh reading plus at most six queued frames. After a successful response the board discards the sent backlog. Failure enqueues the fresh frame, evicting the oldest if all 120 slots are full. This is RAM only. A single failed response can be retried without duplicating an accepted sample. Direct profiles use the 2.6 server contract. Automatic switch scans require 2.9.
4. The standard Pico and Pico 2 use USB. The bridge reads while a second thread alternates fresh and oldest-first delivery. The SQLite spool survives process restarts. Queue identity includes port and destination. Signal zero denotes USB.
5. The server validates and commits before publishing a state snapshot. A bounded 128-message buffer lets readers catch up. Slow or newly connected clients get a new snapshot. A six-second heartbeat carries the server clock. A stalled connection is replaced after roughly 14 seconds. Fallback polling is once per second when reachable. On reconnect the chart reloads its window.
6. The UI updates current cards and appends chart points or updates weighted bins. During a pause only cards follow the feed. History is reconciled periodically, after delayed batches and on visibility changes. Live edge bins can briefly be approximate. Use a fixed-window CSV for final counts.

### Three identifiers with different jobs

| Identifier | Meaning | When it changes |
| --- | --- | --- |
| `nodeName` / JSON `id` | Logical stream, case-sensitive, 1–32 ASCII letters, digits, underscores or dashes, starting with a letter or digit | Changing firmware settings starts a different stream. Reusing an old name continues its history. |
| `board` | Eight uppercase hexadecimal digits, plus `-0` through `-7` on the wire for a multiplexed port, normalized to `chip-serial` for automatic streams | Replacing the controller can change it. Duplicate reporting IDs are checked against this value. |
| `serial` | SHT4x serial as eight uppercase hexadecimal digits | Replacing the probe changes it. All zeros indicates an unavailable serial in the current UI. |

Direct boards use the logical name for reservations. Automatic streams use the probe serial. New raw rows store board, model, boot, sequence and serial when supplied. Migrated records keep unknown fields empty. Controller IDs and serials aid diagnostics. They are not credentials.

## Running and testing a checkout

Work from the repository root. Use Python 3.10 or later. The live server has no pip dependencies. These commands start a temporary development instance with a random key and a disposable database. This example restricts the HTTP listener to this computer.

```bash
export ADMIN_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
export HOST=127.0.0.1
export SENSOR_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
export DB="$(mktemp -d)/readings.db"
python3 server.py
```

Visit `http://127.0.0.1:8787/` for the development server or `http://127.0.0.1:8787/?demo=1` for simulated operation. Opening `index.html` as a local file also selects demo mode. To use a physical board, bind HOST to your private LAN address instead and set the matching device endpoint.

Run these checks from a second shell. They use temporary data and an ephemeral loopback port.

```bash
unset ADMIN_KEY
bash -n install.sh
python3 test_migration.py
python3 test.py
python3 test_27.py
```

For full browser checks in a disposable development environment with Playwright available, run the following.

```bash
python3 -m playwright install chromium
BROWSER_TEST=1 python3 test_29.py
python3 test_updates.py
BROWSER_TEST=1 python3 test_27.py
BROWSER_TEST=1 python3 test_26.py
BROWSER_TEST=1 python3 test_fieldcheck.py
FULL_DAY=1 python3 test_fieldcheck.py
# With pyserial installed, using a Linux PTY or Windows pipe
python3 test_usb.py
python3 test_sensor.py
python3 test_mux.py
python3 test_firmware.py
python3 make_offline.py
TEST_BUILDER_URL="file://$PWD/The-Desert-Tabby-2.10.0-Firmware.html" python3 test_firmware.py
BROWSER_TEST=1 python3 test.py
```

If Chromium is already installed, set `CHROME` to its absolute executable path. The tests launch the browser with sandboxing disabled. Use them only with trusted local fixtures in an isolated environment. A chart test checks pixels of the first series. When changing that color, update the expected RGB and verify that hiding the series removes those pixels.

Build instructions and exact toolchain versions are in [FIRMWARE.md](FIRMWARE.md). Arduino CLI builds use a temporary settings header. Native C2 and C61 targets also include the shared telemetry header. The 26 MHz C2 profile must resolve to 2 MB flash and a 26 MHz crystal.

## HTTP contract

Default TCP port 8787. Reads are visible to the private network. All POSTs require JSON and X-Key. Use SENSOR_KEY for /sample and ADMIN_KEY for other operations. When ADMIN_KEY is absent, the collector uses the existing key for backwards compatibility. The installer adds the second key and checks separation. Neither key provides encryption. Keep device HTTP inside the trusted network. Use a private authenticated TLS reverse proxy for browser access and disable response buffering on /stream.

| Method and path | Payload or result |
| --- | --- |
| `GET /` | The embedded dashboard loaded at server startup. |
| `GET /firmware/<profile>.json` | Allowlisted compressed neutral template with target ID, uncompressed length and CRC32. No settings or credentials. |
| `GET /live` | Server time, calibrated `nodes`, original `rawNodes`, applied profile IDs, project names, owners, configuration revision, last known boards and the project of each last reading. |
| `GET /data` | Calibrated graph rows, first and last samples, and event notes. Use `raw=1` for originals. |
| `GET /log.csv` | Calibrated and original readings plus profile IDs for all nodes recorded in the project and time window, including series hidden in the UI. UTC timestamps. |
| `POST /sample` | Valid reading, health-only report, or a TCA9548A channels array. Legacy payloads without board metadata remain accepted for valid readings. |
| `POST /event` | A project ID and note with 1–140 trimmed characters. Timestamp supplied by server. |
| `POST /projects` | Action `create`, `rename`, `identify` or `move`, with the latest revision. Returns the affected project and updated configuration. |
| `POST /update` | Operator-only check or install with a confirmed commit ID. |
| `POST /discover` | Send an empty JSON object. Returns discovered devices, recent reports and a warning if broadcast is unavailable. |
| GET /stream | Server-sent snapshots and clock ticks. Reconnect with a full state sync. |
| GET /health | Collector version, active release commit, key separation flag, main database file bytes and free bytes. |
| GET /lab?project=1 | Latest 12 computed run reports, recent profiles and up to 100 episodes, unread first. Add `&alerts=1` to skip run analysis. |
| GET /bundle.zip | Window CSV files and metadata. Includes overlapping runs and alerts. Requires temporary disk space. |
| POST /control | Operations `rule`, `ack`, `ackAll`, `noteEdit`, `noteDelete`, `profile`, `calibrate`, `archive`, `start`, `door`, `finish`, `checkStart`, `checkStop`. UI payloads and integration tests are executable examples. |
| POST /notify | Send an empty object. Delivers one test message to NOTIFY_URL. |
| POST /backup | Send an empty object for a checked, consistent SQLite snapshot of all projects. |

The history and CSV endpoints accept `project` (default 1), `seconds` (900, 3600, 21600, 43200, 86400, 604800 or 2592000) and optional `end` (Unix time no later than the server clock). Both boundaries are inclusive. Deduplicate by sample_id within the same database when combining adjacent exports.

Example valid reading with fictitious IDs

```json
{"id":"UpperTray","t":21.4,"h":17.2,"signal":-57,"board":"0012ABCD","serial":"ABC01234","sensor":"SHT45","ok":true}
```

Example project creation using a sample revision. Read the current revision from `/live` before submitting.

```json
{"action":"create","name":"Cabinet","sensors":["UpperTray"],"revision":1}
```

Project writes run in an immediate transaction. A stale revision returns 409. Reload before retrying so changes from another browser are preserved. Request size limits are 32 KiB for project changes, 16 KiB for channel batches and 4 KiB for the other POSTs.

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

At 15 minutes or one hour, each row corresponds to one measurement even if timestamps coincide. Longer spans group by duration divided by 720. SQLite insert triggers update 30-second and 600-second summaries in the same transaction. Queries combine complete bins with exact partial boundaries. Samples are append-only. Direct SQL updates or deletion would invalidate the summaries.

## Schema and replay

The schema is version 29. Legacy tables receive a default project column where needed. Migration replaces the former (name, whole second) key inside an immediate transaction. Existing rows keep their recorded project. The new sid is unique per database and is included in CSV. For adjacent exports, use sid to remove inclusive-endpoint duplicates. Keep original timestamps and raw data.

- New firmware supplies a per-boot 16-digit hexadecimal identifier and incrementing sequence. The tuple of board, boot and sequence identifies a transmission. Legacy payloads have no idempotency ID, so distinct submissions are retained.
- The current frame carries fw, interval, up, queued and dropped. The optional history array holds up to six entries of [sequence, age in ms, °C, RH, serial, valid]. The bridge can add age_ms. The collector estimates measurement time from receipt minus elapsed age. Server clock changes and network delay matter near assignment boundaries. Replay signal is unknown for radio frames. No network time service is required on the controller.
- The assignment timeline routes recovered frames using the estimated time of measurement. Pre-upgrade ownership begins at the migrated current owner for future replay decisions. Existing historical rows are never reassigned. Controller replacement or reuse of a name should be documented.
- Faults are separate from valid samples. Health-only messages never invent a reading. Latest board health survives a restart and the 45-second discovery window. Duplicate names are flagged while different controllers report under the same name. Give each a unique name.
- Episodes store opening, peak, closing and acknowledgement separately. A collector watchdog checks every three seconds. Replayed peaks and faults are marked separately from current state. Acknowledgement marks an event read. It does not clear a fault.
- Project 1 remains the default. Reversible archives suppress the current card or tab and new alerts. The owner and history remain. An active run prevents moving or archiving its probes.

## Analysis model

The run record binds the project, inside and optional room sensor, starting serials, target, setup, basket ID, tare, gross weights and closure timestamps. The display calculates results from the raw window on demand. Backfilled data can refine an earlier report. Reprint after queues drain. Paired comparisons use the nearest room reading within five seconds. Gaps greater than 35 seconds and changed serials are flagged. A recovery is the first qualifying inside sample following closure, bounded by the next closure or finish. There is no interpolation or sustained-stability test. See the README for mass and trend interpretation.

Each saved calibration entry retains its source, time and offsets. The latest profile per sensor and serial applies to live values, history, alert decisions and reports. Saving zeros restores the original readings. Existing alert records are historical. Treat these offsets as comparisons. They do not establish traceable accuracy.

## Discovery and fault handling

The server sends a short IPv4 broadcast query on UDP 8788 with a random token for about 3.2 seconds. Each compatible wireless controller answers the requester on the local subnet. Responses must match the active token and expected field formats. The token correlates replies and provides no proof of identity. A response is a discovery hint only. Search also includes authenticated check-ins from the previous 45 seconds, including USB bridge reports.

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
| Alert appears in only one browser | Check device limits under Alerts. Set shared limits with Set limit on a card. |
| Firmware verification failed | Use the server, page and neutral templates from the same version. |
| Replay stalled | Check credentials, duplicate IDs, queue depth and HTTP status before reflashing. |

## Operations and evidence

Follow [the upgrade and recovery steps](README.md) for any installed system. The health endpoint checks SQLite access and free space. Docker uses host networking, read-only code mounts and a persistent data directory. A full folder backup also preserves settings and the previous software. Never commit a live database, environment file or configured firmware.

For 2.9 the WROOM-32 image was recompiled. Host simulations covered lost responses, unplugged probes, port changes and backfilled readings. Windows tests exercised USB replay with a byte pipe. The release tests used a temporary database, simulated GitHub downloads, trial startup and fallback. The one-day simulation accounted for all 172,800 expected readings.

The earlier development check used Python 3.12, SQLite, Chromium, g++ and separate cross-compiler builds. All 12 board templates compiled. Browser downloads were inspected for SHT41 and SHT45 in both served and offline modes, including flash offsets, UF2 structure, profile bytes, CRC handling and fake credential isolation. The host sketch test exercised bad frames and the bounded ring across clock rollover. Browser tests also cover a failed first load, project changes, mobile layout, streaming, pause, fallback, calibration, experiments and archives. Database tests checked replay, duplicate suppression, alert persistence, independent permissions and a restored snapshot.

### Earlier benchmark results

Run `DAYS=30 python3 benchmark.py` in an isolated environment with several GiB free. The default is a one-day smoke test. The benchmark creates a disposable database. It loads four historical streams and posts 48 staggered synthetic updates to four live node names, with two viewers on raw 15-minute plots and a concurrent month query and CSV export.

| Measure | Result |
| --- | --- |
| Historical samples | 5,184,000 rows, 1,021.27 MiB |
| Month fetch with counts checked | 41–74 ms over three requests |
| During export | Month query 142 ms, full CSV 42.752 s |
| Viewer 1 | 48/48 cards and chart updates, p95 59.8 and 107.8 ms |
| Viewer 2 | 48/48 cards and chart updates, p95 65.1 and 97.1 ms |

Latency starts immediately before the localhost POST. The card observer records the DOM update. The chart observer waits two animation frames after drawing. These measurements exclude sensor response, board scheduling, Wi-Fi and actual Unraid storage. They are a local software benchmark. The final release also received small UI and validation changes after this timing run.

### Physical acceptance still required

1. Start with one D1 mini and SHT41. Record a 10-second baseline beside the room reference. Compare two-second and one-second readings under matched conditions. Swap probe positions and look for controller heat bias.
2. Check four powered boards for 24 hours at two seconds. The nominal count is 172,800 total readings. Account for actual startup times, sequence gaps, faults, resets and drops. Verify that a paused browser remains paused during reconnects.
3. Disconnect Wi-Fi briefly and verify sequence recovery. Repeat past queue capacity and check the drop counter. Test USB unplug, bridge restart, server outage and device reboot separately. A power cycle loses the Wi-Fi RAM queue. HTTP connection waits can still extend sampling.
4. Repeat with SHT45, ESP32 variants and wireless and USB Pico boards. Check physical pins, boot and crystal settings. Check real UDP broadcast, storage growth, Docker startup and private backups on Unraid.
5. Keep the four-board trial separate from a controlled seal or sieve comparison. Verify high and offline events with the browser closed. Confirm continuous raw export before relying on an experiment.

### Packaging

Run the full regression suite, rebuild the standalone page and extract a fresh archive before shipping. Verify that all 12 neutral JSON templates have version 2.6. The installer archive should use a single TheDesertTabby folder and omit the old 2.1 artifacts, private settings, caches and test databases. The main branch is the source of truth.
