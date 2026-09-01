import copy
import json
import os
import secrets
import threading
from pathlib import Path

DEFAULT_CONFIG = {
    "database": {
        "host": "postgres",
        "port": 5432,
        "name": "birdwatch",
        "user": "birdwatch",
        "password": "birdwatch"
    },
    "storage": {
        "photo_path": "/storage"
    },
    "analyzer": {
        "poll_interval": 2,
        "yolo_model": "yolov8n.pt",
        "yolo_confidence": 0.15,
        "species_model": "birder-project/uniformer_s_eu-common",
        "species_model_type": "birder",
        "species_confidence": 0.60,
        "classify_full_image_if_no_crop": False
    },
    "features": {
        "visit_gap_seconds": 45,
        "lowconfidence_threshold": 0.75,
        "retention_nonbird_days": 30,
        "retention_lowconfidence_days": 90,
        "weather_enabled": False,
        "weather_location": "",
        "weather_latitude": "",
        "weather_longitude": "",
        "weather_timezone": "auto"
    },
    "home_assistant": {
        "enabled": True,
        "api_key": "",
        "latest_images": 10
    },
    "web": {
        "title": "Birdwatch Control Center",
        "history_days": 180,
        "per_page": 100
    }
}


class ConfigManager:
    def __init__(self, path="/config/birdwatch.json"):
        self.path = Path(path)
        self.lock = threading.RLock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            # Database environment variables are bootstrap values only. They make the
            # Docker Compose examples work for both a bundled PostgreSQL container and
            # an existing external database, while settings remain editable in the UI.
            initial = copy.deepcopy(DEFAULT_CONFIG)
            env_map = {
                "host": "BIRDWATCH_DB_HOST",
                "port": "BIRDWATCH_DB_PORT",
                "name": "BIRDWATCH_DB_NAME",
                "user": "BIRDWATCH_DB_USER",
                "password": "BIRDWATCH_DB_PASSWORD",
            }
            for key, env_name in env_map.items():
                value = os.getenv(env_name)
                if value not in (None, ""):
                    initial["database"][key] = int(value) if key == "port" else value
            self.save(initial)
        else:
            # Merge newly introduced defaults without destroying user settings.
            cfg = self._read()
            merged = self._deep_merge(copy.deepcopy(DEFAULT_CONFIG), cfg)
            if merged != cfg:
                self.save(merged)

        # The native Home Assistant integration always uses authenticated API access.
        # If the key is blank, generate a strong random key automatically without
        # changing any other settings.
        current = self._read()
        ha = current.setdefault("home_assistant", {})
        if ha.get("enabled", True) and not (ha.get("api_key") or "").strip():
            ha["api_key"] = secrets.token_urlsafe(32)
            self.save(current)

    @staticmethod
    def _deep_merge(base, override):
        for key, value in override.items():
            if isinstance(value, dict) and isinstance(base.get(key), dict):
                ConfigManager._deep_merge(base[key], value)
            else:
                base[key] = value
        return base

    def _read(self):
        with self.path.open("r", encoding="utf-8") as f:
            return json.load(f)

    def get(self):
        with self.lock:
            return copy.deepcopy(self._read())

    def save(self, config):
        with self.lock:
            tmp = self.path.with_suffix(".tmp")
            with tmp.open("w", encoding="utf-8") as f:
                json.dump(config, f, ensure_ascii=False, indent=2)
                f.write("\n")
            os.replace(tmp, self.path)

    def update(self, patch):
        with self.lock:
            cfg = self._read()
            merged = self._deep_merge(cfg, patch)
            self.save(merged)
            return copy.deepcopy(merged)

    def analyzer_signature(self):
        cfg = self.get()["analyzer"]
        return json.dumps(cfg, sort_keys=True)
