<p align="center">
  <img src="assets/birdwatch-logo.png" alt="Birdwatch logo" width="260">
</p>

# Birdwatch 1.0.0

**Birdwatch is a solar-powered, motion-triggered ESP32-CAM bird monitoring system with local AI species recognition, a web dashboard and a native Home Assistant integration.**

Birdwatch wakes when the PIR sensor detects movement, takes a photo, uploads it over Wi-Fi and immediately returns to deep sleep. The server stores the image, detects whether a bird is present and, when possible, classifies the species. Battery and solar telemetry from the INA219 is stored alongside the observations.

This repository contains the complete first public release:

- **Birdwatch Server 1.0.0** — Docker-based web interface, API, PostgreSQL storage and AI analyzer.
- **ESP32-CAM Firmware 1.0.0** — camera, PIR wake-up, INA219 telemetry, captive setup portal and power management.
- **Home Assistant Integration 1.0.0** — local polling integration with sensors, binary sensors and a latest-photo camera entity.

> [!IMPORTANT]
> Birdwatch is a hobby project, not a commercial product. Build and use it at your own risk. I am not responsible for damaged ESP32s, angry batteries, escaped electrons, mysterious smoke, offended birds, wet electronics or a sudden urge to identify every bird in your garden.

## What it does

- Motion-triggered photography using an AM312-style PIR sensor.
- Deep sleep between detections to reduce power consumption.
- Solar charging of a protected 1S2P 18650 battery pack.
- INA219 battery voltage, net current and power telemetry.
- Survival mode when battery voltage becomes low.
- Configurable active hours so the camera does not wake for nighttime PIR activity.
- Wi-Fi configuration through a captive setup portal; deployment settings are not hard-coded.
- Multi-device server support using unique Birdwatch IDs.
- YOLO bird/object detection and Birder species classification.
- Photo archive, species collection, visits, activity insights, weather correlation and solar/energy estimates.
- Native Home Assistant integration.

## Gallery

| Front | Back |
| --- | --- |
| ![Birdwatch front](docs/images/birdwatch-front.png) | ![Birdwatch back](docs/images/birdwatch-back.png) |

### Inside

![Birdwatch inside](docs/images/birdwatch-inside.png)

## 🖥️ Web Interface

Birdwatch includes a responsive web interface for monitoring bird activity,
reviewing detections, exploring identified species and monitoring the health
of your Birdwatch devices.

### Dashboard

The dashboard provides an overview of recent bird activity, identified species,
visits and system status.

![Birdwatch Dashboard](docs/images/screenshots/dashboard.png)

### Archive & Species Collection

Browse captured photos and explore the species identified by Birdwatch.

<p align="center">
  <img src="docs/images/screenshots/archive.png" alt="Birdwatch Archive" width="49%">
  <img src="docs/images/screenshots/species.png" alt="Birdwatch Species Collection" width="49%">
</p>

### Energy & Device Monitoring

Monitor battery voltage, charging and discharging behaviour, Wi-Fi signal,
device status and other telemetry.

<p align="center">
  <img src="docs/images/screenshots/energy.png" alt="Birdwatch Energy Monitoring" width="49%">
  <img src="docs/images/screenshots/devices.png" alt="Birdwatch Device Monitoring" width="49%">
</p>

### Settings

Birdwatch can be configured directly from the web interface, including AI
models, detection thresholds, storage, weather integration and Home Assistant.

![Birdwatch Settings](docs/images/screenshots/settings.png)

## Hardware

### Bill of materials

- 1× AI Thinker ESP32-CAM
- 1× external ESP32-CAM antenna
- 1× 75 mm OV3660 camera module/cable assembly
- 1× INA219 current/voltage sensor
- 1× 1S lithium battery protection/BMS board
- 2× 18650 Li-ion cells, connected in parallel as a 1S2P pack
- 1× CN3065 Solar Charger v1.0 module
- 1× MCP1700 3.3 V low-quiescent-current regulator
- 1× 100 µF / 10 V electrolytic capacitor
- 2× 5 V / 3 W, approximately 100×100 mm solar panels
- 1× AM312-style PIR motion sensor *(the supplied wiring diagram labels this AM312; verify the exact module you use)*
- M3 bolts/nuts as required by the enclosure
- Wire, connectors and suitable insulation/strain relief

