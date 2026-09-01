#include "esp_camera.h"
#include <WiFi.h>
#include <HTTPClient.h>
#include <WebServer.h>
#include <DNSServer.h>
#include <Preferences.h>
#include <Wire.h>
#include <Adafruit_INA219.h>
#include "esp_sleep.h"
#include "driver/rtc_io.h"
#include <time.h>
#include <math.h>

#define BIRDWATCH_FIRMWARE_VERSION "1.0.0"

// ============================================================
// Birdwatch 1.0.0 - AI Thinker ESP32-CAM
// - No SD card required
// - INA219 on GPIO14/15
// - PIR on GPIO13
// - All deployment settings are configured through the captive setup portal and stored in NVS
// ============================================================

#define PIR_PIN 13
#define I2C_SDA_PIN 14
#define I2C_SCL_PIN 15
#define WAKEUP_LEVEL 1

// AI Thinker ESP32-CAM camera pins
#define PWDN_GPIO_NUM     32
#define RESET_GPIO_NUM    -1
#define XCLK_GPIO_NUM      0
#define SIOD_GPIO_NUM     26
#define SIOC_GPIO_NUM     27
#define Y9_GPIO_NUM       35
#define Y8_GPIO_NUM       34
#define Y7_GPIO_NUM       39
#define Y6_GPIO_NUM       36
#define Y5_GPIO_NUM       21
#define Y4_GPIO_NUM       19
#define Y3_GPIO_NUM       18
#define Y2_GPIO_NUM        5
#define VSYNC_GPIO_NUM    25
#define HREF_GPIO_NUM     23
#define PCLK_GPIO_NUM     22

const uint16_t DNS_PORT = 53;
// PIR tuning
// EXT0 wake itself is already proof that GPIO13 reached HIGH. Do not wait 1.5 s
// before accepting a PIR wake, otherwise short PIR pulses can be missed.
const unsigned long PIR_COLD_BOOT_SETTLE_MS = 1500;
const unsigned long PIR_CLEAR_TIMEOUT_MS = 15000;
const unsigned long PIR_REARM_GUARD_MS = 250;
const uint32_t PIR_REARM_RETRY_SECONDS = 5;

// Used only when there was no EXT0 wake (e.g. cold boot).
const uint8_t PIR_STABLE_CHECKS = 8;
const uint16_t PIR_STABLE_INTERVAL_MS = 75;
const uint8_t PIR_MIN_HIGH_COUNT = 6;

// Before enabling EXT0, require the PIR to be LOW for a short continuous period.
const uint8_t PIR_LOW_STABLE_CHECKS = 5;
const uint16_t PIR_LOW_STABLE_INTERVAL_MS = 50;
const unsigned long COLD_BOOT_CONFIG_WINDOW_MS = 60000;  // only after a real boot/reset

struct DeviceConfig {
  String wifiSsid;
  String wifiPassword;
  String deviceId;
  String deviceName;
  String serverIp;
  uint16_t serverPort;
  String ntpServer;
  String timezone;
  uint8_t activeStartHour;
  uint8_t activeEndHour;
  float survivalEnterVoltage;
  float survivalExitVoltage;
  uint32_t survivalRecheckSeconds;
  uint16_t wifiTimeoutSeconds;
  int8_t inaCurrentSign;
  bool cameraHMirror;
  bool cameraVFlip;
  bool configured;
};

struct PowerInfo {
  bool valid;
  float batteryVoltage;
  int batteryPercent;
  float currentMa;       // + = charging, - = discharging (with the default wiring)
  float powerMw;         // signed, berekend uit V * mA
  String chargeState;    // charging / discharging / idle / unknown
};

Preferences preferences;
WebServer webServer(80);
DNSServer dnsServer;
Adafruit_INA219 ina219(0x40);
DeviceConfig config;
bool inaReady = false;
bool portalSaved = false;

RTC_DATA_ATTR bool survivalActive = false;
RTC_DATA_ATTR uint32_t deepSleepBootCount = 0;

// -------------------------
// Helpers
// -------------------------
extern "C" uint8_t temprature_sens_read();

float readEspTempC() {
  return (temprature_sens_read() - 32) / 1.8;
}

String htmlEscape(const String &s) {
  String out;
  out.reserve(s.length() + 16);
  for (size_t i = 0; i < s.length(); i++) {
    char c = s[i];
    if (c == '&') out += "&amp;";
    else if (c == '<') out += "&lt;";
    else if (c == '>') out += "&gt;";
    else if (c == '"') out += "&quot;";
    else out += c;
  }
  return out;
}


String normalizeDeviceId(String id) {
  id.trim();
  String out;
  out.reserve(64);
  for (size_t i = 0; i < id.length() && out.length() < 64; i++) {
    char c = id[i];
    bool alphaNum = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9');
    if (alphaNum || c == '_' || c == '-') out += c;
    else out += '-';
  }
  while (out.startsWith("-") || out.startsWith("_")) out.remove(0, 1);
  return out;
}

