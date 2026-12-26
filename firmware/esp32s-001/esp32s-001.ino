/*
  MySensor ESP32 temperature/humidity node

  Behavior follows README.md:
  - Sample every 60 seconds.
  - Keep readings in RTC memory during Deep Sleep.
  - POST buffered readings to the Cloudflare Worker every 60 minutes,
    or immediately when the BOOT button wakes the board.
  - Keep buffered readings unless the Worker confirms the full batch.
  - Retry a failed scheduled upload after another 60 minutes.

  Fill the blank settings below before uploading. Do not commit real tokens.
*/

#include <Wire.h>
#include <WiFi.h>
#include <WiFiMulti.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <time.h>
#include <math.h>
#include <esp_sleep.h>
#include "private_config.h"

WiFiMulti wifiMulti;
bool wifiNetworksAdded = false;

// ---------------------------- User settings ----------------------------

// This is the Worker URL currently used by worker/csv_upload.py.
const char WORKER_URL[] = "https://dev.ainoland.com/api/readings";

// For the user's NodeMCU-32 / classic ESP32 wiring. Change these for ESP32-C3.
const int SDA_PIN = 21;
const int SCL_PIN = 22;
const gpio_num_t BOOT_BUTTON_GPIO = GPIO_NUM_0;  // Built-in BOOT button, active LOW.
const uint8_t STATUS_LED_PIN = 2;                // Built-in blue LED, active HIGH.
const uint8_t AHT30_ADDR = 0x38;

const uint32_t SAMPLE_INTERVAL_SECONDS = 60;
const uint32_t UPLOAD_INTERVAL_SECONDS = 60 * 60;
const uint8_t MAX_SENSOR_READ_ATTEMPTS = 10;
const uint32_t SENSOR_RETRY_DELAY_MS = 1000;
const uint16_t RTC_BUFFER_CAPACITY = 500;
const uint32_t RTC_MAGIC = 0x4D595331;  // "MYS1"
const uint16_t RTC_VERSION = 1;

// ---------------------------- Status LED -------------------------------

void statusLedOff() {
  digitalWrite(STATUS_LED_PIN, LOW);
}

void statusLedPulses(uint8_t count, uint16_t onMs, uint16_t offMs) {
  for (uint8_t i = 0; i < count; i++) {
    digitalWrite(STATUS_LED_PIN, HIGH);
    delay(onMs);
    statusLedOff();
    if (i + 1 < count) delay(offMs);
  }
}

void indicateSampleSuccess() {
  statusLedPulses(1, 70, 0);
}

void indicateSensorFailure() {
  statusLedPulses(2, 100, 120);
}

void indicateUploadSuccess() {
  digitalWrite(STATUS_LED_PIN, HIGH);
  delay(700);
  statusLedOff();
}

void indicateUploadFailure() {
  statusLedPulses(5, 100, 120);
}

// ---------------------------- RTC ring buffer --------------------------

struct Reading {
  uint32_t timestampUnix;
  int16_t temperatureCentiC;
  uint16_t humidityCentiPct;
};

struct ReadingBuffer {
  uint32_t magic;
  uint16_t version;
  uint16_t head;       // Oldest reading.
  uint16_t tail;       // Next write position.
  uint16_t count;
  uint32_t lastTimestampUnix;
  uint32_t nextUploadUnix;
  Reading readings[RTC_BUFFER_CAPACITY];
};

RTC_DATA_ATTR ReadingBuffer rtcBuffer;

bool rtcBufferIsValid() {
  return rtcBuffer.magic == RTC_MAGIC &&
         rtcBuffer.version == RTC_VERSION &&
         rtcBuffer.head < RTC_BUFFER_CAPACITY &&
         rtcBuffer.tail < RTC_BUFFER_CAPACITY &&
         rtcBuffer.count <= RTC_BUFFER_CAPACITY;
}

void resetRtcBuffer(uint32_t nowUnix) {
  rtcBuffer.magic = RTC_MAGIC;
  rtcBuffer.version = RTC_VERSION;
  rtcBuffer.head = 0;
  rtcBuffer.tail = 0;
  rtcBuffer.count = 0;
  rtcBuffer.lastTimestampUnix = nowUnix;
  rtcBuffer.nextUploadUnix = nowUnix + UPLOAD_INTERVAL_SECONDS;
}

