/*
  ESP32-CAM cloud firmware (AI-Thinker board)

  What it does
  - First power-up / no known Wi-Fi: it creates its own Wi-Fi "ESP32CAM-Setup". Join it with a phone,
    pick your hotspot, type its password and the 6-character pairing code shown in the app.
  - It remembers up to 3 networks and joins whichever one is in range.
  - After pairing it pushes JPEG pictures to the server over HTTPS:
      * every few seconds while nobody is watching (saves mobile data),
      * several per second while someone has the live view open (the server tells it which).
  - If the server says "unknown device" (camera removed / re-paired in the app) it forgets its
    pairing and shows the setup page again.

  Arduino IDE settings: board "AI Thinker ESP32-CAM", partition scheme "Huge APP (3MB No OTA)",
  PSRAM "Enabled", esp32 board package 2.0.17.

  TLS note: the connection is encrypted, but for the demo the server certificate is NOT verified
  (tls.setInsecure()). For a real deployment, embed the CA certificate and use tls.setCACert().
*/

#include "esp_camera.h"
#include <WiFi.h>
#include <WebServer.h>
#include <DNSServer.h>
#include <Preferences.h>
#include <HTTPClient.h>
#include <WiFiClientSecure.h>
#include "soc/soc.h"
#include "soc/rtc_cntl_reg.h"

// ------------------------------- settings -------------------------------
#define DEFAULT_SERVER "esp32secure.duckdns.org"
#define AP_NAME "ESP32CAM-Setup"
#define MAX_NETS 3
#define CONNECT_TIMEOUT_MS 15000
#define PORTAL_RETRY_MS 180000UL  // setup page: after this long, retry the saved networks
#define LED_PIN 33                // small red LED on the board, lit when pin is LOW
#define FLASH_PIN 4               // bright white flash LED, kept off

// AI-Thinker ESP32-CAM pin map
#define PWDN_GPIO_NUM 32
#define RESET_GPIO_NUM -1
#define XCLK_GPIO_NUM 0
#define SIOD_GPIO_NUM 26
#define SIOC_GPIO_NUM 27
#define Y9_GPIO_NUM 35
#define Y8_GPIO_NUM 34
#define Y7_GPIO_NUM 39
#define Y6_GPIO_NUM 36
#define Y5_GPIO_NUM 21
#define Y4_GPIO_NUM 19
#define Y3_GPIO_NUM 18
#define Y2_GPIO_NUM 5
#define VSYNC_GPIO_NUM 25
#define HREF_GPIO_NUM 23
#define PCLK_GPIO_NUM 22

Preferences prefs;
WebServer web(80);
DNSServer dns;
WiFiClientSecure tls;

String server, devId, devKey, pendingCode;

// ------------------------------- small helpers -------------------------------
void led(bool on) { digitalWrite(LED_PIN, on ? LOW : HIGH); }

String getPref(const String &k) {
  prefs.begin("cam", true);
  String v = prefs.getString(k.c_str(), "");
  prefs.end();
  return v;
}

void setPref(const String &k, const String &v) {
  prefs.begin("cam", false);
  prefs.putString(k.c_str(), v);
  prefs.end();
}

void loadConfig() {
  prefs.begin("cam", true);
  server = prefs.getString("server", DEFAULT_SERVER);
  devId = prefs.getString("did", "");
  devKey = prefs.getString("dkey", "");
  pendingCode = prefs.getString("pcode", "");
  prefs.end();
}

String htmlEscape(String s) {
  s.replace("&", "&amp;");
  s.replace("<", "&lt;");
  s.replace(">", "&gt;");
  s.replace("'", "&#39;");
  s.replace("\"", "&quot;");
  return s;
}

// Reads "key":"value" out of a small JSON reply (enough for our server's replies).
String jsonStr(const String &body, const char *key) {
  String pat = String("\"") + key + "\":\"";
  int p = body.indexOf(pat);
  if (p < 0) return "";
  p += pat.length();
  int e = body.indexOf('"', p);
  if (e < 0) return "";
  return body.substring(p, e);
}

// ------------------------------- saved Wi-Fi networks -------------------------------
int netCount() {
  int n = 0;
  for (int i = 0; i < MAX_NETS; i++)
    if (getPref("s" + String(i)).length()) n++;
  return n;
}

