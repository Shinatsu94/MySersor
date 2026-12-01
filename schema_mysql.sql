/*
MySensor 溫度與濕度資料庫結構
適用版本：MySQL 8.0.19 以上（支援 CHECK 約束、產生欄位與 INSERT 資料列別名）

裝置上傳欄位對應如下：
  timestamp（Unix 秒）-> timestamp_unix；measured_at_utc 由資料庫自動產生
  temp_x100             -> temperature_c = temp_x100 / 100
  hum_x100              -> relative_humidity_pct = hum_x100 / 100

保留 timestamp_unix 以保存裝置原始時間戳，並讓緩衝資料批次重送時可安全重試。
UNIQUE(device_id, timestamp_unix) 可避免重送資料造成重複讀值。
*/

CREATE DATABASE IF NOT EXISTS mysensor
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

USE mysensor;

/* 感測節點清單 */
CREATE TABLE IF NOT EXISTS sensor_nodes (
  device_id       VARCHAR(64)  NOT NULL COMMENT '節點唯一識別碼',
  name            VARCHAR(100) NOT NULL COMMENT '節點的顯示名稱',
  latitude        DECIMAL(9,6) NULL COMMENT '緯度，範圍 -90 至 90；可不填',
  longitude       DECIMAL(9,6) NULL COMMENT '經度，範圍 -180 至 180；可不填',
  location        VARCHAR(255) NULL COMMENT '位置描述，可不填，例如陽台或客廳窗邊',
  installed_at    TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '節點註冊時間',
  is_active       BOOLEAN NOT NULL DEFAULT TRUE COMMENT '節點是否仍在使用',
  /* 主鍵：每個節點 ID 必須唯一，讀值表也以此欄位辨識資料來源。 */
  PRIMARY KEY (device_id),
  /* 避免節點 ID 只包含空白，否則難以辨識且容易造成管理錯誤。 */
  CONSTRAINT chk_sensor_nodes_device_id_nonempty
    CHECK (CHAR_LENGTH(TRIM(device_id)) > 0),
  /* 座標必須成對提供；允許兩者都空，但不允許只填緯度或只填經度。 */
  CONSTRAINT chk_sensor_nodes_coordinates_pair
    CHECK ((latitude IS NULL AND longitude IS NULL) OR
           (latitude IS NOT NULL AND longitude IS NOT NULL)),
  /* 驗證緯度的地理範圍；NULL 代表未提供座標，仍可建立節點。 */
  CONSTRAINT chk_sensor_nodes_latitude
    CHECK (latitude IS NULL OR (latitude >= -90 AND latitude <= 90)),
  /* 驗證經度的地理範圍；NULL 代表未提供座標，仍可建立節點。 */
  CONSTRAINT chk_sensor_nodes_longitude
    CHECK (longitude IS NULL OR (longitude >= -180 AND longitude <= 180))
) ENGINE=InnoDB;

/* 環境感測讀值 */
CREATE TABLE IF NOT EXISTS sensor_readings (
  reading_id               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '自動產生的讀值編號',
  device_id                VARCHAR(64) NOT NULL,
  timestamp_unix           INT UNSIGNED NOT NULL COMMENT '裝置提供的 Unix 時間戳（秒）',
  measured_at_utc          DATETIME(3) GENERATED ALWAYS AS
                           (TIMESTAMPADD(SECOND, timestamp_unix, '1970-01-01 00:00:00')) VIRTUAL NOT NULL
                           COMMENT '由 timestamp_unix 自動轉換的 UTC 採樣時間；不得由寫入端指定',
  temperature_c            DECIMAL(5,2) NOT NULL COMMENT 'AHT20 溫度，單位為攝氏度',
  relative_humidity_pct    DECIMAL(5,2) NOT NULL COMMENT 'AHT20 相對濕度，單位為百分比',
  received_at              TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  /* 主鍵：資料庫自動編號，讓每筆讀值都有穩定且唯一的識別碼。 */
  PRIMARY KEY (reading_id),
  /* 唯一限制：同一節點同一秒只能有一筆讀值；重送離線緩衝資料時可避免重複新增。 */
  CONSTRAINT uq_reading_device_timestamp UNIQUE (device_id, timestamp_unix),
  /* 外鍵：讀值只能屬於已登錄的節點，避免出現無法辨認來源的資料。 */
  CONSTRAINT fk_sensor_reading_node
    FOREIGN KEY (device_id) REFERENCES sensor_nodes (device_id)
    /* 節點 ID 若變更，連動更新讀值；若仍有讀值則禁止刪除節點，以保留資料來源。 */
    ON UPDATE CASCADE ON DELETE RESTRICT,
  /* 濕度有效範圍為 0% 至 100%，拒絕感測或轉換錯誤造成的超界數值。 */
  CONSTRAINT chk_sensor_reading_humidity
    CHECK (relative_humidity_pct >= 0.00 AND relative_humidity_pct <= 100.00),
  /* 時間索引：加快跨節點依採樣時間範圍查詢的速度。 */
  INDEX idx_sensor_readings_measured_at (measured_at_utc),
  /* 複合索引：加快查詢單一節點在指定時間範圍內的讀值。 */
  INDEX idx_sensor_readings_device_measured_at (device_id, measured_at_utc)
) ENGINE=InnoDB
  COMMENT='每筆感測資料一列；裝置批次最多可包含 300 筆緩衝資料';

/*
新增讀值前，請先登錄節點，例如：
INSERT INTO sensor_nodes (device_id, name, latitude, longitude, location)
VALUES ('esp32c3-001', '陽台節點', 25.033000, 121.565400, '台北市信義區陽台');

寫入單筆裝置資料範例（measured_at_utc 由資料庫依 timestamp_unix 自動產生）：
INSERT INTO sensor_readings
  (device_id, timestamp_unix, temperature_c, relative_humidity_pct)
VALUES
  ('esp32c3-001', 1730000000, 25.31, 61.42)
AS incoming
ON DUPLICATE KEY UPDATE
  temperature_c = incoming.temperature_c,
  relative_humidity_pct = incoming.relative_humidity_pct;
*/