void appendReading(uint32_t timestampUnix, int16_t temperatureCentiC,
                   uint16_t humidityCentiPct) {
  Reading reading;
  reading.timestampUnix = timestampUnix;
  reading.temperatureCentiC = temperatureCentiC;
  reading.humidityCentiPct = humidityCentiPct;

  if (rtcBuffer.count == RTC_BUFFER_CAPACITY) {
    // Full: overwrite the oldest entry and advance the head.
    rtcBuffer.readings[rtcBuffer.tail] = reading;
    rtcBuffer.tail = (rtcBuffer.tail + 1) % RTC_BUFFER_CAPACITY;
    rtcBuffer.head = rtcBuffer.tail;
    return;
  }

  rtcBuffer.readings[rtcBuffer.tail] = reading;
  rtcBuffer.tail = (rtcBuffer.tail + 1) % RTC_BUFFER_CAPACITY;
  rtcBuffer.count++;
}

void clearUploadedReadings() {
  rtcBuffer.head = rtcBuffer.tail;
  rtcBuffer.count = 0;
}

// ---------------------------- AHT30 reader -----------------------------

uint8_t calculateCRC(const uint8_t *data, size_t length) {
  uint8_t crc = 0xFF;
  for (size_t i = 0; i < length; i++) {
    crc ^= data[i];
    for (uint8_t bit = 0; bit < 8; bit++) {
      crc = (crc & 0x80) ? (uint8_t)((crc << 1) ^ 0x31)
                         : (uint8_t)(crc << 1);
    }
  }
  return crc;
}

bool readAht30Status(uint8_t &status, size_t &received) {
  received = Wire.requestFrom(
      (uint8_t)AHT30_ADDR, (uint8_t)1, (uint8_t)true);
  if (received != 1 || !Wire.available()) {
    while (Wire.available()) Wire.read();
    return false;
  }
  status = (uint8_t)Wire.read();
  return true;
}

bool readAht30(float &temperatureC, float &humidityPct) {
  // Wake the sensor with a status read first. This matches the previously
  // verified sequence on this module, then allow its interface to settle.
  uint8_t status = 0;
  size_t received = 0;
  if (!readAht30Status(status, received)) {
    Serial.print("AHT30 量測前狀態讀取失敗，收到 ");
    Serial.print(received);
    Serial.println(" byte。");
    return false;
  }
  Serial.print("AHT30 量測前 Status=0x");
  if (status < 0x10) Serial.print('0');
  Serial.println(status, HEX);
  delay(10);

  Wire.beginTransmission(AHT30_ADDR);
  Wire.write((uint8_t)0xAC);
  Wire.write((uint8_t)0x33);
  Wire.write((uint8_t)0x00);
  uint8_t writeResult = Wire.endTransmission(true);
  if (writeResult != 0) {
    Serial.print("AHT30 測量指令寫入失敗，Wire 回應碼：");
    Serial.println(writeResult);
    return false;
  }

  // Poll Busy (bit 7); allow up to 3 seconds for slow or cold-start cycles.
  bool ready = false;
  uint16_t polls = 0;
  for (; polls < 300; polls++) {
    delay(10);
    if (!readAht30Status(status, received)) {
      Serial.print("AHT30 忙碌狀態讀取失敗，收到 ");
      Serial.print(received);
      Serial.println(" byte。");
      return false;
    }
    if ((status & 0x80) == 0) {
      ready = true;
      break;
    }
  }
  Serial.print("AHT30 忙碌輪詢：");
  Serial.print(polls + (ready ? 1 : 0));
  Serial.print(" 次，Status=0x");
  if (status < 0x10) Serial.print('0');
  Serial.println(status, HEX);
  if (!ready) {
    Serial.println("AHT30 等待 3 秒後仍忙碌。");
    return false;
  }

  uint8_t data[7];
  received = Wire.requestFrom(
      (uint8_t)AHT30_ADDR, (uint8_t)sizeof(data), (uint8_t)true);
  if (received != sizeof(data)) {
    Serial.print("AHT30 資料框讀取不足：收到 ");
    Serial.print(received);
    Serial.println(" / 7 bytes。");
    uint8_t statusAfter = 0;
    size_t statusAfterCount = 0;
    if (readAht30Status(statusAfter, statusAfterCount)) {
      Serial.print("讀取失敗後 Status=0x");
      if (statusAfter < 0x10) Serial.print('0');
      Serial.println(statusAfter, HEX);
    }
    while (Wire.available()) Wire.read();
    return false;
  }
  for (uint8_t i = 0; i < sizeof(data); i++) {
    data[i] = (uint8_t)Wire.read();
  }

  Serial.print("AHT30 資料框：");
  for (uint8_t i = 0; i < sizeof(data); i++) {
    Serial.print(" 0x");
    if (data[i] < 0x10) Serial.print('0');
    Serial.print(data[i], HEX);
  }
  Serial.println();
  if (data[0] & 0x80) {
    Serial.println("AHT30 回傳資料仍標示忙碌。");
    return false;
  }
  uint8_t calculatedCRC = calculateCRC(data, 6);
  if (calculatedCRC != data[6]) {
    Serial.print("AHT30 CRC 不符，計算 0x");
    if (calculatedCRC < 0x10) Serial.print('0');
    Serial.print(calculatedCRC, HEX);
    Serial.print("，收到 0x");
    if (data[6] < 0x10) Serial.print('0');
    Serial.println(data[6], HEX);
    return false;
  }

  uint32_t rawHumidity = ((uint32_t)data[1] << 12) |
                         ((uint32_t)data[2] << 4) |
                         ((uint32_t)data[3] >> 4);
  uint32_t rawTemperature = ((uint32_t)(data[3] & 0x0F) << 16) |
                            ((uint32_t)data[4] << 8) |
                            data[5];
  humidityPct = rawHumidity * 100.0f / 1048576.0f;
  temperatureC = rawTemperature * 200.0f / 1048576.0f - 50.0f;
  return true;
}

