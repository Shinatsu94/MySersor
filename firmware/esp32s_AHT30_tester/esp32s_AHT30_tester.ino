#include <Wire.h>

const uint8_t AHT30_ADDR = 0x38;
const int SDA_PIN = 21;
const int SCL_PIN = 22;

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

bool readStatus(uint8_t &status) {
  if (Wire.requestFrom((uint8_t)AHT30_ADDR, (uint8_t)1, (uint8_t)true) != 1) {
    while (Wire.available()) Wire.read();
    return false;
  }
  status = (uint8_t)Wire.read();
  return true;
}

bool readAHT30(float &temperatureC, float &humidityRH) {
  // Trigger one measurement.
  Wire.beginTransmission(AHT30_ADDR);
  Wire.write((uint8_t)0xAC);
  Wire.write((uint8_t)0x33);
  Wire.write((uint8_t)0x00);
  if (Wire.endTransmission(true) != 0) return false;

  // Wait until the sensor's busy bit (bit 7) clears, up to 1 second.
  uint8_t status = 0;
  bool ready = false;
  for (uint8_t i = 0; i < 100; i++) {
    delay(10);
    if (!readStatus(status)) return false;
    if ((status & 0x80) == 0) {
      ready = true;
      break;
    }
  }
  if (!ready) return false;

  uint8_t data[7];
  if (Wire.requestFrom((uint8_t)AHT30_ADDR,
                       (uint8_t)sizeof(data),
                       (uint8_t)true) != sizeof(data)) {
    while (Wire.available()) Wire.read();
    return false;
  }
  for (uint8_t i = 0; i < sizeof(data); i++) {
    data[i] = (uint8_t)Wire.read();
  }

  if (data[0] & 0x80) return false;              // Still busy
  if (calculateCRC(data, 6) != data[6]) return false;

  uint32_t rawHumidity = ((uint32_t)data[1] << 12) |
                         ((uint32_t)data[2] << 4) |
                         ((uint32_t)data[3] >> 4);
  uint32_t rawTemperature = ((uint32_t)(data[3] & 0x0F) << 16) |
                            ((uint32_t)data[4] << 8) |
                            data[5];

  humidityRH = rawHumidity * 100.0f / 1048576.0f;
  temperatureC = rawTemperature * 200.0f / 1048576.0f - 50.0f;
  return true;
}

void uploadToCloud(float temperatureC, float humidityRH) {
  // Add your Wi-Fi/database upload code here when the cloud service is chosen.
  // Example values to send: temperatureC and humidityRH.
}

void setup() {
  Serial.begin(115200);
  Wire.begin(SDA_PIN, SCL_PIN);
  Wire.setClock(50000);
  delay(100);  // Let the sensor and power supply settle after startup.
}

void loop() {
  float temperatureC;
  float humidityRH;

  if (readAHT30(temperatureC, humidityRH)) {
    Serial.print("Temperature: ");
    Serial.print(temperatureC, 1);
    Serial.print(" C, Humidity: ");
    Serial.print(humidityRH, 1);
    Serial.println(" %");

    uploadToCloud(temperatureC, humidityRH);
  } else {
    Serial.println("AHT30 read failed (I2C, busy timeout, or CRC).");
  }

  delay(3000);
}