String jsonEscape(const String &s) {
  String out;
  out.reserve(s.length() + 8);
  for (size_t i = 0; i < s.length(); i++) {
    char c = s[i];
    if (c == '\\' || c == '"') { out += '\\'; out += c; }
    else if (c == '\n') out += "\\n";
    else if (c == '\r') out += "\\r";
    else out += c;
  }
  return out;
}

bool isColdBoot() {
  return esp_sleep_get_wakeup_cause() == ESP_SLEEP_WAKEUP_UNDEFINED;
}

String wakeReasonString() {
  switch (esp_sleep_get_wakeup_cause()) {
    case ESP_SLEEP_WAKEUP_EXT0: return "pir";
    case ESP_SLEEP_WAKEUP_TIMER: return "timer";
    case ESP_SLEEP_WAKEUP_UNDEFINED: return "boot";
    default: return "unknown";
  }
}

String baseServerUrl() {
  return "http://" + config.serverIp + ":" + String(config.serverPort);
}

bool configIsUsable() {
  return config.configured && config.wifiSsid.length() > 0 &&
         config.deviceId.length() > 0 && config.serverIp.length() > 0 && config.serverPort > 0;
}

// -------------------------
// Persistent configuration
// -------------------------
void loadConfig() {
  preferences.begin("birdwatch", true);
  config.wifiSsid = preferences.getString("ssid", "");
  config.wifiPassword = preferences.getString("wifipass", "");
  config.deviceId = preferences.getString("deviceid", "");
  config.deviceId = normalizeDeviceId(config.deviceId);  // sanitize legacy IDs (e.g. Birdwatch#01 -> Birdwatch-01)
  config.deviceName = preferences.getString("devicename", "");
  config.serverIp = preferences.getString("serverip", "");
  config.serverPort = preferences.getUShort("serverport", 5555);
  config.ntpServer = preferences.getString("ntp", "pool.ntp.org");
  config.timezone = preferences.getString("tz", "CET-1CEST,M3.5.0/2,M10.5.0/3");
  config.activeStartHour = preferences.getUChar("start", 5);
  config.activeEndHour = preferences.getUChar("end", 22);
  config.survivalEnterVoltage = preferences.getFloat("surv_in", 3.55f);
  config.survivalExitVoltage = preferences.getFloat("surv_out", 3.75f);
  config.survivalRecheckSeconds = preferences.getUInt("surv_sec", 7200);
  config.wifiTimeoutSeconds = preferences.getUShort("wifi_to", 10);
  config.inaCurrentSign = (int8_t)preferences.getChar("ina_sign", 1);
  config.cameraHMirror = preferences.getBool("hmirror", true);
  config.cameraVFlip = preferences.getBool("vflip", false);
  config.configured = preferences.getBool("configured", false);
  preferences.end();

  if (config.deviceName.length() == 0) config.deviceName = config.deviceId;
  if (config.inaCurrentSign != -1) config.inaCurrentSign = 1;
}

void saveConfigFromPortal() {
  String oldPassword = config.wifiPassword;
  config.wifiSsid = webServer.arg("ssid");
  String newPassword = webServer.arg("password");
  if (newPassword.length() > 0) config.wifiPassword = newPassword;
  else config.wifiPassword = oldPassword;
  config.deviceId = normalizeDeviceId(webServer.arg("device_id"));
  config.deviceName = webServer.arg("device_name");
  config.serverIp = webServer.arg("server_ip");
  config.serverPort = constrain(webServer.arg("server_port").toInt(), 1, 65535);
  config.ntpServer = webServer.arg("ntp_server");
  config.timezone = webServer.arg("timezone");
  config.activeStartHour = constrain(webServer.arg("active_start").toInt(), 0, 23);
  config.activeEndHour = constrain(webServer.arg("active_end").toInt(), 0, 23);
  config.survivalEnterVoltage = webServer.arg("survival_enter").toFloat();
  config.survivalExitVoltage = webServer.arg("survival_exit").toFloat();
  uint32_t recheckMinutes = max(1L, webServer.arg("survival_recheck_min").toInt());
  config.survivalRecheckSeconds = recheckMinutes * 60UL;
  config.wifiTimeoutSeconds = constrain(webServer.arg("wifi_timeout").toInt(), 3, 60);
  config.inaCurrentSign = webServer.arg("ina_sign").toInt() < 0 ? -1 : 1;
  config.cameraHMirror = webServer.arg("hmirror") == "1";
  config.cameraVFlip = webServer.arg("vflip") == "1";
  config.configured = config.wifiSsid.length() > 0 && config.deviceId.length() > 0 &&
                      config.serverIp.length() > 0 && config.survivalExitVoltage > config.survivalEnterVoltage;

  preferences.begin("birdwatch", false);
  preferences.putString("ssid", config.wifiSsid);
  preferences.putString("wifipass", config.wifiPassword);
  preferences.putString("deviceid", config.deviceId);
  preferences.putString("devicename", config.deviceName);
  preferences.putString("serverip", config.serverIp);
  preferences.putUShort("serverport", config.serverPort);
  preferences.putString("ntp", config.ntpServer);
  preferences.putString("tz", config.timezone);
  preferences.putUChar("start", config.activeStartHour);
  preferences.putUChar("end", config.activeEndHour);
  preferences.putFloat("surv_in", config.survivalEnterVoltage);
  preferences.putFloat("surv_out", config.survivalExitVoltage);
  preferences.putUInt("surv_sec", config.survivalRecheckSeconds);
  preferences.putUShort("wifi_to", config.wifiTimeoutSeconds);
  preferences.putChar("ina_sign", config.inaCurrentSign);
  preferences.putBool("hmirror", config.cameraHMirror);
  preferences.putBool("vflip", config.cameraVFlip);
  preferences.putBool("configured", config.configured);
  preferences.end();
}