bool readAht30WithRetries(float &temperatureC, float &humidityPct,
                          uint32_t &waitedSeconds) {
  uint32_t startedAt = millis();

  for (uint8_t attempt = 1; attempt <= MAX_SENSOR_READ_ATTEMPTS; attempt++) {
    if (readAht30(temperatureC, humidityPct)) {
      waitedSeconds = (millis() - startedAt) / 1000;
      Serial.print("AHT30 讀取成功；嘗試次數：");
      Serial.print(attempt);
      Serial.print("；額外等待：");
      Serial.print(waitedSeconds);
      Serial.println(" 秒。");
      return true;
    }

    Serial.print("AHT30 第 ");
    Serial.print(attempt);
    if (attempt < MAX_SENSOR_READ_ATTEMPTS) {
      Serial.println(" 次未成功；1 秒後重試。");
      delay(SENSOR_RETRY_DELAY_MS);
    } else {
      Serial.println(" 次未成功；已達重試上限。");
    }
  }

  waitedSeconds = (millis() - startedAt) / 1000;
  return false;
}

// ---------------------------- Wi-Fi and time ---------------------------

bool settingsAreFilled() {
  bool hasWifiNetwork = false;
  for (size_t i = 0; i < WIFI_NETWORK_COUNT; i++) {
    if (WIFI_NETWORKS[i].ssid[0] != '\0') {
      hasWifiNetwork = true;
      break;
    }
  }
  return hasWifiNetwork && DEVICE_ID[0] != '\0' &&
         DEVICE_WRITE_TOKEN[0] != '\0';
}

bool connectWifi(uint32_t timeoutMs = 20000) {
  if (!wifiNetworksAdded) {
    uint8_t addedCount = 0;
    for (size_t i = 0; i < WIFI_NETWORK_COUNT; i++) {
      if (WIFI_NETWORKS[i].ssid[0] == '\0') continue;
      wifiMulti.addAP(WIFI_NETWORKS[i].ssid, WIFI_NETWORKS[i].password);
      addedCount++;
    }
    wifiNetworksAdded = true;
    if (addedCount == 0) {
      Serial.println("請在 private_config.h 至少填入一組 Wi-Fi SSID。");
      return false;
    }
    Serial.print("已設定 Wi-Fi 網路數：");
    Serial.println(addedCount);
  }

  if (WiFi.status() == WL_CONNECTED) {
    Serial.print("Wi-Fi 已連線：");
    Serial.println(WiFi.SSID());
    return true;
  }

  WiFi.mode(WIFI_STA);
  uint32_t startedAt = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - startedAt < timeoutMs) {
    wifiMulti.run(500);
    delay(100);
  }
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("所有已設定的 Wi-Fi 網路都連線失敗。");
    return false;
  }

  Serial.print("Wi-Fi 已連線：");
  Serial.println(WiFi.SSID());
  return true;
}