void addNetwork(const String &ssid, const String &pass) {
  int slot = -1;
  for (int i = 0; i < MAX_NETS; i++)
    if (getPref("s" + String(i)) == ssid) slot = i;  // same name: update its password
  if (slot < 0) {
    for (int i = 0; i < MAX_NETS && slot < 0; i++)
      if (getPref("s" + String(i)).length() == 0) slot = i;  // first empty slot
  }
  if (slot < 0) {  // all full: overwrite the oldest, round-robin
    prefs.begin("cam", true);
    slot = prefs.getInt("next", 0) % MAX_NETS;
    prefs.end();
    prefs.begin("cam", false);
    prefs.putInt("next", (slot + 1) % MAX_NETS);
    prefs.end();
  }
  setPref("s" + String(slot), ssid);
  setPref("p" + String(slot), pass);
}

bool waitConnected(uint32_t ms) {
  uint32_t t = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t < ms) delay(250);
  return WiFi.status() == WL_CONNECTED;
}

// Tries saved networks, the ones currently in range (strongest first) before the rest.
bool connectKnown() {
  WiFi.mode(WIFI_STA);
  int found = WiFi.scanNetworks();
  int idx[MAX_NETS], rssi[MAX_NETS], count = 0;
  for (int i = 0; i < MAX_NETS; i++) {
    String s = getPref("s" + String(i));
    if (!s.length()) continue;
    int r = -999;
    for (int j = 0; j < found; j++)
      if (WiFi.SSID(j) == s && WiFi.RSSI(j) > r) r = WiFi.RSSI(j);
    idx[count] = i;
    rssi[count] = r;
    count++;
  }
  WiFi.scanDelete();
  for (int a = 0; a < count; a++)  // sort, strongest first
    for (int b = a + 1; b < count; b++)
      if (rssi[b] > rssi[a]) {
        int t = idx[a]; idx[a] = idx[b]; idx[b] = t;
        t = rssi[a]; rssi[a] = rssi[b]; rssi[b] = t;
      }
  for (int k = 0; k < count; k++) {
    String s = getPref("s" + String(idx[k])), p = getPref("p" + String(idx[k]));
    Serial.println("Joining " + s);
    WiFi.disconnect();
    WiFi.begin(s.c_str(), p.c_str());
    if (waitConnected(CONNECT_TIMEOUT_MS)) {
      Serial.println("Connected, IP " + WiFi.localIP().toString());
      return true;
    }
  }
  return false;
}

// ------------------------------- camera -------------------------------
bool initCamera() {
  camera_config_t c = {};
  c.ledc_channel = LEDC_CHANNEL_0;
  c.ledc_timer = LEDC_TIMER_0;
  c.pin_d0 = Y2_GPIO_NUM;
  c.pin_d1 = Y3_GPIO_NUM;
  c.pin_d2 = Y4_GPIO_NUM;
  c.pin_d3 = Y5_GPIO_NUM;
  c.pin_d4 = Y6_GPIO_NUM;
  c.pin_d5 = Y7_GPIO_NUM;
  c.pin_d6 = Y8_GPIO_NUM;
  c.pin_d7 = Y9_GPIO_NUM;
  c.pin_xclk = XCLK_GPIO_NUM;
  c.pin_pclk = PCLK_GPIO_NUM;
  c.pin_vsync = VSYNC_GPIO_NUM;
  c.pin_href = HREF_GPIO_NUM;
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  c.pin_sccb_sda = SIOD_GPIO_NUM;  // esp32 package 3.x names
  c.pin_sccb_scl = SIOC_GPIO_NUM;
#else
  c.pin_sscb_sda = SIOD_GPIO_NUM;  // esp32 package 2.x names
  c.pin_sscb_scl = SIOC_GPIO_NUM;
#endif
  c.pin_pwdn = PWDN_GPIO_NUM;
  c.pin_reset = RESET_GPIO_NUM;
  c.xclk_freq_hz = 20000000;
  c.pixel_format = PIXFORMAT_JPEG;
  c.grab_mode = CAMERA_GRAB_LATEST;
  if (psramFound()) {
    c.frame_size = FRAMESIZE_VGA;  // 640x480
    c.jpeg_quality = 12;           // 10 = best, 63 = worst/smallest
    c.fb_count = 2;
  } else {
    c.frame_size = FRAMESIZE_QVGA;
    c.jpeg_quality = 15;
    c.fb_count = 1;
  }
  if (esp_camera_init(&c) != ESP_OK) return false;
  for (int i = 0; i < 2; i++) {  // first frames after start-up are dark: throw them away
    camera_fb_t *fb = esp_camera_fb_get();
    if (fb) esp_camera_fb_return(fb);
  }
  return true;
}