// -------------------------
// Captive configuration portal
// -------------------------
String portalPage() {
  String p = R"HTML(<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#08110d"><style>
:root{--bg:#07100c;--surface:#0e1913;--surface2:#122019;--line:rgba(221,255,231,.10);--line2:rgba(221,255,231,.17);--text:#edf7ef;--muted:#8ea397;--soft:#b8c9bf;--accent:#8ce99a;--danger:#ff8585}
*{box-sizing:border-box}body{margin:0;min-height:100vh;padding:24px;background:linear-gradient(180deg,#060d09 0%,#09120d 40%,#07100c 100%);color:var(--text);font-family:Inter,ui-sans-serif,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}.wrap{max-width:820px;margin:auto}.brand{display:flex;align-items:center;gap:12px;margin:2px 2px 18px}.brand-icon{width:42px;height:42px;border-radius:13px;display:grid;place-items:center;background:linear-gradient(145deg,#193324,#102118);border:1px solid var(--line2);color:var(--accent);font-size:22px}.brand-title{font-size:20px;font-weight:750;letter-spacing:-.03em}.brand-sub{font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:.12em;margin-top:2px}.box{background:linear-gradient(180deg,rgba(18,32,25,.94),rgba(13,24,18,.96));border:1px solid var(--line);padding:22px;border-radius:18px;box-shadow:0 16px 50px rgba(0,0,0,.22)}h1{font-size:24px;letter-spacing:-.035em;margin:0 0 6px}p{color:var(--muted);font-size:13px;margin:0 0 20px;line-height:1.5}.grid{display:grid;grid-template-columns:1fr 1fr;gap:13px}.field{min-width:0}.full{grid-column:1/-1}label{display:block;font-size:10px;color:var(--muted);margin-bottom:6px;text-transform:uppercase;letter-spacing:.11em}input,select{width:100%;min-width:0;padding:11px 12px;border-radius:10px;border:1px solid var(--line);background:#0b1510;color:var(--text);outline:none}input:focus,select:focus{border-color:rgba(140,233,154,.42);box-shadow:0 0 0 3px rgba(140,233,154,.07)}small{display:block;color:var(--muted);font-size:10px;line-height:1.4;margin-top:6px}.id-preview{color:var(--accent)}button{padding:11px 15px;border:1px solid rgba(140,233,154,.25);border-radius:10px;background:rgba(140,233,154,.10);color:var(--text);font-weight:700;cursor:pointer}button:hover{background:rgba(140,233,154,.15)}.modal{display:none;position:fixed;inset:0;background:rgba(0,0,0,.66);padding:18px;align-items:center;justify-content:center;z-index:20}.modal.open{display:flex}.modal-card{width:min(520px,100%);background:#0e1913;border:1px solid var(--line2);border-radius:18px;padding:20px;box-shadow:0 22px 70px rgba(0,0,0,.5)}.modal-card h2{margin:0 0 5px}.summary{display:grid;grid-template-columns:145px 1fr;gap:9px 12px;margin:18px 0;padding:14px;background:#0a140f;border:1px solid var(--line);border-radius:12px}.summary .k{color:var(--muted);font-size:12px}.summary .v{font-size:12px;font-weight:650;overflow-wrap:anywhere}.modal-actions{display:flex;justify-content:flex-end;gap:9px}.secondary{background:transparent;border-color:var(--line2);color:var(--soft)}@media(max-width:650px){body{padding:14px}.grid{grid-template-columns:1fr}.full{grid-column:auto}.box{padding:17px}.summary{grid-template-columns:1fr}.summary .v{margin-bottom:5px}}
</style></head><body><div class="wrap"><div class="brand"><div class="brand-icon">◉</div><div><div class="brand-title">Birdwatch</div><div class="brand-sub">Device Setup</div></div></div><div class="box"><h1>Birdwatch setup</h1><p>Configure this Birdwatch unit. Settings are stored locally on the ESP32.</p><form id="setupForm" method="post" action="/save"><div class="grid">)HTML";

  auto field = [&](const String &label, const String &name, const String &value, const String &type, const String &extra) {
    p += "<div class='field'><label>" + label + "</label><input type='" + type + "' name='" + name + "' value='" + htmlEscape(value) + "' " + extra + "></div>";
  };
  field("Wi-Fi SSID", "ssid", config.wifiSsid, "text", "required");
  field("Wi-Fi password", "password", "", "password", "placeholder='Leave blank to keep current password'");
  p += "<div class='field'><label>Birdwatch ID</label><input id='device_id' type='text' name='device_id' value='" + htmlEscape(config.deviceId) + "' required maxlength='64' pattern='[A-Za-z0-9][A-Za-z0-9_-]{0,63}' inputmode='text' autocomplete='off'><small>Allowed: letters, numbers, hyphen (-) and underscore (_). Invalid characters are automatically replaced with a hyphen. <span class='id-preview' id='id_preview'></span></small></div>";
  field("Birdwatch name", "device_name", config.deviceName, "text", "");
  field("Server IP", "server_ip", config.serverIp, "text", "required");
  field("Server port", "server_port", String(config.serverPort), "number", "min='1' max='65535'");
  field("NTP server", "ntp_server", config.ntpServer, "text", "");
  field("Timezone (POSIX)", "timezone", config.timezone, "text", "");
  field("Active from (hour)", "active_start", String(config.activeStartHour), "number", "min='0' max='23'");
  field("Active until (hour)", "active_end", String(config.activeEndHour), "number", "min='0' max='23'");
  field("Enter survival below (V)", "survival_enter", String(config.survivalEnterVoltage, 2), "number", "step='0.01'");
  field("Exit survival above (V)", "survival_exit", String(config.survivalExitVoltage, 2), "number", "step='0.01'");
  field("Survival recheck (min)", "survival_recheck_min", String(config.survivalRecheckSeconds / 60), "number", "min='1'");
  field("Wi-Fi timeout (s)", "wifi_timeout", String(config.wifiTimeoutSeconds), "number", "min='3' max='60'");
  p += "<div class='field'><label>INA219 current direction</label><select name='ina_sign'><option value='1'" + String(config.inaCurrentSign == 1 ? " selected" : "") + ">+ = charging (default)</option><option value='-1'" + String(config.inaCurrentSign == -1 ? " selected" : "") + ">Reverse sign</option></select></div>";
  p += "<div class='field'><label>Camera mirror</label><select name='hmirror'><option value='1'" + String(config.cameraHMirror ? " selected" : "") + ">HMirror on</option><option value='0'" + String(!config.cameraHMirror ? " selected" : "") + ">HMirror off</option></select></div>";
  p += "<div class='field'><label>Camera vertical flip</label><select name='vflip'><option value='0'" + String(!config.cameraVFlip ? " selected" : "") + ">VFlip off</option><option value='1'" + String(config.cameraVFlip ? " selected" : "") + ">VFlip on</option></select></div>";
  p += R"HTML(<div class="full"><button id="reviewBtn" type="button">Review & save</button></div></div></form></div></div>
<div id="reviewModal" class="modal"><div class="modal-card"><h2>Review configuration</h2><p>Check the key deployment settings before Birdwatch saves and restarts.</p><div class="summary"><div class="k">Birdwatch</div><div class="v" id="sumDevice"></div><div class="k">Server</div><div class="v" id="sumServer"></div><div class="k">Active hours</div><div class="v" id="sumHours"></div><div class="k">Survival mode</div><div class="v" id="sumSurvival"></div></div><div class="modal-actions"><button id="cancelReview" class="secondary" type="button">Back</button><button id="confirmSave" type="button">Save & restart</button></div></div></div><script>
const id=document.getElementById('device_id'), preview=document.getElementById('id_preview');
function cleanId(v){let out=v.trim().replace(/[^A-Za-z0-9_-]/g,'-').replace(/^[-_]+/,'').slice(0,64);return out}
function updateId(){const cleaned=cleanId(id.value);if(id.value!==cleaned)id.value=cleaned;preview.textContent=cleaned?('ID: '+cleaned):''}
id.addEventListener('input',updateId);id.addEventListener('blur',updateId);updateId();
const form=document.getElementById('setupForm'),modal=document.getElementById('reviewModal');
const val=n=>form.elements[n]?form.elements[n].value:'';
function hour(v){v=parseInt(v||0,10);return String(v).padStart(2,'0')+':00'}
document.getElementById('reviewBtn').addEventListener('click',()=>{
  updateId(); if(!form.reportValidity())return;
  document.getElementById('sumDevice').textContent=(val('device_name')||val('device_id'))+' ('+val('device_id')+')';
  document.getElementById('sumServer').textContent='http://'+val('server_ip')+':'+val('server_port');
  document.getElementById('sumHours').textContent=hour(val('active_start'))+' – '+hour(val('active_end'));
  document.getElementById('sumSurvival').textContent='Enter < '+Number(val('survival_enter')).toFixed(2)+' V · Exit ≥ '+Number(val('survival_exit')).toFixed(2)+' V · Recheck '+val('survival_recheck_min')+' min';
  modal.classList.add('open');
});
document.getElementById('cancelReview').addEventListener('click',()=>modal.classList.remove('open'));
document.getElementById('confirmSave').addEventListener('click',()=>form.submit());
modal.addEventListener('click',e=>{if(e.target===modal)modal.classList.remove('open')});
</script></body></html>)HTML";
  return p;
}

void startConfigPortal(unsigned long windowMs, bool indefinite) {
  String suffix = config.deviceId.length() ? config.deviceId : String((uint32_t)(ESP.getEfuseMac() & 0xFFFFFF), HEX);
  String apName = "Birdwatch-Setup-" + suffix;
  WiFi.mode(WIFI_AP_STA);
  WiFi.softAP(apName.c_str());
  IPAddress apIp = WiFi.softAPIP();
  dnsServer.start(DNS_PORT, "*", apIp);

  webServer.on("/", HTTP_GET, []() { webServer.send(200, "text/html; charset=utf-8", portalPage()); });
  webServer.on("/save", HTTP_POST, []() {
    saveConfigFromPortal();
    portalSaved = true;
    webServer.send(200, "text/html; charset=utf-8", R"HTML(<html><body style="font-family:system-ui;background:#07100c;color:#edf7ef;padding:24px"><h2>Saved</h2><p>Birdwatch is restarting...</p></body></html>)HTML");
  });
  webServer.onNotFound([]() { webServer.sendHeader("Location", "/", true); webServer.send(302, "text/plain", ""); });
  webServer.begin();

  Serial.printf("Config portal: SSID=%s, http://%s\n", apName.c_str(), apIp.toString().c_str());
  unsigned long started = millis();
  while (indefinite || millis() - started < windowMs) {
    dnsServer.processNextRequest();
    webServer.handleClient();
    if (portalSaved) {
      delay(800);
      ESP.restart();
    }
    delay(5);
  }
  webServer.stop();
  dnsServer.stop();
  WiFi.softAPdisconnect(true);
  WiFi.mode(WIFI_OFF);
}

// -------------------------
// INA219 / power
// -------------------------
int batteryPercentFromVoltage(float v) {
  if (v >= 4.20) return 100;
  if (v >= 4.15) return 95;
  if (v >= 4.10) return 90;
  if (v >= 4.05) return 85;
  if (v >= 4.00) return 80;
  if (v >= 3.95) return 70;
  if (v >= 3.90) return 60;
  if (v >= 3.85) return 50;
  if (v >= 3.80) return 40;
  if (v >= 3.75) return 30;
  if (v >= 3.70) return 20;
  if (v >= 3.60) return 10;
  if (v >= 3.50) return 5;
  return 0;
}

bool initIna219() {
  Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN);
  delay(20);
  if (!ina219.begin(&Wire)) {
    Serial.println("INA219 not found");
    inaReady = false;
    return false;
  }
  ina219.setCalibration_32V_1A();
  ina219.powerSave(false);
  inaReady = true;
  return true;
}

PowerInfo readPowerInfo() {
  PowerInfo p{};
  p.valid = false;
  p.chargeState = "unknown";
  if (!inaReady) return p;

  const int samples = 5;
  float v = 0, current = 0;
  for (int i = 0; i < samples; i++) {
    v += ina219.getBusVoltage_V();          // VIN- relative to GND = BMS/battery side
    current += ina219.getCurrent_mA();
    delay(15);
  }
  v /= samples;
  current = (current / samples) * config.inaCurrentSign;

  if (!isfinite(v) || v < 2.0f || v > 5.0f || !isfinite(current)) return p;
  p.valid = true;
  p.batteryVoltage = v;
  p.batteryPercent = batteryPercentFromVoltage(v);
  p.currentMa = current;
  p.powerMw = v * current; // V * mA = mW, preserving the current direction sign
  if (current > 5.0f) p.chargeState = "charging";
  else if (current < -5.0f) p.chargeState = "discharging";
  else p.chargeState = "idle";
  return p;
}

void printPowerInfo(const PowerInfo &p) {
  if (!p.valid) { Serial.println("Power: invalid INA219 measurement"); return; }
  Serial.printf("Battery: %.3f V / %d %% | current: %.1f mA | power: %.1f mW | %s\n",
                p.batteryVoltage, p.batteryPercent, p.currentMa, p.powerMw, p.chargeState.c_str());
}

// -------------------------
// WiFi / time
// -------------------------
bool connectWiFi() {
  if (WiFi.status() == WL_CONNECTED) return true;
  WiFi.mode(WIFI_STA);
  WiFi.begin(config.wifiSsid.c_str(), config.wifiPassword.c_str());
  unsigned long start = millis();
  unsigned long timeoutMs = (unsigned long)config.wifiTimeoutSeconds * 1000UL;
  while (WiFi.status() != WL_CONNECTED && millis() - start < timeoutMs) delay(150);
  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("WiFi OK: %s RSSI=%d\n", WiFi.localIP().toString().c_str(), WiFi.RSSI());
    return true;
  }
  Serial.println("WiFi timeout");
  WiFi.disconnect(true);
  WiFi.mode(WIFI_OFF);
  return false;
}