### Wiring

![Birdwatch wiring diagram](docs/images/wiring-diagram.png)

Important connections used by firmware 1.0.0:

| Function | ESP32-CAM pin |
| --- | --- |
| PIR signal | GPIO13 |
| INA219 SDA | GPIO14 |
| INA219 SCL | GPIO15 |
| INA219 VCC | 3.3 V |
| PIR VCC | 3.3 V |

The two solar panels are connected in parallel to the CN3065 solar input. The two 18650 cells form a **1S2P** battery pack and must use a suitable 1S protection/BMS board. The INA219 is placed in the battery path so it can measure net current into and out of the battery. With the default wiring, positive current means charging and negative current means discharging.

The MCP1700 supplies the ESP32-CAM, PIR and INA219 from the battery/system rail. The capacitor is installed across the 3.3 V rail and ground close to the ESP32-CAM.

> [!CAUTION]
> Li-ion cells can deliver very high currents and can cause fire or injury if shorted, overcharged, damaged or wired incorrectly. Use matched cells, proper protection, insulation and a charger intended for a 1S Li-ion pack. Verify polarity and voltage with a multimeter before connecting the ESP32-CAM.

## 3D printed enclosure

Birdwatch is designed as a fully 3D-printable outdoor enclosure. The printable STL files are included in [`3d-models/stl/`](3d-models/stl/). The parts provide dedicated mounting locations for the ESP32-CAM, camera, PIR sensor, batteries, charging electronics, antenna and solar panels.

### Included STL files

| File | Qty. | Purpose |
| --- | ---: | --- |
| `Antenna-Mount.stl` | 1 | Mount for the external ESP32-CAM antenna. |
| `Back.stl` | 1 | Rear panel of Birdwatch. |
| `CAM-PIR.stl` | 1 | Front module that holds the camera and AM312 PIR sensor. |
| `Electronics-ESP32CAM-Feed.stl` | 2 | Feet/supports for `Electronics-ESP32CAM-Mount.stl`. |
| `Electronics-ESP32CAM-Mount.stl` | 1 | Internal mount for the ESP32-CAM. |
| `Electronics-Left.stl` | 1 | Internal mount for the two 18650 batteries. |
| `Electronics-Left-Feed.stl` | 2 | Feet/supports for `Electronics-Left.stl`. |
| `Electronics-Right.stl` | 1 | Internal mount for the CN3065, INA219, BMS and cable junction. |
| `Electronics-Right-Feed.stl` | 2 | Feet/supports for `Electronics-Right.stl`. |
| `Main.stl` | 1 | Main Birdwatch enclosure/body. |
| `Mount-Left.stl` | 1 | Left structural mounting foot/support. |
| `Mount-Right.stl` | 1 | Right structural mounting foot/support. |
| `Rail.stl` | 1 | Balcony railing. |
| `Roof.stl` | 1 | Roof with the mounting area for the two solar panels. |
| `Roof-back.stl` | 1 | Rear roof transition/weather guard fitted to `Back.stl`. |

> [!NOTE]
> `Electronics-ESP32CAM-Feed.stl`, `Electronics-Left-Feed.stl` and `Electronics-Right-Feed.stl` must each be printed **twice**. All other listed parts are printed once for one Birdwatch.

### Roof and weather protection

The two solar panels are glued onto `Roof.stl`. The completed roof is then glued to `Main.stl`. This construction is intentional: bonding these parts together helps reduce openings where rainwater could enter the electronics compartment.

`Roof-back.stl` mounts to `Back.stl` and forms a transition below the rear edge of the roof, helping prevent water running down the back panel from entering the enclosure. Outdoor installations should still be inspected and sealed appropriately for the material, adhesive and local weather conditions used.

### Printing and assembly notes

The exact printer/material settings, print orientation, support requirements, M3 bolt lengths and detailed assembly sequence are still being documented. These details can be expanded without changing the Birdwatch software version. Before permanent outdoor installation, test-fit all components and verify that the enclosure, glued joints and cable entries are adequately weather-resistant.

## Server installation

Birdwatch supports two database layouts and therefore ships with exactly two Docker Compose files:

- **Fresh installation (recommended for new users):** the included `docker-compose.yml` starts both Birdwatch **and PostgreSQL 16**. No existing database is required.
- **Existing PostgreSQL installation:** `docker-compose.external-db.yml` starts only Birdwatch and connects it to a PostgreSQL server you already operate. It never creates, removes or replaces PostgreSQL.

