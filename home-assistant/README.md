# Birdwatch Home Assistant Integration 1.0.0

Native local-polling integration for Birdwatch Server 1.0.0.

## Installation

1. Copy `custom_components/birdwatch` to Home Assistant `/config/custom_components/birdwatch`.
2. Restart Home Assistant.
3. Open **Settings → Devices & services → Add integration**.
4. Search for **Birdwatch**.
5. Enter your Birdwatch server URL, for example `http://192.168.1.10:5555`.
6. Copy the API key from **Birdwatch → Settings → Home Assistant Integration**.

No `configuration.yaml` entries are required.

## Entities

Every physical Birdwatch is represented as a separate Home Assistant device with:

- battery percentage, voltage, net current and power;
- charge state and power mode;
- Wi-Fi signal and ESP temperature;
- firmware, wake reason and last seen timestamp;
- Online and Survival Mode binary sensors;
- visits, photos, bird photos and species counts for today;
- last species, confidence and timestamp;
- latest-photo camera entity.

The integration polls the compact `/api/ha/overview` endpoint every 30 seconds. New Birdwatch devices are added automatically while Home Assistant is running.

## Versioning

The Home Assistant integration has its own semantic version in `manifest.json`. Updating the server does not automatically change the integration version.
