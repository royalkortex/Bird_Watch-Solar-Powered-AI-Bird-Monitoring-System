import json
import math
import os
import hmac
import re
import threading
import time
import urllib.parse
import urllib.request
from collections import OrderedDict
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import Flask, abort, flash, jsonify, make_response, redirect, render_template, request, send_file, url_for
from psycopg2.extras import RealDictCursor

from analyzer_service import AnalyzerService
from config_manager import ConfigManager
from db import connect, initialize_schema, local_now_naive, test_connection

APP_VERSION = "1.0.0"
LOCAL_TZ = ZoneInfo("Europe/Amsterdam")
CONFIG_PATH = os.getenv("BIRDWATCH_CONFIG", "/config/birdwatch.json")

config_manager = ConfigManager(CONFIG_PATH)
analyzer = AnalyzerService(config_manager)
app = Flask(__name__, template_folder="templates")
app.secret_key = os.getenv("FLASK_SECRET_KEY", "birdwatch-local-change-me")

DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def cfg():
    return config_manager.get()


def safe_device_id(value):
    value = (value or "").strip()
    if not DEVICE_ID_RE.match(value):
        return None
    return value


def storage_root():
    root = Path(cfg()["storage"]["photo_path"]).expanduser()
    return root


def ensure_storage_writable(path=None):
    root = Path(path or storage_root())
    root.mkdir(parents=True, exist_ok=True)
    probe = root / ".birdwatch-write-test"
    probe.write_text("ok", encoding="utf-8")
    probe.unlink(missing_ok=True)
    return str(root.resolve())


def db_conn():
    return connect(cfg())


def initialize_schema_with_retry(attempts=30, delay_seconds=5):
    """Initialize the database schema without blocking the web interface forever.

    Docker Compose normally starts Birdwatch only after the bundled PostgreSQL
    service is healthy. This retry loop also covers external databases that are
    briefly unavailable during host startup.
    """
    for attempt in range(1, attempts + 1):
        try:
            initialize_schema(cfg())
            print("[startup] database schema ready", flush=True)
            return True
        except Exception as exc:
            print(f"[startup] database unavailable (attempt {attempt}/{attempts}): {exc}", flush=True)
            if attempt < attempts:
                time.sleep(delay_seconds)
    print("[startup] database schema initialization stopped after repeated failures; "
          "the web UI remains available for configuration.", flush=True)
    return False


def parse_float(value):
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_int(value):
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def fmt_dt(value):
    return value.strftime("%Y-%m-%d %H:%M:%S") if value else "-"


def fmt_num(value, decimals=2, suffix=""):
    if value is None:
        return "-"
    return f"{float(value):.{decimals}f}{suffix}"