bool syncUtcTime(uint32_t &timestampUnix) {
  configTime(0, 0, "pool.ntp.org", "time.cloudflare.com", "time.google.com");
  time_t now = time(nullptr);
  uint32_t startedAt = millis();
  while (now < 1700000000 && millis() - startedAt < 30000) {
    delay(250);
    now = time(nullptr);
  }
  if (now < 1700000000) {
    Serial.println("NTP 同步逾時：尚未取得有效 UTC 時間。");
    return false;
  }
  if ((uint64_t)now > 0xFFFFFFFFULL) {
    Serial.println("UTC 時間超出目前 32-bit Unix 秒欄位範圍。");
    return false;
  }
  timestampUnix = (uint32_t)now;
  return true;
}

// ---------------------------- Worker upload ----------------------------

bool parseAcceptedCount(const String &json, uint16_t &accepted) {
  int key = json.indexOf("\"accepted_readings\"");
  if (key < 0) return false;
  int colon = json.indexOf(':', key);
  if (colon < 0) return false;
  int pos = colon + 1;
  while (pos < (int)json.length() && (json[pos] == ' ' || json[pos] == '\t')) pos++;
  if (pos >= (int)json.length() || !isDigit(json[pos])) return false;

  uint32_t value = 0;
  while (pos < (int)json.length() && isDigit(json[pos])) {
    value = value * 10 + (json[pos] - '0');
    if (value > 65535) return false;
    pos++;
  }
  accepted = (uint16_t)value;
  return true;
}

String buildPayload() {
  String body;
  body.reserve(96 + (size_t)rtcBuffer.count * 90);
  body = "{\"device_id\":\"";
  body += DEVICE_ID;
  body += "\",\"readings\":[";

  for (uint16_t i = 0; i < rtcBuffer.count; i++) {
    uint16_t index = (rtcBuffer.head + i) % RTC_BUFFER_CAPACITY;
    const Reading &reading = rtcBuffer.readings[index];
    if (i > 0) body += ',';
    body += "{\"timestamp_unix\":";
    body += String(reading.timestampUnix);
    body += ",\"temperature_c\":";
    body += String(reading.temperatureCentiC / 100.0f, 2);
    body += ",\"relative_humidity_pct\":";
    body += String(reading.humidityCentiPct / 100.0f, 2);
    body += '}';
  }
  body += "]}";
  return body;
}

bool uploadReadings() {
  if (rtcBuffer.count == 0) {
    Serial.println("緩衝區沒有讀值，不送出空批次。");
    return true;
  }
  if (DEVICE_ID[0] == '\0' || DEVICE_WRITE_TOKEN[0] == '\0') {
    Serial.println("請填入 DEVICE_ID 與 DEVICE_WRITE_TOKEN。");
    return false;
  }
  if (TLS_ROOT_CA[0] == '\0') {
    Serial.println("請填入 TLS_ROOT_CA PEM 根憑證；目前不使用未驗證 TLS 上傳。");
    return false;
  }

  WiFiClientSecure client;
  client.setCACert(TLS_ROOT_CA);
  HTTPClient https;
  https.setTimeout(30000);
  if (!https.begin(client, WORKER_URL)) {
    Serial.println("無法啟動 HTTPS 請求。");
    return false;
  }

  String payload = buildPayload();
  https.addHeader("Authorization", String("Bearer ") + DEVICE_WRITE_TOKEN);
  https.addHeader("Content-Type", "application/json");
  https.addHeader("Accept", "application/json");

  int httpCode = https.POST((uint8_t *)payload.c_str(), payload.length());
  String response = (httpCode > 0) ? https.getString() : String();
  https.end();

  Serial.print("Worker HTTP 狀態：");
  Serial.println(httpCode);
  if (httpCode != HTTP_CODE_OK) {
    if (response.length()) Serial.println(response);
    return false;
  }

  uint16_t accepted = 0;
  String expectedDevice = String("\"device_id\":\"") + DEVICE_ID + "\"";
  bool confirmed = response.indexOf("\"ok\":true") >= 0 &&
                   response.indexOf(expectedDevice) >= 0 &&
                   parseAcceptedCount(response, accepted) &&
                   accepted == rtcBuffer.count;
  if (!confirmed) {
    Serial.println("Worker 回覆未確認完整批次；保留 RTC 緩衝資料。");
    Serial.println(response);
    return false;
  }

  Serial.print("Worker 已確認上傳 ");
  Serial.print(accepted);
  Serial.println(" 筆。");
  clearUploadedReadings();
  return true;
}

