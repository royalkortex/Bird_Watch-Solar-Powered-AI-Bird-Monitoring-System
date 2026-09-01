# Birdwatch 1.0.0 — First Public Release

Birdwatch 1.0.0 is the first public GitHub release of the complete solar-powered bird monitoring project.

## Included versions

- Birdwatch Server **1.0.0**
- ESP32-CAM Firmware **1.0.0**
- Home Assistant Integration **1.0.0**

### 3D-printable enclosure

The complete first set of Birdwatch STL files is now included under `3d-models/stl/`, covering the main enclosure, roof, rear panel, balcony rail, structural mounts, ESP32-CAM/camera/PIR mounts, antenna mount and internal electronics/battery mounts. The README includes the required print quantities and explains the glued roof/solar-panel and rear weather-guard arrangement.

## Highlights

- Motion-triggered ESP32-CAM photography with deep sleep.
- Solar-powered 1S2P battery system with INA219 telemetry.
- Local web dashboard and multi-device support.
- AI bird detection and species classification.
- Native Home Assistant integration.
- Captive ESP32 configuration portal with no deployment-specific Wi-Fi/server settings hard-coded in firmware.
- GitHub-ready documentation, wiring diagram, renders and branding.

See `README.md` for installation, wiring and safety information.


## Licensing

Birdwatch software is licensed under **PolyForm Noncommercial 1.0.0**. Documentation, wiring diagrams, renders, logo and published 3D-design files are licensed under **CC BY-NC-SA 4.0**. Commercial use is not permitted under these licenses.

## Installation note

The standard `docker-compose.yml` is a **complete fresh installation** and starts both Birdwatch and PostgreSQL 16 with persistent volumes.

If you already run PostgreSQL, use `docker-compose.external-db.yml` instead. This variant only starts Birdwatch and leaves your existing PostgreSQL installation untouched.

The 1.0.0 release also includes a resilience fix so a temporary or misconfigured database connection shows a clear warning in the web interface instead of causing an Internal Server Error.