void disconnectWiFi() {
  WiFi.disconnect(true);
  WiFi.mode(WIFI_OFF);
  delay(30);
}

bool systemTimeValid() {
  time_t now = time(nullptr);
  return now > 1704067200; // > 2024-01-01
}

bool syncTimeIfNeeded() {
  if (systemTimeValid()) return true;
  if (!connectWiFi()) return false;
  configTzTime(config.timezone.c_str(), config.ntpServer.c_str());
  struct tm t;
  bool ok = getLocalTime(&t, 7000);
  if (!ok) Serial.println("NTP sync mislukt");
  return ok;
}

bool getCurrentTime(struct tm &t) {
  if (!systemTimeValid() && !syncTimeIfNeeded()) return false;
  return getLocalTime(&t, 1000);
}

bool withinActiveHours(const struct tm &t) {
  int h = t.tm_hour;
  if (config.activeStartHour == config.activeEndHour) return true;
  if (config.activeStartHour < config.activeEndHour)
    return h >= config.activeStartHour && h < config.activeEndHour;
  return h >= config.activeStartHour || h < config.activeEndHour; // over-midnight support
}

uint64_t secondsUntilHour(const struct tm &t, uint8_t targetHour) {
  struct tm target = t;
  target.tm_hour = targetHour;
  target.tm_min = 0;
  target.tm_sec = 0;
  struct tm nowCopy = t;
  time_t nowEpoch = mktime(&nowCopy);
  time_t targetEpoch = mktime(&target);
  if (targetEpoch <= nowEpoch) targetEpoch += 24 * 3600;
  return max((time_t)60, targetEpoch - nowEpoch);
}