def ensure_device(conn, device_id, display_name=None, ip=None):
    display_name = (display_name or device_id).strip()[:120]
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO devices (device_id, display_name, first_seen, last_seen, last_ip)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (device_id) DO UPDATE SET
                display_name = CASE
                    WHEN EXCLUDED.display_name IS NOT NULL AND EXCLUDED.display_name <> '' THEN EXCLUDED.display_name
                    ELSE devices.display_name
                END,
                last_seen = EXCLUDED.last_seen,
                last_ip = EXCLUDED.last_ip
        """, (device_id, display_name, local_now_naive(), local_now_naive(), ip))
    conn.commit()


def get_devices(conn):
    with conn.cursor() as cur:
        cur.execute("""
            SELECT d.device_id, d.display_name, d.first_seen, d.last_seen, d.last_ip,
                   s.power_mode, s.battery_voltage, s.battery_percent,
                   s.battery_current_ma, s.battery_power_mw, s.charge_state,
                   s.rssi, s.esp_temp_c, s.wake_reason, s.firmware_version, s.last_seen AS status_seen
            FROM devices d
            LEFT JOIN LATERAL (
                SELECT * FROM device_status s
                WHERE s.device_id=d.device_id
                ORDER BY s.last_seen DESC LIMIT 1
            ) s ON TRUE
            ORDER BY d.display_name, d.device_id
        """)
        return cur.fetchall()


def get_month_bounds(month):
    if not month or month == "180d":
        days = max(1, int(cfg()["web"].get("history_days", 180)))
        start = local_now_naive() - timedelta(days=days - 1)
        return start.replace(hour=0, minute=0, second=0, microsecond=0), None
    try:
        start = datetime.strptime(month, "%Y-%m")
    except ValueError:
        return get_month_bounds("180d")
    if start.month == 12:
        return start, datetime(start.year + 1, 1, 1)
    return start, datetime(start.year, start.month + 1, 1)


def where_for_device_and_period(device, start, end, alias=""):
    p = f"{alias}." if alias else ""
    clauses = [f"{p}created_at >= %s"]
    params = [start]
    if end:
        clauses.append(f"{p}created_at < %s")
        params.append(end)
    if device and device != "all":
        clauses.append(f"{p}device_id = %s")
        params.append(device)
    return clauses, params


def chart_data(conn, device, start, end):
    clauses, params = where_for_device_and_period(device, start, end)
    with conn.cursor() as cur:
        cur.execute(f"""
            SELECT created_at, is_bird, species
            FROM photos WHERE {' AND '.join(clauses)}
            ORDER BY created_at ASC
        """, params)
        rows = cur.fetchall()

    end_date = (end - timedelta(days=1)).date() if end else local_now_naive().date()
    day = start.date()
    all_day, bird_day, species_day = OrderedDict(), OrderedDict(), OrderedDict()
    while day <= end_date:
        key = day.strftime("%d-%m-%Y")
        all_day[key] = bird_day[key] = species_day[key] = 0
        day += timedelta(days=1)
    all_hour = OrderedDict((f"{h:02d}", 0) for h in range(24))
    bird_hour = OrderedDict((f"{h:02d}", 0) for h in range(24))
    species_hour = OrderedDict((f"{h:02d}", 0) for h in range(24))
    for row in rows:
        dk = row["created_at"].strftime("%d-%m-%Y")
        hk = row["created_at"].strftime("%H")
        bird = row["is_bird"] is True
        known = bird and (row["species"] or "").strip().lower() not in {"", "unknown", "onbekend", "-"}
        if dk in all_day: all_day[dk] += 1
        all_hour[hk] += 1
        if bird:
            if dk in bird_day: bird_day[dk] += 1
            bird_hour[hk] += 1
        if known:
            if dk in species_day: species_day[dk] += 1
            species_hour[hk] += 1
    return {
        "all_per_day": {"labels": list(all_day), "values": list(all_day.values())},
        "bird_per_day": {"labels": list(bird_day), "values": list(bird_day.values())},
        "species_per_day": {"labels": list(species_day), "values": list(species_day.values())},
        "all_per_hour": {"labels": list(all_hour), "values": list(all_hour.values())},
        "bird_per_hour": {"labels": list(bird_hour), "values": list(bird_hour.values())},
        "species_per_hour": {"labels": list(species_hour), "values": list(species_hour.values())},
    }


def energy_data(conn, device, start, end):
    if not device or device == "all":
        return {"labels": [], "voltage": [], "current": [], "power": [], "state": []}
    clauses = ["device_id=%s", "last_seen >= %s"]
    params = [device, start]
    if end:
        clauses.append("last_seen < %s")
        params.append(end)
    with conn.cursor() as cur:
        cur.execute(f"""
            SELECT last_seen, battery_voltage, battery_current_ma, battery_power_mw, charge_state
            FROM device_status
            WHERE {' AND '.join(clauses)}
            ORDER BY last_seen ASC
        """, params)
        rows = cur.fetchall()
    return {
        "labels": [r["last_seen"].strftime("%d-%m %H:%M") for r in rows],
        "voltage": [r["battery_voltage"] for r in rows],
        "current": [r["battery_current_ma"] for r in rows],
        "power": [r["battery_power_mw"] for r in rows],
        "state": [r["charge_state"] for r in rows],
    }


def bw_feature_settings():
    defaults = {
        "visit_gap_seconds": 45,
        "retention_nonbird_days": 30,
        "retention_lowconfidence_days": 90,
        "lowconfidence_threshold": 0.75,
        "weather_enabled": False,
        "weather_location": "",
        "weather_latitude": "",
        "weather_longitude": "",
        "weather_timezone": "Europe/Amsterdam",
    }
    out = dict(defaults)
    out.update((cfg().get("features") or {}))
    return out


def bw_visit_rows(conn, device, start, end):
    clauses, params = where_for_device_and_period(device, start, end)
    clauses.append("is_bird IS TRUE")
    with conn.cursor() as cur:
        cur.execute(f"""
            SELECT id,device_id,created_at,species,confidence,filepath
            FROM photos WHERE {' AND '.join(clauses)}
            ORDER BY device_id,created_at
        """, params)
        rows = cur.fetchall()
    gap = max(1, int(bw_feature_settings().get("visit_gap_seconds", 45)))
    visits, current = [], None
    for r in rows:
        if current is None or current["device_id"] != r["device_id"] or (r["created_at"] - current["last"]).total_seconds() > gap:
            current = {"device_id":r["device_id"],"start":r["created_at"],"last":r["created_at"],
                       "count":1,"species":r["species"] or "unknown","best_id":r["id"],
                       "best_conf":float(r["confidence"] or 0)}
            visits.append(current)
        else:
            current["last"] = r["created_at"]
            current["count"] += 1
            if float(r["confidence"] or 0) > current["best_conf"]:
                current["best_conf"] = float(r["confidence"] or 0)
                current["best_id"] = r["id"]
                current["species"] = r["species"] or current["species"]
    return visits


def bw_geocode_location(location):
    location = (location or "").strip()
    if not location:
        return None
    params = urllib.parse.urlencode({"name": location, "count": 1, "language": "en", "format": "json"})
    try:
        with urllib.request.urlopen("https://geocoding-api.open-meteo.com/v1/search?" + params, timeout=8) as r:
            payload = json.load(r)
        result = (payload.get("results") or [None])[0]
        if not result:
            return None
        return {
            "latitude": float(result["latitude"]),
            "longitude": float(result["longitude"]),
            "timezone": result.get("timezone"),
            "name": ", ".join(x for x in [result.get("name"), result.get("admin1"), result.get("country")] if x),
        }
    except Exception:
        return None


def bw_weather_for_period(start, end):
    fs = bw_feature_settings()
    if not fs.get("weather_enabled"):
        return {"enabled":False,"message":"Weather correlation is disabled in Settings.","hourly":{}}

    location_label = (fs.get("weather_location") or "").strip()
    timezone = (fs.get("weather_timezone") or "auto").strip()

    # Exact coordinates have priority when both are supplied.
    try:
        lat = float(fs.get("weather_latitude"))
        lon = float(fs.get("weather_longitude"))
        using_coordinates = True
    except (TypeError, ValueError):
        using_coordinates = False
        geo = bw_geocode_location(location_label)
        if not geo:
            return {"enabled":False,"message":"Enter a location name, or enter both latitude and longitude.","hourly":{}}
        lat, lon = geo["latitude"], geo["longitude"]
        location_label = geo["name"] or location_label
        if timezone == "auto":
            timezone = geo.get("timezone") or "Europe/Amsterdam"

    # Open-Meteo can determine timezone from the coordinates too.
    if timezone == "auto" and using_coordinates:
        timezone = "auto"

    finish = (end - timedelta(seconds=1) if end else local_now_naive()).date()
    params = urllib.parse.urlencode({
        "latitude":lat, "longitude":lon, "start_date":start.date().isoformat(), "end_date":finish.isoformat(),
        "hourly":"temperature_2m,precipitation,cloud_cover,wind_speed_10m,weather_code",
        "timezone":timezone
    })
    try:
        with urllib.request.urlopen("https://archive-api.open-meteo.com/v1/archive?"+params, timeout=8) as r:
            payload = json.load(r)
        return {
            "enabled":True,
            "location":location_label or f"{lat:.3f}, {lon:.3f}",
            "latitude":lat,
            "longitude":lon,
            "timezone":payload.get("timezone") or timezone,
            "hourly":payload.get("hourly",{})
        }
    except Exception:
        return {"enabled":False,"message":"Weather data is temporarily unavailable.","hourly":{}}


def bw_camera_health(conn, device):
    clauses = []
    params = []
    if device and device != "all":
        clauses.append("device_id=%s"); params.append(device)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with conn.cursor() as cur:
        cur.execute(f"SELECT filepath,created_at FROM photos {where} ORDER BY created_at DESC LIMIT 5", params)
        rows = cur.fetchall()
    if not rows:
        return {"state":"No data","detail":"No recent photos available."}
    try:
        from PIL import Image, ImageStat
        brightness, contrast = [], []
        for r in rows:
            if not os.path.isfile(r["filepath"]): continue
            with Image.open(r["filepath"]) as im:
                g = im.convert("L").resize((160,120))
                st = ImageStat.Stat(g)
                brightness.append(float(st.mean[0]))
                contrast.append(float(st.stddev[0]))
        if not brightness:
            return {"state":"Check","detail":"Recent image files could not be inspected."}
        b, c = sum(brightness)/len(brightness), sum(contrast)/len(contrast)
        if b < 18:
            return {"state":"Inspect","detail":f"Recent images are very dark (brightness {b:.0f}/255)."}
        if c < 10:
            return {"state":"Inspect","detail":f"Recent images have very low contrast ({c:.0f}); lens may be blocked or fogged."}
        return {"state":"Healthy","detail":f"Brightness {b:.0f}/255 · contrast {c:.0f}."}
    except Exception:
        return {"state":"Available","detail":"Camera health image analysis is unavailable on this server build."}


def bw_storage_stats(conn, device, start, end):
    clauses, params = where_for_device_and_period(device, start, end)
    with conn.cursor() as cur:
        cur.execute(f"SELECT filepath,is_bird,confidence,created_at FROM photos WHERE {' AND '.join(clauses)}", params)
        rows = cur.fetchall()
    total_bytes = 0
    for r in rows:
        try:
            total_bytes += os.path.getsize(r["filepath"])
        except OSError:
            pass
    fs = bw_feature_settings()
    now = local_now_naive()
    nonbird_days = int(fs.get("retention_nonbird_days",30))
    low_days = int(fs.get("retention_lowconfidence_days",90))
    low_thr = float(fs.get("lowconfidence_threshold",0.75))
    candidates = 0
    for r in rows:
        age = (now-r["created_at"]).days
        if nonbird_days > 0 and r["is_bird"] is False and age >= nonbird_days:
            candidates += 1
        elif low_days > 0 and r["is_bird"] is True and r["confidence"] is not None and float(r["confidence"]) < low_thr and age >= low_days:
            candidates += 1
    return {"photos":len(rows),"bytes":total_bytes,"gb":total_bytes/(1024**3),"cleanup_candidates":candidates}


def bw_insight_data(conn, device, start, end):
    from collections import Counter
    visits = bw_visit_rows(conn, device, start, end)
    today = local_now_naive().date()
    today_visits = [v for v in visits if v["start"].date() == today]
    known = lambda v: (v["species"] or "").lower() not in ("","unknown","onbekend","-")
    sc = Counter(v["species"] for v in visits if known(v))
    tsc = Counter(v["species"] for v in today_visits if known(v))
    hc = Counter(v["start"].hour for v in visits)

    weekdays = ["Mon","Tue","Wed","Thu","Fri","Sat","Sun"]
    heat = {d:[0]*24 for d in weekdays}
    species_hours = {}
    for v in visits:
        heat[weekdays[v["start"].weekday()]][v["start"].hour] += 1
        if known(v):
            species_hours.setdefault(v["species"], Counter())[v["start"].hour] += 1

    clauses, params = where_for_device_and_period(device, start, end)
    with conn.cursor() as cur:
        cur.execute(f"""
            SELECT species,MIN(created_at) first_seen,MAX(created_at) last_seen,COUNT(*) sightings,
                   MAX(confidence) best_confidence,(ARRAY_AGG(id ORDER BY confidence DESC NULLS LAST))[1] best_photo
            FROM photos WHERE {' AND '.join(clauses)}
              AND is_bird IS TRUE AND LOWER(COALESCE(species,'')) NOT IN ('','unknown','onbekend','-')
            GROUP BY species ORDER BY sightings DESC
        """, params)
        collection = cur.fetchall()

        low = float(bw_feature_settings().get("lowconfidence_threshold",0.75))
        cur.execute(f"""SELECT * FROM photos WHERE {' AND '.join(clauses)}
                        AND is_bird IS TRUE AND confidence IS NOT NULL AND confidence < %s
                        ORDER BY created_at DESC LIMIT 30""", params+[low])
        review = [photo_dict(x) for x in cur.fetchall()]

        cur.execute(f"""SELECT device_id, COUNT(*) FILTER (WHERE is_bird IS TRUE) bird_photos,
                        COUNT(DISTINCT species) FILTER (WHERE is_bird IS TRUE AND species IS NOT NULL AND LOWER(species) NOT IN ('unknown','onbekend','-')) species
                        FROM photos WHERE {' AND '.join(clauses)} GROUP BY device_id ORDER BY device_id""", params)
        device_compare = cur.fetchall()

    # Highlights = best image from the most recent distinct visits.
    ids = []
    for v in sorted(visits, key=lambda x:x["start"], reverse=True):
        if v["best_id"] not in ids: ids.append(v["best_id"])
        if len(ids) >= 10: break
    highlights = []
    if ids:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM photos WHERE id = ANY(%s) ORDER BY created_at DESC", (ids,))
            highlights = [photo_dict(x) for x in cur.fetchall()]

    species_time = []
    for species, counts in sorted(species_hours.items(), key=lambda x:sum(x[1].values()), reverse=True)[:12]:
        hour, count = counts.most_common(1)[0]
        species_time.append({"species":species,"hour":hour,"label":f"{hour:02d}:00–{(hour+1)%24:02d}:00","visits":sum(counts.values())})

    weather = bw_weather_for_period(start, end)
    weather_summary = []
    if weather.get("enabled") and weather.get("hourly",{}).get("time"):
        hourly = weather["hourly"]
        lookup = {t[:13]:i for i,t in enumerate(hourly["time"])}
        buckets = {"Dry":0,"Rain":0,"Cloudy":0,"Clear":0}
        for v in visits:
            key = v["start"].strftime("%Y-%m-%dT%H")
            i = lookup.get(key)
            if i is None: continue
            rain = float(hourly.get("precipitation",[0])[i] or 0)
            cloud = float(hourly.get("cloud_cover",[0])[i] or 0)
            if rain > 0: buckets["Rain"] += 1
            elif cloud >= 70: buckets["Cloudy"] += 1
            elif cloud <= 30: buckets["Clear"] += 1
            else: buckets["Dry"] += 1
        weather_summary = [{"label":k,"visits":v} for k,v in buckets.items()]

    return {
        "today":{"visits":len(today_visits),"species":len(set(v["species"] for v in today_visits if known(v))),
                 "photos":sum(v["count"] for v in today_visits),"top":tsc.most_common(1)[0][0] if tsc else "-",
                 "busiest":f"{hc.most_common(1)[0][0]:02d}:00–{(hc.most_common(1)[0][0]+1)%24:02d}:00" if hc else "-"},
        "visit_count":len(visits),"collection":collection,"review":review,"heat":heat,
        "maxheat":max([n for row in heat.values() for n in row] or [1]),
        "records":{"earliest":min((v["start"].strftime("%H:%M") for v in visits),default="-"),
                   "latest":max((v["start"].strftime("%H:%M") for v in visits),default="-"),
                   "top_species":sc.most_common(1)[0][0] if sc else "-"},
        "weather":weather,"weather_summary":weather_summary,"highlights":highlights,
        "species_time":species_time,"device_compare":device_compare,
        "camera_health":bw_camera_health(conn,device),
        "storage":bw_storage_stats(conn,device,start,end),
    }


def bw_solar_summary(conn, device, start, end):
    if not device or device == "all": return {}
    q = "device_id=%s AND last_seen >= %s" + (" AND last_seen < %s" if end else "")
    params = [device,start] + ([end] if end else [])
    with conn.cursor() as cur:
        cur.execute(f"SELECT last_seen,battery_power_mw,battery_voltage,power_mode FROM device_status WHERE {q} ORDER BY last_seen", params)
        rows = cur.fetchall()
    charge=consume=0.0
    for a,b in zip(rows,rows[1:]):
        if a["battery_power_mw"] is None: continue
        hours=min(max((b["last_seen"]-a["last_seen"]).total_seconds()/3600.0,0),6)
        wh=float(a["battery_power_mw"])*hours/1000.0
        if wh>=0: charge+=wh
        else: consume+=-wh
    vals=[float(r["battery_power_mw"]) for r in rows if r["battery_power_mw"] is not None]
    volts=[float(r["battery_voltage"]) for r in rows if r["battery_voltage"] is not None]
    return {"charge_wh":charge,"consume_wh":consume,"net_wh":charge-consume,"peak_mw":max(vals) if vals else 0,
            "min_v":min(volts) if volts else None,"max_v":max(volts) if volts else None,
            "survival":sum(1 for r in rows if (r["power_mode"] or "").lower()=="survival")}

def photo_image_url(row):
    return url_for("media_file", photo_id=row["id"])


def photo_dict(row):
    d = dict(row)
    d["created_at_fmt"] = fmt_dt(row.get("created_at"))
    d["analyzed_at_fmt"] = fmt_dt(row.get("analyzed_at"))
    d["confidence_fmt"] = f"{float(row['confidence']):.1%}" if row.get("confidence") is not None else "-"
    d["image_url"] = photo_image_url(row)
    return d


def latest_status_dict(row):
    if not row:
        return None
    seen = row.get("status_seen") or row.get("last_seen")
    is_online = bool(seen and (local_now_naive() - seen) <= timedelta(hours=24))
    power = row.get("battery_power_mw")
    charge_state = (row.get("charge_state") or "unknown").lower()
    if power is None:
        power_display = "-"
    else:
        if power > 1:
            arrow, state_label = "↑", "Charging"
        elif power < -1:
            arrow, state_label = "↓", "Discharging"
        else:
            arrow, state_label = "↔", "Idle"
        power_display = f"{power:+.1f} mW {arrow} {state_label}"
    return {
        "device_id": row["device_id"], "display_name": row.get("display_name", row["device_id"]),
        "power_mode": row.get("power_mode") or "-",
        "battery_voltage": fmt_num(row.get("battery_voltage"), 3, " V"),
        "battery_percent": f"{row['battery_percent']} %" if row.get("battery_percent") is not None else "-",
        "battery_current_ma": fmt_num(row.get("battery_current_ma"), 1, " mA"),
        "battery_power_mw": fmt_num(row.get("battery_power_mw"), 1, " mW"),
        "battery_power_display": power_display,
        "charge_state": row.get("charge_state") or "unknown",
        "rssi": f"{row['rssi']} dBm" if row.get("rssi") is not None else "-",
        "esp_temp_c": fmt_num(row.get("esp_temp_c"), 1, " °C"),
        "wake_reason": row.get("wake_reason") or "-",
        "firmware_version": row.get("firmware_version") or "Unknown",
        "last_seen": fmt_dt(seen),
        "is_online": is_online,
        "is_survival": (row.get("power_mode") or "").lower() == "survival",
    }


def ha_authorized():
    """Authorize Home Assistant API requests.

    Birdwatch requires an API key whenever the Home Assistant API is enabled.
    Query-string keys remain supported for backwards compatibility, but
    the native HA integration uses the X-API-Key header.
    """
    h = cfg()["home_assistant"]
    if not h.get("enabled", True):
        return False
    token = (h.get("api_key") or "").strip()
    if not token:
        return False
    supplied = request.headers.get("X-API-Key") or request.args.get("api_key") or ""
    return bool(supplied) and hmac.compare_digest(supplied, token)


@app.route("/api/v1/upload", methods=["POST"])
@app.route("/upload", methods=["POST"])
def upload():
    if not request.data:
        return jsonify({"status": "error", "message": "No JPEG data received"}), 400
    device_id = safe_device_id(request.headers.get("X-Birdwatch-ID"))
    if not device_id:
        return jsonify({"status": "error", "message": "Missing/invalid X-Birdwatch-ID"}), 400
    device_name = (request.headers.get("X-Birdwatch-Name") or device_id).strip()[:120]
    now = local_now_naive()
    try:
        root = Path(ensure_storage_writable())
        folder = root / device_id / now.strftime("%Y") / now.strftime("%m") / now.strftime("%d")
        folder.mkdir(parents=True, exist_ok=True)
        filename = f"bird_{now.strftime('%Y-%m-%d_%H-%M-%S-%f')}.jpg"
        filepath = folder / filename
        filepath.write_bytes(request.data)

        conn = db_conn()
        try:
            ensure_device(conn, device_id, device_name, request.remote_addr)
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO photos (
                        device_id, filename, filepath, file_size, created_at, analysis_status,
                        battery_voltage, battery_percent, battery_current_ma, battery_power_mw, charge_state
                    ) VALUES (%s,%s,%s,%s,%s,'pending',%s,%s,%s,%s,%s)
                    RETURNING id
                """, (
                    device_id, filename, str(filepath), filepath.stat().st_size, now,
                    parse_float(request.headers.get("X-Battery-Voltage")),
                    parse_int(request.headers.get("X-Battery-Percent")),
                    parse_float(request.headers.get("X-Battery-Current-Ma")),
                    parse_float(request.headers.get("X-Battery-Power-Mw")),
                    request.headers.get("X-Charge-State"),
                ))
                photo_id = cur.fetchone()["id"]
            conn.commit()
        finally:
            conn.close()
        return jsonify({"status": "ok", "id": photo_id, "device_id": device_id, "file": filename}), 200
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 500