// ------------------------------- server calls -------------------------------
// 1 = paired, 0 = server refused the code, -1 = could not reach the server (try again later)
int claimCode(const String &code, String &msg) {
  HTTPClient http;
  http.setTimeout(15000);
  if (!http.begin(tls, "https://" + server + "/device/claim")) {
    msg = "Could not start connection";
    return -1;
  }
  http.addHeader("Content-Type", "application/json");
  int c = http.POST("{\"code\":\"" + code + "\"}");
  String body = c > 0 ? http.getString() : "";
  http.end();
  if (c == 200) {
    String id = jsonStr(body, "device_id"), key = jsonStr(body, "device_key");
    if (id.length() && key.length()) {
      setPref("did", id);
      setPref("dkey", key);
      setPref("pcode", "");
      devId = id;
      devKey = key;
      return 1;
    }
    msg = "Unexpected reply from the server";
    return -1;
  }
  if (c == 400) { msg = "Pairing code is wrong or expired. Get a new one in the app."; return 0; }
  if (c == 429) { msg = "Too many attempts. Wait a few minutes and try again."; return 0; }
  msg = "Server not reachable (code " + String(c) + ")";
  return -1;
}

// Returns the number of ms to wait before the next picture, or -1 if this upload failed.
int uploadFrame() {
  camera_fb_t *fb = esp_camera_fb_get();
  if (!fb) return -1;
  int next = -1;
  bool unknownDevice = false;
  HTTPClient http;
  http.setReuse(true);
  http.setTimeout(15000);
  if (http.begin(tls, "https://" + server + "/device/frame")) {
    http.addHeader("Content-Type", "image/jpeg");
    http.addHeader("X-Device-Id", devId);
    http.addHeader("X-Device-Key", devKey);
    int code = http.POST(fb->buf, fb->len);
    if (code == 200) {
      String body = http.getString();
      int p = body.indexOf("\"next_ms\":");
      next = p >= 0 ? body.substring(p + 10).toInt() : 5000;
      if (next < 100) next = 100;
      if (next > 60000) next = 60000;
    } else if (code == 401) {
      unknownDevice = true;
    } else {
      Serial.println("Upload failed, HTTP " + String(code));
    }
    http.end();
  }
  esp_camera_fb_return(fb);
  if (unknownDevice) {  // removed or re-paired in the app: forget the pairing, ask for a new code
    setPref("did", "");
    setPref("dkey", "");
    setPref("err", "This camera was disconnected in the app. Enter a new pairing code.");
    ESP.restart();
  }
  return next;
}

// ------------------------------- setup page (captive portal) -------------------------------
void redirectHome() {
  web.sendHeader("Location", String("http://") + WiFi.softAPIP().toString() + "/");
  web.send(302, "text/plain", "");
}

void handleRoot() {
  String err = getPref("err");
  if (err.length()) setPref("err", "");
  int n = WiFi.scanNetworks();
  String h = F("<!doctype html><html><head><meta name=viewport content='width=device-width,initial-scale=1'>"
               "<title>Camera setup</title><style>body{font-family:sans-serif;max-width:420px;margin:20px auto;"
               "padding:0 12px}input,button{width:100%;padding:10px;margin:6px 0;font-size:16px;box-sizing:border-box}"
               ".e{color:#b00}small{color:#555}</style></head><body><h2>Camera setup</h2>");
  if (err.length()) h += "<p class=e>" + htmlEscape(err) + "</p>";
  h += "<p><small>Paired with server: <b>" + String(devId.length() ? "yes" : "no") + "</b>. Saved networks: <b>" +
       String(netCount()) + "</b></small></p>";
  h += F("<form method=post action=/save><datalist id=nets>");
  for (int i = 0; i < n; i++) h += "<option value='" + htmlEscape(WiFi.SSID(i)) + "'>";
  WiFi.scanDelete();
  h += F("</datalist><label>Wi-Fi / hotspot name (2.4 GHz)</label>"
         "<input name=ssid list=nets placeholder='leave empty to keep saved networks' autocapitalize=none>"
         "<label>Wi-Fi password</label><input name=pass type=password placeholder='hotspot password'>");
  if (devId.length() == 0)
    h += F("<label>Pairing code from the app</label><input name=code maxlength=6 autocapitalize=characters "
           "placeholder='e.g. XVSAP9'>");
  h += "<details><summary>Advanced</summary><label>Server</label><input name=server value='" + htmlEscape(server) +
       "'></details><button type=submit>Save and restart</button></form>"
       "<p><small>If your hotspot is off, save anyway, then switch it on: the camera joins it after restarting.</small></p>"
       "<form method=post action=/reset onsubmit=\"return confirm('Forget all networks and the pairing?')\">"
       "<button type=submit>Forget everything</button></form></body></html>";
  web.send(200, "text/html", h);
}