// -------------------------
// Camera
// -------------------------
bool initCamera() {
  camera_config_t c{};
  c.ledc_channel = LEDC_CHANNEL_0; c.ledc_timer = LEDC_TIMER_0;
  c.pin_d0 = Y2_GPIO_NUM; c.pin_d1 = Y3_GPIO_NUM; c.pin_d2 = Y4_GPIO_NUM; c.pin_d3 = Y5_GPIO_NUM;
  c.pin_d4 = Y6_GPIO_NUM; c.pin_d5 = Y7_GPIO_NUM; c.pin_d6 = Y8_GPIO_NUM; c.pin_d7 = Y9_GPIO_NUM;
  c.pin_xclk = XCLK_GPIO_NUM; c.pin_pclk = PCLK_GPIO_NUM; c.pin_vsync = VSYNC_GPIO_NUM; c.pin_href = HREF_GPIO_NUM;
  c.pin_sccb_sda = SIOD_GPIO_NUM; c.pin_sccb_scl = SIOC_GPIO_NUM; c.pin_pwdn = PWDN_GPIO_NUM; c.pin_reset = RESET_GPIO_NUM;
  c.xclk_freq_hz = 20000000; c.pixel_format = PIXFORMAT_JPEG;
  if (psramFound()) { c.frame_size = FRAMESIZE_UXGA; c.jpeg_quality = 12; c.fb_count = 1; c.grab_mode = CAMERA_GRAB_WHEN_EMPTY; }
  else { c.frame_size = FRAMESIZE_VGA; c.jpeg_quality = 12; c.fb_count = 1; c.grab_mode = CAMERA_GRAB_WHEN_EMPTY; }
  esp_err_t err = esp_camera_init(&c);
  if (err != ESP_OK) { Serial.printf("Camera init fout 0x%x\n", err); return false; }
  sensor_t *s = esp_camera_sensor_get();
  if (s) {
    s->set_brightness(s, 0); s->set_contrast(s, 1); s->set_saturation(s, 1); s->set_sharpness(s, 1);
    s->set_denoise(s, 1); s->set_quality(s, 12); s->set_gain_ctrl(s, 1); s->set_exposure_ctrl(s, 1);
    s->set_whitebal(s, 1); s->set_awb_gain(s, 1); s->set_aec2(s, 1); s->set_ae_level(s, -1);
    s->set_hmirror(s, config.cameraHMirror ? 1 : 0);
    s->set_vflip(s, config.cameraVFlip ? 1 : 0);
  }
  return true;
}