@app.route("/api/v1/status", methods=["POST"])
@app.route("/device_status", methods=["POST"])
def device_status():
    data = request.get_json(silent=True) or {}
    device_id = safe_device_id(data.get("device_id") or request.headers.get("X-Birdwatch-ID"))
    if not device_id:
        return jsonify({"status": "error", "message": "Missing/invalid device_id"}), 400
    name = (data.get("device_name") or device_id).strip()[:120]
    now = local_now_naive()
    try:
        conn = db_conn()
        try:
            ensure_device(conn, device_id, name, request.remote_addr)
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO device_status (
                        device_id, power_mode, battery_voltage, battery_percent,
                        battery_current_ma, battery_power_mw, charge_state,
                        rssi, esp_temp_c, wake_reason, firmware_version, last_seen
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """, (
                    device_id, data.get("power_mode"), parse_float(data.get("battery_voltage")),
                    parse_int(data.get("battery_percent")), parse_float(data.get("battery_current_ma")),
                    parse_float(data.get("battery_power_mw")), data.get("charge_state"), parse_int(data.get("rssi")),
                    parse_float(data.get("esp_temp_c")), data.get("wake_reason"),
                    (data.get("firmware_version") or request.headers.get("X-Birdwatch-Firmware") or "").strip()[:32] or None, now,
                ))
            conn.commit()
        finally:
            conn.close()
        return jsonify({"status": "ok", "device_id": device_id, "last_seen": now.isoformat(sep=" ")}), 200
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 500



def ha_device_payload(conn, row):
    """Return raw, machine-friendly data for the native HA integration."""
    device_id = row["device_id"]
    seen = row.get("status_seen") or row.get("last_seen")
    is_online = bool(seen and (local_now_naive() - seen) <= timedelta(hours=24))
    today_start = local_now_naive().replace(hour=0, minute=0, second=0, microsecond=0)

    with conn.cursor() as cur:
        cur.execute("""
            SELECT COUNT(*) AS photos,
                   COUNT(*) FILTER (WHERE is_bird IS TRUE) AS bird_photos,
                   COUNT(DISTINCT species) FILTER (
                       WHERE is_bird IS TRUE
                         AND species IS NOT NULL
                         AND LOWER(species) NOT IN ('unknown','onbekend','-')
                   ) AS species
            FROM photos
            WHERE device_id=%s AND created_at >= %s
        """, (device_id, today_start))
        stats = cur.fetchone()

        cur.execute("""
            SELECT id, species, confidence, created_at
            FROM photos
            WHERE device_id=%s
              AND analysis_status='done'
              AND is_bird IS TRUE
              AND species IS NOT NULL
              AND LOWER(species) NOT IN ('unknown','onbekend','-')
            ORDER BY created_at DESC, id DESC
            LIMIT 1
        """, (device_id,))
        last_bird = cur.fetchone()

    # Visit count uses the same grouping algorithm as the Birdwatch UI.
    visits_today = bw_visit_rows(conn, device_id, today_start, None)

    return {
        "device_id": device_id,
        "name": row.get("display_name") or device_id,
        "online": is_online,
        "last_seen": seen.isoformat() if seen else None,
        "power_mode": row.get("power_mode"),
        "survival_mode": (row.get("power_mode") or "").lower() == "survival",
        "battery_percent": row.get("battery_percent"),
        "battery_voltage": float(row["battery_voltage"]) if row.get("battery_voltage") is not None else None,
        "battery_current_ma": float(row["battery_current_ma"]) if row.get("battery_current_ma") is not None else None,
        "battery_power_mw": float(row["battery_power_mw"]) if row.get("battery_power_mw") is not None else None,
        "charge_state": row.get("charge_state"),
        "rssi": row.get("rssi"),
        "esp_temp_c": float(row["esp_temp_c"]) if row.get("esp_temp_c") is not None else None,
        "wake_reason": row.get("wake_reason"),
        "firmware_version": row.get("firmware_version"),
        "today": {
            "visits": len(visits_today),
            "photos": int(stats["photos"] or 0),
            "bird_photos": int(stats["bird_photos"] or 0),
            "species": int(stats["species"] or 0),
        },
        "last_bird": {
            "photo_id": last_bird["id"],
            "species": last_bird["species"],
            "confidence": float(last_bird["confidence"]) if last_bird.get("confidence") is not None else None,
            "timestamp": last_bird["created_at"].isoformat() if last_bird.get("created_at") else None,
            "image_path": f"/api/devices/{device_id}/latest.jpg",
        } if last_bird else None,
    }


@app.route("/api/ha/overview")
def api_ha_overview():
    """Single efficient endpoint for the native Home Assistant integration."""
    if not ha_authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    try:
        conn = db_conn()
        try:
            rows = get_devices(conn)
            devices = [ha_device_payload(conn, row) for row in rows]
        finally:
            conn.close()

        known_species = {
            d["last_bird"]["species"]
            for d in devices
            if d.get("last_bird") and d["last_bird"].get("species")
        }
        latest = max(
            (d for d in devices if d.get("last_bird")),
            key=lambda d: d["last_bird"]["timestamp"] or "",
            default=None,
        )
        return jsonify({
            "api_version": 1,
            "server_version": APP_VERSION,
            "generated_at": local_now_naive().isoformat(),
            "devices": devices,
            "summary": {
                "devices": len(devices),
                "online_devices": sum(1 for d in devices if d["online"]),
                "visits_today": sum(d["today"]["visits"] for d in devices),
                "photos_today": sum(d["today"]["photos"] for d in devices),
                "bird_photos_today": sum(d["today"]["bird_photos"] for d in devices),
                "species_today": len(known_species),
                "last_species": latest["last_bird"]["species"] if latest else None,
                "last_device": latest["name"] if latest else None,
                "last_seen": latest["last_bird"]["timestamp"] if latest else None,
            },
        })
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 503


@app.route("/api/devices")
def api_devices():
    if not ha_authorized(): abort(403)
    try:
        conn = db_conn()
        try:
            rows = get_devices(conn)
        finally:
            conn.close()
        return jsonify([latest_status_dict(r) for r in rows])
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 503


@app.route("/api/devices/<device_id>/status")
@app.route("/device_status.json")
def api_device_status(device_id=None):
    if not ha_authorized(): abort(403)
    try:
        conn = db_conn()
        try:
            if device_id is None:
                with conn.cursor() as cur:
                    cur.execute("SELECT device_id FROM devices ORDER BY last_seen DESC LIMIT 1")
                    d = cur.fetchone()
                    if not d: return jsonify({"status": "no_data"}), 404
                    device_id = d["device_id"]
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT d.device_id, d.display_name, s.*
                    FROM devices d
                    LEFT JOIN LATERAL (
                        SELECT * FROM device_status WHERE device_id=d.device_id ORDER BY last_seen DESC LIMIT 1
                    ) s ON TRUE
                    WHERE d.device_id=%s
                """, (device_id,))
                row = cur.fetchone()
        finally:
            conn.close()
        if not row: return jsonify({"status": "no_data"}), 404
        return jsonify({
            "device_id": row["device_id"], "device_name": row["display_name"],
            "power_mode": row.get("power_mode"), "battery_voltage": row.get("battery_voltage"),
            "battery_percent": row.get("battery_percent"), "battery_current_ma": row.get("battery_current_ma"),
            "battery_power_mw": row.get("battery_power_mw"), "charge_state": row.get("charge_state"),
            "rssi": row.get("rssi"), "esp_temp_c": row.get("esp_temp_c"), "wake_reason": row.get("wake_reason"),
            "last_seen": row["last_seen"].isoformat(sep=" ") if row.get("last_seen") else None,
        })
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 503