### Requirements

- A Linux machine, NAS or other host capable of running Docker and Docker Compose.
- Internet access during the first build/model download.
- For an existing database installation: network access from the Birdwatch container to PostgreSQL.

### Fresh installation — Birdwatch + PostgreSQL

This is the normal installation for a new Birdwatch server.

1. Clone the repository and enter it:

```bash
git clone https://github.com/Danielson187/BirdWatch.git
cd BirdWatch
```

2. Optional but recommended: create a local `.env` file from the example and change the passwords/secrets:

```bash
cp .env.example .env
```

At minimum, change `BIRDWATCH_DB_PASSWORD` and `FLASK_SECRET_KEY`. Do not commit your `.env` file.

3. Start the complete stack:

```bash
docker compose up -d --build
```

The standard Compose file creates:

- `birdwatch` — web interface, REST API and AI analyzer;
- `birdwatch-postgres` — PostgreSQL 16;
- persistent Docker volumes for PostgreSQL data, Birdwatch configuration, photos and model cache.

Birdwatch waits for PostgreSQL's health check before starting. On first start it automatically creates/verifies the required database schema.

Check startup progress with:

```bash
docker compose logs -f birdwatch
```

Open:

```text
http://SERVER-IP:5555
```

Then open **Settings** in Birdwatch to review the database, AI, storage, weather and Home Assistant settings.

### Existing PostgreSQL installation

Use this mode when you already have a PostgreSQL server or database that you want Birdwatch to keep using. `docker-compose.external-db.yml` contains **only the Birdwatch service**.

Set the existing database connection in `.env`:

```text
BIRDWATCH_DB_HOST=192.168.1.10
BIRDWATCH_DB_PORT=5432
BIRDWATCH_DB_NAME=birdwatch
BIRDWATCH_DB_USER=postgres
BIRDWATCH_DB_PASSWORD=your-existing-password
```

Then start Birdwatch with:

```bash
docker compose -f docker-compose.external-db.yml up -d --build
```

`BIRDWATCH_DB_HOST` may be an IP address, DNS hostname, or a PostgreSQL container/network alias **if that name is resolvable from the Birdwatch container**. If your existing PostgreSQL runs in Docker, make sure Birdwatch can reach its published PostgreSQL port or attach Birdwatch to an appropriate shared Docker network for your environment.

> **Existing Birdwatch users:** keep your existing `/config/birdwatch.json`, photo storage and database volumes/bind mounts. Database environment variables are bootstrap defaults when Birdwatch creates a new configuration file; existing settings are preserved.

### Database outage behaviour

A temporary database outage no longer causes the Birdwatch web interface itself to crash. The UI remains available and shows a **Database unavailable** warning so you can open Settings, test the connection and correct the configuration. Upload/analyzer database operations will resume when PostgreSQL is reachable again.

### Check server health

```bash
curl http://localhost:5555/health
```

A healthy installation reports Birdwatch Server `1.0.0` and a working database/storage connection. If PostgreSQL is unavailable, `/health` returns a degraded status with the database error.

## ESP32-CAM firmware

Firmware is located at:

```text
esp32/Birdwatch_1.0.0.ino
```

### Arduino IDE setup

1. Install ESP32 board support in Arduino IDE.
2. Select an **AI Thinker ESP32-CAM** compatible board configuration.
3. Install the **Adafruit INA219** library.
4. Open `esp32/Birdwatch_1.0.0.ino`.
5. Compile and upload it using your normal ESP32-CAM USB/serial programmer procedure.
6. Remove the programming connection/boot strap as required and reboot the board.

### First boot

On a new installation Birdwatch creates a Wi-Fi access point named similar to:

```text
Birdwatch-Setup-xxxxxx
```

Connect to it and open the captive portal. Configure:

- Wi-Fi SSID and password;
- Birdwatch ID and display name;
- Birdwatch server IP/hostname and port;
- NTP server and timezone;
- active hours;
- survival-mode thresholds and recheck interval;
- INA219 current direction if your physical wiring is reversed.

The first-boot portal remains available until valid settings are saved. On later cold boots/resets the setup portal is available for approximately 60 seconds. Normal deep-sleep PIR wakes skip the portal to save energy.