// -------------------------
// Server communication
// -------------------------
bool sendStatus(const String &mode, const PowerInfo &p) {
  if (!connectWiFi()) return false;
  HTTPClient http; WiFiClient client;
  String url = baseServerUrl() + "/api/v1/status";
  http.begin(client, url);
  http.addHeader("Content-Type", "application/json");
  String body = "{";
  body += "\"device_id\":\"" + jsonEscape(config.deviceId) + "\",";
  body += "\"firmware_version\":\"" BIRDWATCH_FIRMWARE_VERSION "\",";
  body += "\"device_name\":\"" + jsonEscape(config.deviceName) + "\",";
  body += "\"power_mode\":\"" + mode + "\",";
  if (p.valid) {
    body += "\"battery_voltage\":" + String(p.batteryVoltage, 3) + ",";
    body += "\"battery_percent\":" + String(p.batteryPercent) + ",";
    body += "\"battery_current_ma\":" + String(p.currentMa, 1) + ",";
    body += "\"battery_power_mw\":" + String(p.powerMw, 1) + ",";
    body += "\"charge_state\":\"" + p.chargeState + "\",";
  }
  body += "\"rssi\":" + String(WiFi.RSSI()) + ",";
  body += "\"esp_temp_c\":" + String(readEspTempC(), 1) + ",";
  body += "\"wake_reason\":\"" + wakeReasonString() + "\"}";
  int code = http.POST(body);
  Serial.printf("Status HTTP: %d\n", code);
  http.end();
  return code == 200;
}