void turnOffNetwork() {
  WiFi.disconnect(true);
  WiFi.mode(WIFI_OFF);
}

void sleepForNextSample() {
  statusLedOff();
  turnOffNetwork();
  Serial.println("進入 Deep Sleep，60 秒後採樣。");
  Serial.flush();
  esp_sleep_enable_timer_wakeup((uint64_t)SAMPLE_INTERVAL_SECONDS * 1000000ULL);
  // The built-in BOOT button pulls GPIO0 low and can request an early wake.
  esp_sleep_enable_ext0_wakeup(BOOT_BUTTON_GPIO, 0);
  esp_deep_sleep_start();
}

// ---------------------------- One sample cycle -------------------------

void setup() {
  Serial.begin(115200);
  pinMode(STATUS_LED_PIN, OUTPUT);
  statusLedOff();
  delay(300);
  Serial.println("\nMySensor ESP32 節點啟動");

  Wire.begin(SDA_PIN, SCL_PIN);
  Wire.setClock(50000);
  Wire.setTimeOut(100);
  delay(100);  // Let the sensor and I2C lines settle after ESP32 wakes.

  bool bufferValid = rtcBufferIsValid();
  esp_sleep_wakeup_cause_t wakeCause = esp_sleep_get_wakeup_cause();
  bool timerWake = wakeCause == ESP_SLEEP_WAKEUP_TIMER;
  bool buttonWake = wakeCause == ESP_SLEEP_WAKEUP_EXT0;

  if (buttonWake) {
    pinMode((uint8_t)BOOT_BUTTON_GPIO, INPUT_PULLUP);
    // Consume the press once; otherwise a held button would wake the chip again
    // immediately after it returns to Deep Sleep.
    while (digitalRead((uint8_t)BOOT_BUTTON_GPIO) == LOW) {
      delay(20);
    }
    delay(40);  // Debounce the release.
    Serial.println("BOOT 按鈕喚醒；本輪將立即嘗試上傳緩衝資料。");
  }

  uint32_t sampleTimestamp = 0;
  bool networkReady = false;

  if (!bufferValid || (!timerWake && !buttonWake)) {
    Serial.println("冷啟動或 RTC 緩衝無效；先連線取得 UTC 時間。");
    if (!settingsAreFilled()) {
      Serial.println("請先填入 Wi-Fi、device_id 和 DEVICE_WRITE_TOKEN 設定。");
      sleepForNextSample();
      return;
    }
    if (!connectWifi()) {
      Serial.println("尚無有效 RTC 時間且 Wi-Fi 未連線；稍後再嘗試初始化。");
      sleepForNextSample();
      return;
    }
    if (!syncUtcTime(sampleTimestamp)) {
      Serial.println("冷啟動需要有效 NTP 時間；保留初始化狀態並稍後重試。");
      sleepForNextSample();
      return;
    }
    resetRtcBuffer(sampleTimestamp);
    networkReady = true;
  } else {
    sampleTimestamp = rtcBuffer.lastTimestampUnix + SAMPLE_INTERVAL_SECONDS;
    Serial.print("RTC 緩衝有效，現有 ");
    Serial.print(rtcBuffer.count);
    Serial.println(" 筆讀值。");
  }

  bool uploadDue = buttonWake || sampleTimestamp >= rtcBuffer.nextUploadUnix;
  if (uploadDue && !networkReady) {
    if (connectWifi()) {
      networkReady = true;
      uint32_t syncedTimestamp = 0;
      if (syncUtcTime(syncedTimestamp)) {
        sampleTimestamp = syncedTimestamp;
      } else {
        Serial.println("沿用 RTC 時間軸；NTP 失敗不阻止既有資料上傳。");
      }
    } else {
      Serial.println("本次上傳時段無法連線；保留緩衝資料，稍後重試。");
    }
  }

  float temperatureC = 0;
  float humidityPct = 0;
  uint32_t sensorWaitSeconds = 0;
  if (!readAht30WithRetries(temperatureC, humidityPct, sensorWaitSeconds)) {
    // Keep the synthetic RTC timeline moving even though this cycle has no
    // valid reading. The next timer wake then receives a later timestamp.
    rtcBuffer.lastTimestampUnix = sampleTimestamp + sensorWaitSeconds;
    indicateSensorFailure();

    bool uploadRequested = buttonWake ||
                           rtcBuffer.lastTimestampUnix >= rtcBuffer.nextUploadUnix;
    if (uploadRequested) {
      if (rtcBuffer.count > 0 && !networkReady && connectWifi()) {
        // Existing readings already have timestamps, so NTP is not required
        // for this upload attempt.
        networkReady = true;
      }
      if (rtcBuffer.count > 0) {
        if (networkReady && uploadReadings()) {
          indicateUploadSuccess();
        } else {
          Serial.println("上傳未成功；RTC 資料保留。");
          indicateUploadFailure();
        }
      }
      rtcBuffer.nextUploadUnix = rtcBuffer.lastTimestampUnix + UPLOAD_INTERVAL_SECONDS;
    }
    Serial.println("本輪沒有有效讀值；保留既有緩衝資料並進入 Deep Sleep。");
    sleepForNextSample();
    return;
  }

  // Account for time spent retrying, then store only a successful sample.
  sampleTimestamp += sensorWaitSeconds;
  rtcBuffer.lastTimestampUnix = sampleTimestamp;
  Reading reading;
  reading.timestampUnix = sampleTimestamp;
  reading.temperatureCentiC = (int16_t)lroundf(temperatureC * 100.0f);
  reading.humidityCentiPct = (uint16_t)lroundf(humidityPct * 100.0f);
  appendReading(reading.timestampUnix, reading.temperatureCentiC,
                reading.humidityCentiPct);
  indicateSampleSuccess();

  Serial.print("採樣 UTC Unix：");
  Serial.print(sampleTimestamp);
  Serial.print("；溫度：");
  Serial.print(temperatureC, 2);
  Serial.print(" °C；濕度：");
  Serial.print(humidityPct, 2);
  Serial.print(" %；緩衝：");
  Serial.print(rtcBuffer.count);
  Serial.print(" / ");
  Serial.println(RTC_BUFFER_CAPACITY);

  // A prolonged sensor retry can pass the scheduled upload time.
  if ((buttonWake || sampleTimestamp >= rtcBuffer.nextUploadUnix) && !networkReady) {
    if (connectWifi()) {
      networkReady = true;
      uint32_t syncedTimestamp = 0;
      if (syncUtcTime(syncedTimestamp)) {
        sampleTimestamp = syncedTimestamp;
        rtcBuffer.lastTimestampUnix = sampleTimestamp;
        uint16_t newest = (rtcBuffer.tail + RTC_BUFFER_CAPACITY - 1) % RTC_BUFFER_CAPACITY;
        rtcBuffer.readings[newest].timestampUnix = sampleTimestamp;
      } else {
        Serial.println("沿用 RTC 時間軸；NTP 失敗不阻止既有資料上傳。");
      }
    } else {
      Serial.println("到達上傳時間但無法連線；讀值保留在 RTC 緩衝區。");
    }
  }

  if (buttonWake || sampleTimestamp >= rtcBuffer.nextUploadUnix) {
    if (!networkReady) {
      Serial.println("上傳未執行；RTC 資料保留，下次上傳時段再重試。");
      indicateUploadFailure();
    } else if (rtcBuffer.count == 0) {
      Serial.println("緩衝區沒有讀值，不送出空批次。");
    } else {
      bool uploaded = uploadReadings();
      if (!uploaded) {
        Serial.println("上傳失敗；RTC 資料保留。");
        indicateUploadFailure();
      } else {
        indicateUploadSuccess();
      }
    }
    // README retry rule: after either success or failure, try again in 60 min.
    rtcBuffer.nextUploadUnix = sampleTimestamp + UPLOAD_INTERVAL_SECONDS;
  }

  sleepForNextSample();
}

void loop() {
  // setup() performs one sample/upload cycle and enters Deep Sleep.
}
