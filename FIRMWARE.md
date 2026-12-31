# The Desert Tabby 2.10.0 firmware guide

[Multi-reference calibration](README.md#calibrate-against-multiple-probes) is a logger feature. Probes keep transmitting their original readings. Existing installations need no firmware update for calibration.

Choose a direct SHT41 or SHT45 on any supported board, or one TCA9548A on a [Pico W](#pico-w-with-keyestudio-ks3017) or [WROOM-32](#tca9548a-on-esp32-devkit-v1). Direct probes have a firmware ID. The automatic multiplexer uses each probe’s serial number. For a dry box, try `Box-Inside` and `Room-Air` on the same project. Keep the controllers away from the sensing elements.

## Choose a controller

Pick the exact chip and board revision. Verify the pin labels, flash size, and C2 crystal against your module documentation. A board with a different pinout, unavailable pins, a different memory configuration, secure boot or flash encryption needs its own review before programming. This release targets standard development boards.

| Firmware profile | Board | SDA | SCL | Connection |
| --- | --- | --- | --- | --- |
| esp8266 | D1 mini or ESP-12F, 4 MB | D2 / GPIO4 | D1 / GPIO5 | Wi-Fi |
| esp32 | ESP32 DevKit V1, original WROOM-32, 4 MB | GPIO21 | GPIO22 | Wi-Fi |
| esp32c2_26 | ESP32-C2, 26 MHz crystal, 2 MB or larger | GPIO4 | GPIO5 | Wi-Fi |
| esp32c2 | ESP32-C2, 40 MHz crystal, 4 MB | GPIO4 | GPIO5 | Wi-Fi |
| esp32c3 | ESP32-C3, 4 MB | GPIO4 | GPIO5 | Wi-Fi |
| esp32c5 | ESP32-C5, 4 MB | GPIO4 | GPIO5 | Wi-Fi |
| esp32c6 | ESP32-C6, 4 MB | GPIO4 | GPIO5 | Wi-Fi |
| esp32c61 | ESP32-C61, 4 MB | GPIO4 | GPIO5 | Wi-Fi |
| picow | Raspberry Pi Pico W / WH, direct | GP4, pin 6 | GP5, pin 7 | Wi-Fi |
| picow | Raspberry Pi Pico W / WH, automatic TCA9548A | GP20, pin 26 | GP21, pin 27 | Wi-Fi |
| pico2w | Raspberry Pi Pico 2 W | GP4, pin 6 | GP5, pin 7 | Wi-Fi |
| pico | Raspberry Pi Pico / H | GP4, pin 6 | GP5, pin 7 | USB bridge |
| pico2 | Raspberry Pi Pico 2 | GP4, pin 6 | GP5, pin 7 | USB bridge |

Power down before wiring. Connect a compatible breakout's supply to 3V3, ground to GND, then connect SDA and SCL from the table. Check for I²C pull-ups to 3.3 V. Use the pin labels on the breakout. Keep leads short. The selected models use the SHT4x commands at address `0x44`. The model in Sensors is the selection you made in Firmware. It is not auto-detected. Do not connect multiple 0x44 probes directly to the same bus.

## Pico W with Keyestudio KS3017

Use an original RP2040 **Pico W with headers** or **Pico WH**, the [KS3017 shield](https://docs.keyestudio.com/projects/KS3017/en/latest/docs/KS3017.html), one TCA9548A and one to eight 3.3 V SHT41 or SHT45 breakouts at `0x44`. Compare the printed labels to the [shield schematic](https://docs.keyestudio.com/projects/KS3017/en/latest/_images/1.png) and [Pico W pinout](https://datasheets.raspberrypi.com/picow/PicoW-A4-Pinout.pdf) before applying power. Stop if labels differ.

[Open the full-size six-probe wiring diagram](Pico-W-wiring.svg)

![Keyestudio I2C0 to TCA9548A with six SHT4x probes on a shared 3.3 V rail](Pico-W-wiring.svg)

1. With USB unplugged, seat the Pico W in both rows of the shield. USB faces the barrel jack end. Power only through Pico USB for this setup. Leave the DC jack, 5 V outputs and any suspect power distribution board disconnected.
2. Use the shield’s **I²C0** header. Connect **GP20 → SDA**, **GP21 → SCL**, **3V3 → VIN/VCC**, **GND → GND** on the switch input. A0, A1 and A2 low select `0x70`. Match your breakout's jumpers and keep RESET high. Check for 3.3 V pull-ups on the input and each populated branch.
3. Open **Firmware** in 2.9.1 or later, or use the standalone builder. Select **Raspberry Pi Pico W**, enable **Auto-detect probes on a TCA9548A multiplexer**, and start with `0x70` and 10 seconds. Enter [Wi-Fi, LAN URL and Sensor key](#build-a-file-in-your-browser). Select **Build & download**. Keep the resulting file private.
4. With the probes still disconnected, hold **BOOTSEL**, plug in a USB data cable, then release the button. Copy the downloaded `.uf2` to **RPI-RP2**. The Pico restarts and reports over 2.4 GHz Wi-Fi. Check **Sensors** on the live logger for a scan with zero switch errors and eight empty ports. A 2.9.0 logger can receive these reports. Use a 2.9.1 or later builder for any rebuild.
5. Unplug USB. For the first probe connect **SD0 → SDA** and **SC0 → SCL**. Use a shield **3V3 (red) → VCC** and **GND (black) → GND** pair, for example beside GP6. Leave the **S** pin unused. Verify polarity, reconnect USB and look for the first serial in **Sensors**. Unplug immediately if power drops or components heat up.
6. Repeat one probe at a time, disconnecting USB before each change. Use SD1/SC1 through SD5/SC5 and the 3V3/GND pairs beside GP7 through GP11 for the other five probes. Leave channels 6 and 7 open. The GP numbers only locate power pairs. All data goes through the switch.
7. In **Sensors**, save each probe’s name (spaces are fine), model and project with the operator key. Label its lead while you can identify it. You can move a probe to any free channel with power off. History follows the serial. The model and shelf position require your input.

## TCA9548A on ESP32 DevKit V1

Use the **original ESP32-WROOM-32 with 4 MB flash**, one TCA9548A breakout and one to eight SHT41/SHT45 breakouts. Use the browser builder. The manual settings header, C-series, ESP8266, non-wireless Pico and all Pico 2 profiles remain single-probe. The builder supports one multiplexer per controller at a selectable address from 0x70 to 0x77. Do not cascade or parallel extra switches.

1. Upgrade the [logger](README.md#upgrade-an-existing-installation-first) to 2.9 or later. Include the matching dashboard and firmware/esp32.json. Hard-refresh the browser.
2. Disconnect power. Wire **3V3 → VCC/VIN**, **GND → GND**, **GPIO21 → SDA**, **GPIO22 → SCL** on a compatible 3.3 V switch breakout. With A2/A1/A0 low the address is 0x70. Match the address selectors on your board. Keep RESET high during normal use per the breakout documentation.
3. For channel n, wire its **SDn → sensor SDA** and **SCn → sensor SCL**. Supply each sensor from 3V3 with common ground. Check for 3.3 V pull-ups on both the upstream bus and each populated branch. Keep leads short. Keep the ESP32 outside the enclosure and seal cable entries.
4. In **Firmware**, select **ESP32 DevKit V1 · WROOM-32** and check **Auto-detect probes on a TCA9548A multiplexer**. Choose the address from step 2 and a reading interval. Start with 10 seconds for six probes. Each sweep scans all eight channels, including unused ones.
5. Complete the [Wi-Fi and sensor key steps](#build-a-file-in-your-browser) and [flash once](#flash-one-esp-board). Open **Sensors** and select each occupied port to save its display name, model and project with the operator key. The original CH 0–7 configuration is no longer needed.
6. Verify each serial under **Technical details** and label the physical leads. Move probes between channels or add more after powering down. No rebuild is needed for port changes. A new serial gets its own history and settings. The first readings go to project 1 until assigned. A renamed probe retains its stable ID and history.

## Six probes on either controller

**Example for six probes.** Any port order works. Leave spare channels disconnected.

| Suggested display name | Model | Location |
| --- | --- | --- |
| Upper Fridge | SHT41 | Upper shelf |
| Fridge Center | SHT45 | Primary inside reading |
| Lower Fridge | SHT41 | Lower shelf |
| Room Air | SHT45 | Outside, away from board heat |
| Rear Upper | SHT41 | Near the upper blanking plate |
| Rear Lower | SHT41 | Near the lower blanking plate |

The controller reads each SHT4x serial using command `0x89`. The [Sensirion command table and serial definition](https://sensirion.com/media/documents/33FD6951/662A593A/HT_DS_Datasheet_SHT4x.pdf#page=12) provide no model lookup for SHT41 versus SHT45. Choose the model manually or leave it as SHT4x. The dashboard cannot infer shelf position.

**Bench check before sealing.** Put all probes side by side in room air for at least 30 minutes. Verify names, models, channel numbers and distinct serials under Technical details. Record differences. Run Sensor check at the selected interval. With power disconnected, unplug one probe and restart. That probe should show as missing while the others continue. Power down to reconnect and confirm recovery. For an experiment, pair Fridge Center with Room Air. Compare against the shelf and rear probes before drawing conclusions about a seal.

If every port faults, check power, address, RESET and the upstream wiring. A stuck-low bus can affect the whole switch. If one port faults, verify the SD/SC pair and pull-ups. If no ports appear, check the server version, Wi-Fi, URL and sensor key. The serial monitor at 115200 shows each sweep and HTTP status. An empty channel and an unreadable serial both yield no identified probe. A previously seen probe then appears as missing. A readable serial with a bad measurement produces a probe fault.

## Build a file in your browser

1. Start the [logger](README.md) first. For a direct probe in a new project, reserve the name in **＋ Project** or **Sensors → Add sensor** before the first report. Unreserved boards start in project 1. Reuse an existing name only to continue that same probe's history.
2. Open **Firmware** on the live dashboard. Alternatively, open `The-Desert-Tabby-2.10.0-Firmware.html` locally in a current desktop browser. The offline builder produces real firmware. Its dashboard and discovery are simulated. If you open the source `index.html` directly, choose the indicated JSON file from the adjacent firmware directory when prompted.
3. Pick your exact controller and interval. For a multiplexer, select automatic discovery and skip the direct node settings. For a direct probe, select the sensor model and node name. The default is 2 seconds. The Sensors view can prefill the name via Build firmware. A direct ID starts with a letter or digit and uses up to 32 ASCII letters, digits, underscores or hyphens. The pattern SHT- followed by eight uppercase hexadecimal digits is reserved for automatic probes.
4. For Wi-Fi boards, enter your 2.4 GHz SSID and password. Use a password-protected personal network with an 8–63 character password up to 63 UTF-8 bytes. In **Server URL**, enter the logger's LAN address, for example `http://192.168.1.50:8787`. If the dashboard filled in a Tailscale address, replace it with the LAN address. Avoid localhost and `.local` names. The firmware appends `/sample`.
5. [Get the sensor key from Unraid](README.md#get-the-sensor-key-on-unraid) and paste the value into **Sensor key**. Omit the `SENSOR_KEY=` prefix. All channels on a multiplexed Pico W or ESP32 share this one key. For a USB Pico, enter the key at the bridge prompt instead. Keep `ADMIN_KEY` for the dashboard.
6. Press **Build & download**. The browser combines compiled code for that target with a checked settings block and downloads a single file to this device. Use **Download again** if needed. Transfer it privately to the computer connected to the board. Leaving Firmware or pressing **Clear form** resets the fields and download link.

**Treat a configured Wi-Fi file and programmed board like a password.** Credentials are stored in readable form. Do not put configured images in GitHub, chat, a shared downloads folder or a public flashing service. Delete your downloaded copies after flashing. Build again to change settings. The builder sends no configuration to a compiler. A live installation retrieves the selected neutral template from the logger. Use a trusted copy of the offline page if your LAN is untrusted. The running logger uses HTTP and a shared key, so keep it on a trusted private network.

## Timing and offline behavior

Use collector 2.9.0 or later for automatic discovery. Rebuild and reflash a 2.8 multiplexer board to switch to automatic detection. Direct profiles still use the original format. High-repeatability SHT4x reads and CRC checks are used at every interval. The model is an operator label. The firmware checks the serial each cycle to identify probe swaps. A one-second setting increases network and storage use and should be compared with the ten-second baseline for thermal bias.

Wi-Fi firmware stores up to 120 unsuccessful reports in RAM. At two seconds that covers about four minutes of uninterrupted sampling. Each successful request carries a current frame and up to six queued frames. Power loss clears the queue. A full queue drops the oldest entry and increments the drop counter. Blocking connection attempts can extend the interval. Queue recovery cannot reconstruct measurements that never occurred.

For USB, update the bridge first. It stores up to 3,600 received frames per port and endpoint in a private SQLite queue under `~/.desert-tabby/`. When reconnecting it prioritizes the latest frame if less than 12 seconds old and attaches up to six compatible older frames from the same boot. It alternates this with oldest-first delivery to drain previous sessions. A stopped bridge, unplugged USB cable, changed endpoint or changed port can leave gaps. Frames older than seven days expire. A large queue can delay display of current USB readings. Sensor credentials stay outside the queue.

## Flash one ESP board

Use a USB data cable. Save the existing program and settings first if needed. The full image replaces the program and the covered part of flash. Use the command generated for your chip in **Firmware**. Here is an example for a D1 mini on Windows. Run from the download directory and substitute the actual port and filename.

```sh
python -m pip install --upgrade "esptool>=5.1"
python -m esptool --chip esp8266 --port COM5 write-flash 0x0 Tabby-esp8266-Box-Inside-SHT41.bin
```

An ESP32 DevKit V1 uses `--chip esp32`. C-series boards use the exact chip such as `--chip esp32c3`, with `--chip esp32c2` for either C2 profile. All these downloads start at **0x0**. ESP32 files already include the bootloader, partition table and application. Do not select an application-only offset. If the tool reports a mismatched chip, stop and recheck your selection. If it waits for a connection, close serial monitors and use your board's documented BOOT and RESET sequence. Reset after flashing and inspect serial at 115200 baud where available.

## Flash a Raspberry Pi Pico

Disconnect USB. Hold **BOOTSEL** while plugging in the board, then release it. Copy the matching `.uf2` to the USB drive that appears. The board restarts. A Pico W or Pico 2 W can now send readings directly over Wi-Fi. Keep a non-wireless Pico or Pico 2 connected to a computer that can reach the logger.

### Run the USB bridge for Pico or Pico 2

Download `pico_bridge.py` from Firmware or use the copy in the package. Install Python 3 and run these commands from its directory. Change COM5 to your port, for example `/dev/ttyACM0` on Linux. Replace the example server address.

```sh
python -m pip install pyserial
python pico_bridge.py COM5 http://192.168.1.50:8787
```

Enter the sensor key at the private prompt. The bridge also accepts the `SENSOR_KEY` environment variable. Keep one process running per port and close other serial monitors. A disconnected bridge leaves gaps. Restart the process if USB reconnects with a different port name. The server sees the bridge computer's address. USB nodes appear through recent check-ins, with a signal value of zero. They do not answer wireless discovery.

## Confirm the first readings

Allow a minute for startup. Open **Sensors** on the live logger and confirm the node, reported model, board ID and project. Look for ten consecutive readings at the configured interval, an advancing graph, and matching timestamps in the project CSV. Compare co-located probes for 30 minutes before placing them inside and outside the enclosure.

| Symptom | What to check |
| --- | --- |
| Missing board image | Verify the new Docker mount and matching server, dashboard and firmware directory. Use the offline file as a fallback. |
| Invalid profile | Rebuild for the exact board. Write the entire file. Do not edit binary data or splice images from different releases. |
| Waiting for Wi-Fi or failed HTTP request | Check the SSID, password, local address, firewall and network isolation. The node must reach the server on TCP 8787. |
| HTTP 403 | Recheck the sensor key. Rebuild Wi-Fi firmware or restart the USB bridge with the correct key. |
| HTTP 409 or duplicate name | Give each active controller a different node name and wait 45 seconds for old board metadata to expire. |
| HTTP 200 with Check board | A health report arrived. Disconnect power and check 3V3, common ground, SDA/SCL, pull-ups and address. The server omits failed measurements. |
| Reports arrive but search is incomplete | Wireless discovery uses same-subnet UDP 8788. Recent authenticated check-ins still appear. USB relies on check-ins. |

## How to rebuild the neutral images

The packaged templates are ready to use. Compilation is only needed after firmware source changes or when adding hardware. Use a Python 3.10+ environment and the following sources.

- [Arduino CLI](https://github.com/arduino/arduino-cli) 1.6.1 with [ESP8266 Community](https://github.com/esp8266/Arduino/tree/3.1.2) 3.1.2, [Arduino-ESP32](https://github.com/espressif/arduino-esp32/tree/3.3.5) 3.3.5 and [Arduino-Pico](https://github.com/earlephilhower/arduino-pico/tree/5.5.0) 5.5.0.
- [ESP-IDF 5.5.2](https://github.com/espressif/esp-idf/tree/v5.5.2) with its environment activated for ESP32-C2 and ESP32-C61. Both C2 profiles share one source. The 26 MHz profile applies the additional SDK defaults.
- See [third-party notices](THIRD_PARTY.txt). Use these board-specific builds with their respective vendors' chips.

Run in the repository root with the toolchains on PATH. The first command builds a single target. Omit the target option to regenerate all 12. The offline page generator needs all templates.

```sh
python3 build_images.py --target picow
python3 build_images.py
python3 make_offline.py
python3 updates.py manifest
python3 test_mux.py
python3 test_sensor.py
python3 test_firmware.py
```

The sensor test needs a C++17 compiler named g++. The download test needs Playwright and Chromium, as described in [HANDOFF.md](HANDOFF.md). The generator copies the Arduino source to a temporary directory and writes a blank builder header there. It ignores local credentials. Never create a distributed template by compiling a private settings header.

The ESP8266 settings sector starts at `0xFF000`. ESP32 uses a dedicated 4 KiB data partition named `tabby` at `0x190000`. Pico config pages begin at `0x101E0000` in the XIP address space. Reserve these regions in future filesystem and update layouts. For direct probes, the browser verifies the template ID, length and CRC32, then writes a 512-byte profile with magic `TABBY22`, fixed-width fields, pin assignments, interval in seconds at byte 426 (zero defaults to two) and a little-endian CRC32 over bytes 0–507. The firmware rejects a damaged profile. CRCs detect corruption and do not authenticate the publisher.

The WROOM-32 and Pico W automatic profiles use the same 512-byte size and CRC as a direct profile with magic `TABBYA1`, an `Auto` placeholder and the switch address in byte 427. Both `esp32.json` and `picow.json` must advertise `mux: 2`. Channel labels and model selections live on the logger.

## Verification scope

2.9.1 rebuilds only the Pico W template. 2.9.0 introduced automatic discovery on ESP32-WROOM-32. Chromium tests inspected both sensor selections on every target, profile fields, checksums and UF2 numbering. Host simulation exercised the Arduino sketch, including broken I²C frames. The Windows byte-pipe test exercised the USB bridge across an HTTP outage and process restart using synthetic serial frames and a local HTTP server. These tests cannot confirm real wiring, crystal selection, flash mode, RF performance, USB behavior or sensor accuracy. Bench-test each physical variant before relying on its data.

## Hardware references

- [Sensirion SHT4x datasheet](https://sensirion.com/media/documents/33FD6951/662A593A/HT_DS_Datasheet_SHT4x.pdf)
- [Raspberry Pi Pico board families](https://www.raspberrypi.com/documentation/microcontrollers/pico-series.html)
- [Espressif flashing guide](https://docs.espressif.com/projects/esptool/en/latest/esp32/esptool/basic-commands.html)