bool uploadPhoto(camera_fb_t *fb, const PowerInfo &p) {
  if (!connectWiFi()) return false;
  HTTPClient http; WiFiClient client;
  String url = baseServerUrl() + "/api/v1/upload";
  http.begin(client, url);
  http.addHeader("Content-Type", "image/jpeg");
  http.addHeader("X-Birdwatch-ID", config.deviceId);
  http.addHeader("X-Birdwatch-Firmware", BIRDWATCH_FIRMWARE_VERSION);
  http.addHeader("X-Birdwatch-Name", config.deviceName);
  if (p.valid) {
    http.addHeader("X-Battery-Voltage", String(p.batteryVoltage, 3));
    http.addHeader("X-Battery-Percent", String(p.batteryPercent));
    http.addHeader("X-Battery-Current-Ma", String(p.currentMa, 1));
    http.addHeader("X-Battery-Power-Mw", String(p.powerMw, 1));
    http.addHeader("X-Charge-State", p.chargeState);
  }
  int code = http.POST(fb->buf, fb->len);
  Serial.printf("Upload HTTP: %d\n", code);
  http.end();
  return code == 200;
}

// -------------------------
// PIR / sleep
// -------------------------
void initPirAwakePin() {
  // EXT0 leaves the pad configured as RTC IO after deep-sleep wake.
  // Explicitly return it to normal GPIO mode before digitalRead().
  rtc_gpio_deinit(GPIO_NUM_13);
  pinMode(PIR_PIN, INPUT);
  delay(5);
}

bool pirStableHigh() {
  uint8_t high = 0;
  for (uint8_t i = 0; i < PIR_STABLE_CHECKS; i++) {
    if (digitalRead(PIR_PIN) == HIGH) high++;
    delay(PIR_STABLE_INTERVAL_MS);
  }
  Serial.printf("PIR validatie: %u/%u HIGH\n", high, PIR_STABLE_CHECKS);
  return high >= PIR_MIN_HIGH_COUNT;
}

bool pirStableLow() {
  for (uint8_t i = 0; i < PIR_LOW_STABLE_CHECKS; i++) {
    if (digitalRead(PIR_PIN) != LOW) return false;
    delay(PIR_LOW_STABLE_INTERVAL_MS);
  }
  return true;
}

bool waitForPirClear() {
  unsigned long start = millis();
  while (millis() - start < PIR_CLEAR_TIMEOUT_MS) {
    if (pirStableLow()) {
      delay(PIR_REARM_GUARD_MS);
      if (digitalRead(PIR_PIN) == LOW) return true;
    }
    delay(50);
  }
  return false;
}

void preparePirPinForSleep() {
  // GPIO13 is RTC-capable and is used by EXT0.
  pinMode(PIR_PIN, INPUT);
  rtc_gpio_pullup_dis(GPIO_NUM_13);
  rtc_gpio_pulldown_en(GPIO_NUM_13);
}

void powerDownIna() {
  if (inaReady) ina219.powerSave(true);
}

void timerSleep(uint64_t seconds) {
  powerDownIna();
  esp_sleep_disable_wakeup_source(ESP_SLEEP_WAKEUP_ALL);
  esp_sleep_enable_timer_wakeup(seconds * 1000000ULL);
  preparePirPinForSleep();
  Serial.printf("Deep sleep timer: %llu s\n", seconds);
  delay(100);
  esp_deep_sleep_start();
}

void daytimeSleep(const struct tm *timeInfo) {
  // IMPORTANT: never arm EXT0 while PIR is still HIGH; that can cause an
  // immediate wake/reboot loop. First wait until the sensor is stably LOW.
  initPirAwakePin();

  if (!waitForPirClear()) {
    Serial.println("PIR remains HIGH; EXT0 not armed yet. Short timer retry.");
    timerSleep(PIR_REARM_RETRY_SECONDS);
  }

  powerDownIna();
  preparePirPinForSleep();
  esp_sleep_disable_wakeup_source(ESP_SLEEP_WAKEUP_ALL);
  esp_sleep_enable_ext0_wakeup(GPIO_NUM_13, WAKEUP_LEVEL);
  if (timeInfo != nullptr) {
    uint64_t untilEnd = secondsUntilHour(*timeInfo, config.activeEndHour);
    esp_sleep_enable_timer_wakeup(untilEnd * 1000000ULL); // guarantees transition to night mode
  }
  Serial.printf("Deep sleep: PIR armed (GPIO13=%d) + dag-eindtimer\n", digitalRead(PIR_PIN));
  delay(100);
  esp_deep_sleep_start();
}

