# Changelog

All notable public changes to Birdwatch are documented here.

## [1.0.0] - 2026-09-01

### Initial release packaging corrections

- Fresh-install Docker Compose now includes and configures PostgreSQL 16 as part of the complete Birdwatch stack.
- Added separate Compose examples for using an existing PostgreSQL server or an existing PostgreSQL Docker container/network.
- Added database bootstrap environment variables for new installations while preserving existing `birdwatch.json` settings.
- Fixed a dashboard error where a database connection failure could trigger `UndefinedError: dict object has no attribute highlights` and return HTTP 500.
- The web interface now remains available with safe empty dashboard data and a clear database-unavailable warning while PostgreSQL is offline.
- Cleaned remaining pre-release version references in source comments.

### First public release

- Solar-powered AI Thinker ESP32-CAM firmware with PIR wake and deep sleep.
- Captive first-boot configuration portal and persistent NVS settings.
- INA219 voltage, current, power and charge-state telemetry.
- Low-battery Survival Mode and configurable active hours.
- Multi-device Birdwatch server with Docker deployment and PostgreSQL storage.
- YOLO object detection and Birder species classification.
- Dashboard, archive, species collection, activity insights, energy estimates and weather correlation.
- Native Home Assistant custom integration with sensors, binary sensors and latest-photo camera entity.
- Unified Birdwatch branding and first GitHub-ready documentation set.

- Established dual noncommercial licensing: PolyForm Noncommercial 1.0.0 for software and CC BY-NC-SA 4.0 for content/hardware design.