def send_latest(device_id, position):
    if not ha_authorized(): abort(403)
    limit = max(1, min(50, int(cfg()["home_assistant"].get("latest_images", 10))))
    if position < 1 or position > limit: abort(404)
    conn = db_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT filepath FROM photos
                WHERE device_id=%s AND analysis_status='done' AND is_bird=true
                  AND species IS NOT NULL AND species<>'' AND LOWER(species) NOT IN ('unknown','onbekend')
                ORDER BY id DESC OFFSET %s LIMIT 1
            """, (device_id, position - 1))
            row = cur.fetchone()
    finally:
        conn.close()
    if not row or not os.path.isfile(row["filepath"]): abort(404)
    response = make_response(send_file(row["filepath"], mimetype="image/jpeg"))
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@app.route("/api/devices/<device_id>/latest.jpg")
def device_latest(device_id): return send_latest(device_id, 1)


@app.route("/api/devices/<device_id>/latest/<int:position>.jpg")
def device_latest_n(device_id, position): return send_latest(device_id, position)


@app.route("/latest.jpg")
def legacy_latest():
    conn = db_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT device_id FROM devices ORDER BY last_seen DESC LIMIT 1")
            row = cur.fetchone()
    finally:
        conn.close()
    if not row: abort(404)
    return send_latest(row["device_id"], 1)


@app.route("/latest/<int:position>.jpg")
def legacy_latest_n(position):
    conn = db_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT device_id FROM devices ORDER BY last_seen DESC LIMIT 1")
            row = cur.fetchone()
    finally:
        conn.close()
    if not row: abort(404)
    return send_latest(row["device_id"], position)


@app.route("/media/<int:photo_id>")
def media_file(photo_id):
    conn = db_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT filepath FROM photos WHERE id=%s", (photo_id,))
            row = cur.fetchone()
    finally:
        conn.close()
    if not row or not os.path.isfile(row["filepath"]): abort(404)
    return send_file(row["filepath"], mimetype="image/jpeg", conditional=True)


@app.route("/settings", methods=["POST"])
def save_settings():
    old = cfg()
    patch = {
        "database": {
            "host": request.form.get("db_host", "").strip(),
            "port": parse_int(request.form.get("db_port")) or 5432,
            "name": request.form.get("db_name", "").strip(),
            "user": request.form.get("db_user", "").strip(),
        },
        "storage": {"photo_path": request.form.get("photo_path", "/storage").strip()},
        "analyzer": {
            "poll_interval": parse_int(request.form.get("poll_interval")) or 2,
            "yolo_model": request.form.get("yolo_model", "yolov8n.pt").strip(),
            "yolo_confidence": parse_float(request.form.get("yolo_confidence")) or 0.15,
            "species_model": request.form.get("species_model", "birder-project/uniformer_s_eu-common").strip(),
            "species_model_type": request.form.get("species_model_type", "birder").strip(),
            "species_confidence": parse_float(request.form.get("species_confidence")) or 0.60,
            "classify_full_image_if_no_crop": request.form.get("classify_full") == "on",
        },
        "home_assistant": {
            "enabled": request.form.get("ha_enabled") == "on",
            "latest_images": parse_int(request.form.get("ha_latest_images")) or 10,
        },
        "web": {
            "title": request.form.get("web_title", "Birdwatch Control Center").strip(),
            "history_days": parse_int(request.form.get("history_days")) or 180,
            "per_page": parse_int(request.form.get("per_page")) or 100,
        },
        "features": {
            "visit_gap_seconds": max(1, parse_int(request.form.get("visit_gap_seconds")) or 45),
            "lowconfidence_threshold": max(0.0, min(1.0, parse_float(request.form.get("lowconfidence_threshold")) or 0.75)),
            "retention_nonbird_days": max(0, parse_int(request.form.get("retention_nonbird_days")) or 30),
            "retention_lowconfidence_days": max(0, parse_int(request.form.get("retention_lowconfidence_days")) or 90),
            "weather_enabled": request.form.get("weather_enabled") == "on",
            "weather_location": request.form.get("weather_location", "").strip(),
            "weather_latitude": request.form.get("weather_latitude", "").strip(),
            "weather_longitude": request.form.get("weather_longitude", "").strip(),
            "weather_timezone": request.form.get("weather_timezone", "Europe/Amsterdam").strip() or "Europe/Amsterdam",
        },
    }
    db_password = request.form.get("db_password", "")
    patch["database"]["password"] = db_password if db_password else old["database"].get("password", "")
    api_key = request.form.get("ha_api_key", "")
    patch["home_assistant"]["api_key"] = api_key if api_key else old["home_assistant"].get("api_key", "")
    config_manager.update(patch)
    analyzer.request_reload()
    try:
        ensure_storage_writable(patch["storage"]["photo_path"])
        flash("Settings saved. The analyzer will reload changed model settings automatically.", "success")
    except Exception as exc:
        flash(f"Settings saved, but the storage path is not writable: {exc}", "error")
    return redirect(url_for("dashboard", page="settings"))


@app.route("/settings/test-db", methods=["POST"])
def settings_test_db():
    try:
        version = test_connection(cfg())
        flash(f"Database connection OK: {version}", "success")
    except Exception as exc:
        flash(f"Database connection failed: {exc}", "error")
    return redirect(url_for("dashboard", page="settings"))


@app.route("/settings/init-db", methods=["POST"])
def settings_init_db():
    try:
        initialize_schema(cfg())
        flash("Birdwatch database schema created/verified.", "success")
    except Exception as exc:
        flash(f"Schema initialization failed: {exc}", "error")
    return redirect(url_for("dashboard", page="settings"))


@app.route("/device/<device_id>/rename", methods=["POST"])
def rename_device(device_id):
    name = request.form.get("display_name", "").strip()[:120]
    if not name:
        flash("The display name cannot be empty.", "error")
    else:
        try:
            conn = db_conn()
            try:
                with conn.cursor() as cur:
                    cur.execute("UPDATE devices SET display_name=%s WHERE device_id=%s", (name, device_id))
                conn.commit()
            finally:
                conn.close()
            flash("Birdwatch display name updated.", "success")
        except Exception as exc:
            flash(f"Unable to update the display name: {exc}", "error")
    return redirect(url_for("dashboard", page="devices", device=device_id))


@app.route("/")
def dashboard():
    settings = cfg()
    selected_page = request.args.get("page", "dashboard")
    selected_device = request.args.get("device", "all")
    selected_month = request.args.get("month", "180d")
    bird_filter = request.args.get("bird", "all")
    species_filter = request.args.get("species", "")
    page_nr = max(1, request.args.get("p", 1, type=int))
    db_error = None
    # Keep the web interface usable even when PostgreSQL is temporarily unavailable.
    # These empty structures mirror the normal query result shapes, so templates can
    # render a useful "Database unavailable" message instead of raising a second error.
    empty_heat = {day: [0] * 24 for day in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")}
    data = dict(
        devices=[], photos=[], scoreboard=[], rarest=[], newest_species=None, newest4=[],
        species_options=[], month_options=[], statuses=[], total_rows=0, total_pages=0,
        charts={
            "all_per_day": {"labels": [], "values": []},
            "bird_per_day": {"labels": [], "values": []},
            "species_per_day": {"labels": [], "values": []},
            "all_per_hour": {"labels": [], "values": []},
            "bird_per_hour": {"labels": [], "values": []},
            "species_per_hour": {"labels": [], "values": []},
        },
        energy={"labels": [], "voltage": [], "current": [], "power": [], "state": []},
        solar={"charge_wh": 0.0, "consume_wh": 0.0, "net_wh": 0.0, "peak_mw": 0.0,
               "min_v": None, "max_v": None, "survival": 0},
        insights={
            "today": {"visits": 0, "species": 0, "photos": 0, "top": "-", "busiest": "-"},
            "visit_count": 0, "collection": [], "review": [], "heat": empty_heat, "maxheat": 1,
            "records": {"earliest": "-", "latest": "-", "top_species": "-"},
            "weather": {"enabled": False, "message": "Weather data unavailable while the database is offline."},
            "weather_summary": [], "highlights": [], "species_time": [], "device_compare": [],
            "camera_health": {"state": "Unknown", "detail": "Database unavailable."},
            "storage": {"photos": 0, "gb": 0.0, "cleanup_candidates": 0},
        },
    )
    try:
        conn = db_conn()
        try:
            devices = get_devices(conn)
            data["devices"] = devices
            valid_ids = {d["device_id"] for d in devices}
            if selected_device != "all" and selected_device not in valid_ids:
                selected_device = "all"
            start, end = get_month_bounds(selected_month)
            data["charts"] = chart_data(conn, selected_device, start, end)
            data["insights"] = bw_insight_data(conn, selected_device, start, end)
            data["energy"] = energy_data(conn, selected_device, start, end)
            data["solar"] = bw_solar_summary(conn, selected_device, start, end)
            data["statuses"] = [latest_status_dict(d) for d in devices]

            params = []
            where = []
            if selected_device != "all": where.append("device_id=%s"); params.append(selected_device)
            if bird_filter == "true": where.append("is_bird=true")
            elif bird_filter == "false": where.append("is_bird=false")
            if species_filter: where.append("species=%s"); params.append(species_filter)
            if selected_month != "180d":
                where.append("created_at >= %s"); params.append(start)
                if end: where.append("created_at < %s"); params.append(end)
            where_sql = "WHERE " + " AND ".join(where) if where else ""
            per_page = max(10, min(500, int(settings["web"].get("per_page", 100))))
            with conn.cursor() as cur:
                cur.execute(f"SELECT COUNT(*) AS n FROM photos {where_sql}", params)
                total = cur.fetchone()["n"]
                data["total_rows"] = total
                data["total_pages"] = math.ceil(total / per_page) if total else 0
                cur.execute(f"""
                    SELECT * FROM photos {where_sql}
                    ORDER BY id DESC LIMIT %s OFFSET %s
                """, params + [per_page, (page_nr - 1) * per_page])
                data["photos"] = [photo_dict(r) for r in cur.fetchall()]

                score_where = ["analysis_status='done'", "is_bird=true", "species IS NOT NULL", "species<>''", "LOWER(species) NOT IN ('unknown','onbekend')"]
                score_params = []
                if selected_device != "all": score_where.append("device_id=%s"); score_params.append(selected_device)
                cur.execute(f"SELECT species, COUNT(*) total FROM photos WHERE {' AND '.join(score_where)} GROUP BY species ORDER BY total DESC, species", score_params)
                data["scoreboard"] = cur.fetchall()
                cur.execute(f"SELECT species, COUNT(*) total FROM photos WHERE {' AND '.join(score_where)} GROUP BY species ORDER BY total ASC, species", score_params)
                data["rarest"] = cur.fetchall()
                cur.execute(f"SELECT DISTINCT species FROM photos WHERE {' AND '.join(score_where)} ORDER BY species", score_params)
                data["species_options"] = [r["species"] for r in cur.fetchall()]

                ns_where = score_where + ["is_new_species=true"]
                cur.execute(f"SELECT * FROM photos WHERE {' AND '.join(ns_where)} ORDER BY id DESC LIMIT 1", score_params)
                r = cur.fetchone(); data["newest_species"] = photo_dict(r) if r else None
                cur.execute(f"SELECT * FROM photos WHERE {' AND '.join(score_where)} ORDER BY id DESC LIMIT 4", score_params)
                data["newest4"] = [photo_dict(r) for r in cur.fetchall()]
                cur.execute("SELECT DISTINCT TO_CHAR(DATE_TRUNC('month', created_at), 'YYYY-MM') AS month_key FROM photos ORDER BY month_key DESC")
                data["month_options"] = [r["month_key"] for r in cur.fetchall()]
        finally:
            conn.close()
    except Exception as exc:
        db_error = str(exc)

    return render_template(
        "index.html", app_version=APP_VERSION, settings=settings, feature_settings=bw_feature_settings(),
        analyzer_status=analyzer.get_status(), db_error=db_error,
        selected_page=selected_page, selected_device=selected_device, selected_month=selected_month,
        bird_filter=bird_filter, species_filter=species_filter, page_nr=page_nr, **data
    )


@app.route("/health")
def health():
    response = {"status": "ok", "version": APP_VERSION, "analyzer": analyzer.get_status()}
    try:
        response["storage"] = ensure_storage_writable()
    except Exception as exc:
        response["status"] = "degraded"; response["storage_error"] = str(exc)
    try:
        response["database"] = test_connection(cfg())
    except Exception as exc:
        response["status"] = "degraded"; response["database_error"] = str(exc)
    return jsonify(response), 200 if response["status"] == "ok" else 503


if __name__ == "__main__":
    try:
        ensure_storage_writable()
    except Exception as exc:
        print(f"[startup] storage warning: {exc}", flush=True)
    # Initialize in the background so a temporarily unavailable external database
    # never prevents the configuration UI from starting.
    threading.Thread(target=initialize_schema_with_retry, name="birdwatch-db-init", daemon=True).start()
    analyzer.start()
    print("Starting Birdwatch 1.0.0 on 0.0.0.0:5555", flush=True)
    app.run(host="0.0.0.0", port=5555, threaded=True, use_reloader=False)