void enterSurvival(const PowerInfo &p) {
  survivalActive = true;
  Serial.println("Survival mode");
  sendStatus("survival", p);
  disconnectWiFi();
  timerSleep(config.survivalRecheckSeconds);
}

// -------------------------
// Main
// -------------------------
void setup() {
  Serial.begin(115200);
  delay(400);
  deepSleepBootCount++;
  loadConfig();
  initPirAwakePin();
  const esp_sleep_wakeup_cause_t wakeCause = esp_sleep_get_wakeup_cause();
  Serial.printf("\nBirdwatch 1.0.0 | wake=%s | boot=%lu | PIR=%d\n", wakeReasonString().c_str(), (unsigned long)deepSleepBootCount, digitalRead(PIR_PIN));

  // First-time setup: keep the portal active until a valid configuration is saved.
  if (!configIsUsable()) {
    startConfigPortal(0, true);
  }

  // Later wijzigen zonder extra knop/hardware: bij een echte reset/power-on komt AP 60 s beschikbaar.
  // Deep-sleep wakes skip the portal so no energy is wasted on configuration mode.
  if (isColdBoot()) {
    Serial.println("Cold boot: configuration portal available for 60 seconds");
    startConfigPortal(COLD_BOOT_CONFIG_WINDOW_MS, false);
  }

  initIna219();
  PowerInfo power = readPowerInfo();
  printPowerInfo(power);

  if (power.valid && power.batteryVoltage < config.survivalEnterVoltage) enterSurvival(power);
  if (survivalActive) {
    if (!power.valid || power.batteryVoltage < config.survivalExitVoltage) enterSurvival(power);
    Serial.println("Survival herstelgrens gehaald");
    survivalActive = false;
  }

  struct tm nowTm;
  bool timeOk = getCurrentTime(nowTm);
  if (timeOk && !withinActiveHours(nowTm)) {
    uint64_t untilStart = secondsUntilHour(nowTm, config.activeStartHour);
    Serial.println("Outside active hours; PIR wake is disabled at night");
    disconnectWiFi();
    timerSleep(untilStart);
  }

  // A timer wake during active hours usually marks the end of a night/survival check.
  // Never take a photo without a confirmed PIR trigger.
  if (wakeCause == ESP_SLEEP_WAKEUP_TIMER) {
    if (timeOk) daytimeSleep(&nowTm);
    else daytimeSleep(nullptr);
  }

  // PIR optimization:
  // - EXT0 wake: accept immediately. The hardware wake event is the trigger.
  //   Waiting 1.5 s + requiring a long HIGH pulse can miss real birds.
  // - Cold boot/reset: keep the old filtered behavior to avoid a random
  //   startup HIGH causing a photo.
  bool pirTriggered = false;
  if (wakeCause == ESP_SLEEP_WAKEUP_EXT0) {
    pirTriggered = true;
    Serial.println("PIR trigger bevestigd via EXT0 wake");
  } else {
    delay(PIR_COLD_BOOT_SETTLE_MS);
    if (digitalRead(PIR_PIN) == HIGH) {
      pirTriggered = pirStableHigh();
    }
  }

  if (pirTriggered) {
    // Recheck before camera initialization so night photos remain impossible.
    if (timeOk && !withinActiveHours(nowTm)) {
      timerSleep(secondsUntilHour(nowTm, config.activeStartHour));
    }

    power = readPowerInfo();
    printPowerInfo(power);
    if (power.valid && power.batteryVoltage < config.survivalEnterVoltage) enterSurvival(power);

    if (initCamera()) {
      camera_fb_t *fb = esp_camera_fb_get();
      if (fb) {
        bool uploadOk = uploadPhoto(fb, power);
        Serial.printf("Foto %s (%u bytes)\n", uploadOk ? "geupload" : "upload mislukt", (unsigned)fb->len);
        esp_camera_fb_return(fb);
        // Send status during the same wake; no separate telemetry wake is required.
        sendStatus("normal", power);
      } else {
        Serial.println("Camera capture mislukt");
        sendStatus("normal", power);
      }
    } else {
      sendStatus("normal", power);
    }
    disconnectWiFi();
  } else {
    Serial.println("No stable PIR trigger");
  }

  // daytimeSleep() waits for a stable LOW and only then arms EXT0.

  // Tijd kan na WiFi/NTP inmiddels geldig zijn geworden.
  if (!timeOk) timeOk = getCurrentTime(nowTm);
  disconnectWiFi();
  if (timeOk) daytimeSleep(&nowTm);
  else daytimeSleep(nullptr);
}

void loop() {}