A safe device ID contains letters, numbers, `_` or `-`, for example `birdwatch-01`.

## Home Assistant

The native custom integration is in:

```text
home-assistant/custom_components/birdwatch
```

### Install

1. Copy the `birdwatch` folder to Home Assistant:
   `/config/custom_components/birdwatch`
2. Restart Home Assistant.
3. Open **Settings → Devices & services → Add integration**.
4. Search for **Birdwatch**.
5. Enter the Birdwatch server URL, for example `http://192.168.1.10:5555`.
6. In the Birdwatch web interface open **Settings → Home Assistant Integration** and copy the generated API key into Home Assistant.

No `configuration.yaml` entries are required.

Each physical Birdwatch becomes a Home Assistant device with battery telemetry, charge state, Wi-Fi signal, ESP temperature, online/survival state, daily statistics, latest species information and a latest-photo camera entity.

The integration version is independent from the server and firmware version. This release starts all three public components at **1.0.0**.

## AI models

Default configuration:

- Object detection: `yolov8n.pt`
- YOLO confidence threshold: `0.15`
- Species model: `birder-project/uniformer_s_eu-common`
- Species confidence threshold: `0.60`

These can be changed from the Birdwatch settings page. Model files are downloaded/cached by the server container.

## Energy data

INA219 measurements are snapshots taken while the ESP32-CAM is awake. Birdwatch can estimate charge/discharge energy over time, but it is **not a continuous coulomb counter or laboratory-grade energy meter**. Treat Wh figures as useful estimates rather than billing-grade measurements.

## Security

Birdwatch 1.0.0 is primarily designed for a trusted local network. **Do not forward TCP port 5555 directly to the public internet.** If remote access is required, put Birdwatch behind a properly configured HTTPS reverse proxy, VPN or secure tunnel and protect administrative access appropriately.

The Home Assistant API uses an automatically generated API key when enabled.

## Updating

Birdwatch uses independent semantic versions for its components:

- Server: `MAJOR.MINOR.PATCH`
- ESP32-CAM firmware: `MAJOR.MINOR.PATCH`
- Home Assistant integration: `MAJOR.MINOR.PATCH`

A server-only fix does not require an ESP32-CAM reflash unless the release notes explicitly say so.

## Disclaimer

This project is provided **as-is**, without warranty. It is a DIY hobby project involving Li-ion batteries, solar charging, outdoor electronics, Wi-Fi, 3D-printed parts and software that occasionally has opinions about whether a blurry brown blob is a sparrow.

You are responsible for checking your own wiring, battery safety, weatherproofing, electrical installation, mounting and local requirements. The author/contributors accept no liability for damage, data loss, injury, fire, failed bird photography or other consequences arising from building or using Birdwatch.

## License

Birdwatch uses a dual noncommercial licensing model:

- **Software** — server, ESP32-CAM firmware and Home Assistant integration: [PolyForm Noncommercial License 1.0.0](LICENSE). Commercial use is not permitted under this license.
- **Content & hardware design** — documentation, wiring diagrams, renders, logo and published 3D-design files: [CC BY-NC-SA 4.0](LICENSE-CONTENT). Reuse and adaptations are permitted for noncommercial purposes with attribution and ShareAlike.

Third-party libraries, AI models and other dependencies remain subject to their own licenses. If you want to use Birdwatch commercially, contact the project owner for separate permission/licensing.

<h2>❤️ Support BirdWatch</h2>

<p>
BirdWatch is a hobby project developed and maintained in my spare time.
If you enjoy the project and would like to support future development,
testing and improvements, a donation is greatly appreciated. 🐦☀️
</p>

<a href="https://www.paypal.com/donate?business=N7E262B9T2C3W&no_recurring=0&item_name=%F0%9F%90%A6%20Enjoy%20BirdWatch%3F%20Your%20donation%20helps%20support%20future%20development%2C%20testing%20and%20improvements.%20Thank%20you%21%20%F0%9F%90%A6%E2%98%80%EF%B8%8F&currency_code=EUR">
  <img src="https://www.paypalobjects.com/en_US/i/btn/btn_donate_LG.gif"
       alt="Donate with PayPal">
</a>
  <img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png"
       alt="Buy Me A Coffee"
       height="50">
</a>