void handleSave() {
  String ssid = web.arg("ssid"), pass = web.arg("pass"), code = web.arg("code"), srv = web.arg("server");
  ssid.trim();
  code.trim();
  code.toUpperCase();
  srv.trim();
  srv.replace("https://", "");
  srv.replace("http://", "");
  if (srv.endsWith("/")) srv.remove(srv.length() - 1);
  if (ssid.length() == 0 && code.length() == 0) {
    setPref("err", "Enter a network name and/or a pairing code.");
    redirectHome();
    return;
  }
  if (devId.length() == 0 && code.length() == 0 && netCount() == 0) {
    setPref("err", "A pairing code is needed.");
    redirectHome();
    return;
  }
  if (srv.length() && srv != server) setPref("server", srv);
  if (ssid.length()) addNetwork(ssid, pass);
  if (code.length() && devId.length() == 0) setPref("pcode", code);
  web.send(200, "text/html",
           F("<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'>"
             "<body style='font-family:sans-serif;max-width:420px;margin:20px auto'><h2>Saved</h2>"
             "<p>The camera is restarting. Switch your hotspot on if it is off. The app shows the camera "
             "as online after about a minute.</p></body>"));
  delay(2500);
  ESP.restart();
}

void handleReset() {
  prefs.begin("cam", false);
  prefs.clear();
  prefs.end();
  web.send(200, "text/html", F("<!doctype html><body style='font-family:sans-serif'>Cleared. Restarting."));
  delay(1500);
  ESP.restart();
}

// Runs the setup page. autoRetry=true: restart after a few minutes to try the saved networks again.
void runPortal(bool autoRetry) {
  Serial.println("Starting setup page: join Wi-Fi " AP_NAME);
  WiFi.mode(WIFI_AP_STA);  // keeps an existing connection if there is one
  WiFi.softAP(AP_NAME);
  dns.start(53, "*", WiFi.softAPIP());
  web.on("/", handleRoot);
  web.on("/save", HTTP_POST, handleSave);
  web.on("/reset", HTTP_POST, handleReset);
  web.onNotFound(redirectHome);
  web.begin();
  uint32_t start = millis();
  while (true) {
    dns.processNextRequest();
    web.handleClient();
    led((millis() / 250) % 2);  // fast blink = waiting for setup
    if (autoRetry && netCount() > 0 && millis() - start > PORTAL_RETRY_MS) ESP.restart();
    delay(2);
  }
}

// ------------------------------- main -------------------------------
int failStreak = 0;
uint32_t nextAt = 0;

void setup() {
  WRITE_PERI_REG(RTC_CNTL_BROWN_OUT_REG, 0);  // avoid reboot loops on weak USB power
  Serial.begin(115200);
  pinMode(LED_PIN, OUTPUT);
  led(false);
  pinMode(FLASH_PIN, OUTPUT);
  digitalWrite(FLASH_PIN, LOW);
  loadConfig();
  tls.setInsecure();  // demo only, see note at the top

  if (!initCamera()) {
    Serial.println("Camera init failed, restarting");
    delay(3000);
    ESP.restart();
  }

  if (netCount() == 0) runPortal(false);
  if (!connectKnown()) {
    setPref("err", "Could not join any saved network. Check the hotspot is on, or enter it again.");
    runPortal(true);
  }

  if (devId.length() == 0) {  // connected but not paired yet
    if (pendingCode.length() == 0) runPortal(false);
    String msg;
    int r = -1;
    for (int i = 0; i < 3 && r < 0; i++) {
      r = claimCode(pendingCode, msg);
      if (r < 0) delay(2000);
    }
    if (r == 0) {
      setPref("pcode", "");
      setPref("err", msg);
      runPortal(false);
    } else if (r < 0) {
      setPref("err", msg);
      runPortal(true);
    }
  }
  Serial.println("Paired as " + devId + ", sending pictures to " + server);
  led(true);
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) {
    if (!connectKnown() && ++failStreak >= 2) ESP.restart();  // restart lands on the setup page if needed
    return;
  }
  if ((int32_t)(millis() - nextAt) < 0) {
    delay(10);
    return;
  }
  uint32_t t0 = millis();
  int wait = uploadFrame();
  if (wait < 0) {
    wait = 5000;
    if (++failStreak >= 20) ESP.restart();
  } else {
    failStreak = 0;
    led(false);  // short blink = picture delivered
    delay(30);
    led(true);
  }
  nextAt = t0 + wait;
}
