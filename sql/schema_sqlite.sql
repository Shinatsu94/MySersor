/*
MySensor 溫度與濕度資料庫結構（SQLite 版本）

SQLite 沒有獨立的 DATE、DATETIME、TIMESTAMP 或 BOOLEAN 儲存型別。
本檔以 TEXT 儲存 ISO 8601 UTC 日期時間（結尾為 Z），以 INTEGER 儲存布林值。
本檔使用 SQLite 3.31.0 以上版本的產生欄位功能。
請在每個 SQLite 連線啟用外鍵功能，否則外鍵限制不會生效。
*/

PRAGMA foreign_keys = ON;

/* 感測節點清單：每列代表一台已登錄的節點。 */
CREATE TABLE IF NOT EXISTS sensor_nodes (
  device_id       TEXT NOT NULL PRIMARY KEY, /* 節點唯一識別碼；主鍵同時保證不可重複且不可為 NULL。 */
  name            TEXT NOT NULL, /* 節點顯示名稱為必填，方便判讀資料來自哪個位置或設備。 */
  latitude        REAL, /* 緯度可不填；若填寫，必須介於 -90 與 90 之間。 */
  longitude       REAL, /* 經度可不填；若填寫，必須介於 -180 與 180 之間。 */
  location        TEXT, /* 位置文字描述為選填，例如陽台或客廳窗邊。 */
  installed_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')), /* 節點註冊時間，以 UTC ISO 8601 格式儲存，預設為新增資料列的時間。 */
  is_active       INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)), /* 節點是否仍在使用：1 代表啟用，0 代表停用。 */

  CONSTRAINT chk_sensor_nodes_device_id_nonempty /* 避免節點 ID 為空字串或只包含空白。 */
    CHECK (length(trim(device_id)) > 0),
  CONSTRAINT chk_sensor_nodes_coordinates_pair /* 經緯度必須同時提供或同時留空；不接受只填其中一個座標。 */
    CHECK ((latitude IS NULL AND longitude IS NULL) OR
           (latitude IS NOT NULL AND longitude IS NOT NULL)),
  CONSTRAINT chk_sensor_nodes_latitude /* 驗證緯度的有效地理範圍。 */
    CHECK (latitude IS NULL OR (latitude >= -90 AND latitude <= 90)),
  CONSTRAINT chk_sensor_nodes_longitude /* 驗證經度的有效地理範圍。 */
    CHECK (longitude IS NULL OR (longitude >= -180 AND longitude <= 180))
);

/* 感測讀值：每列代表某節點在一個時間點採集的一筆溫溼度資料。 */
CREATE TABLE IF NOT EXISTS sensor_readings (
  reading_id             INTEGER PRIMARY KEY AUTOINCREMENT, /* 資料庫自動產生的讀值編號，作為每筆讀值的主鍵。 */
  device_id              TEXT NOT NULL, /* 此讀值所屬節點；必須是已登錄的節點。 */
  timestamp_unix         INTEGER NOT NULL CHECK (timestamp_unix >= 0 AND timestamp_unix <= 4294967295), /* 裝置提供的 Unix 時間戳（秒）；限制在 MySQL INT UNSIGNED 可對應的範圍。 */
  measured_at_utc        TEXT GENERATED ALWAYS AS (strftime('%Y-%m-%dT%H:%M:%fZ', timestamp_unix, 'unixepoch')) VIRTUAL NOT NULL, /* 由 timestamp_unix 自動轉換的 UTC 採樣時間；不得由寫入端指定。 */
  temperature_c          REAL NOT NULL, /* AHT20 溫度，單位為攝氏度，使用 REAL 儲存數值。 */
  relative_humidity_pct  REAL NOT NULL CHECK (relative_humidity_pct >= 0.0 AND relative_humidity_pct <= 100.0), /* AHT20 相對濕度百分比，必須介於 0 與 100 之間。 */
  received_at            TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')), /* 資料寫入資料庫的時間，與裝置採樣時間不同；預設為目前 UTC 時間。 */

  CONSTRAINT uq_reading_device_timestamp UNIQUE (device_id, timestamp_unix), /* 同一節點同一秒只允許一筆讀值，避免離線補傳重試時產生重複資料。 */
  CONSTRAINT fk_sensor_reading_node /* 確保讀值屬於已登錄節點；節點 ID 更新時連動更新，仍有讀值時禁止刪除。 */
    FOREIGN KEY (device_id) REFERENCES sensor_nodes (device_id)
    ON UPDATE CASCADE ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_sensor_readings_measured_at
  ON sensor_readings (measured_at_utc); /* 依採樣時間查詢所有節點讀值時使用。 */

CREATE INDEX IF NOT EXISTS idx_sensor_readings_device_measured_at
  ON sensor_readings (device_id, measured_at_utc); /* 查詢單一節點在指定時間範圍內的讀值時使用。 */

/*
節點登錄範例：座標可填入，位置文字描述也可選填。
INSERT INTO sensor_nodes (device_id, name, latitude, longitude, location)
VALUES ('esp32c3-001', '陽台節點', 25.033000, 121.565400, '台北市信義區陽台');

節點登錄範例：只提供必要欄位。
INSERT INTO sensor_nodes (device_id, name)
VALUES ('esp32c3-001', '虎尾租屋處');

讀值寫入範例：measured_at_utc 會由資料庫依 timestamp_unix 自動產生。
INSERT INTO sensor_readings
  (device_id, timestamp_unix, temperature_c, relative_humidity_pct)
VALUES
  ('esp32c3-001', 1730000000, 25.31, 61.42)
ON CONFLICT (device_id, timestamp_unix) DO UPDATE SET
  temperature_c = excluded.temperature_c,
  relative_humidity_pct = excluded.relative_humidity_pct;

最小讀值寫入範例：前提是 sensor_nodes 已登錄 esp32c3-001。
INSERT INTO sensor_readings
  (device_id, timestamp_unix, temperature_c, relative_humidity_pct)
VALUES
  ('esp32c3-001', 1795447800, 25.1, 70);
*/
