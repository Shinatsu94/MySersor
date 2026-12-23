# MySensor Python 居家環境溫濕度管家（CLI）

## 0. 版本資訊與更新紀錄

### Ver 0.3.5

* 更新時間：2026-12-24

  * 選單 `3`（手動新增一筆溫濕度紀錄）改為直接連動 `self.thresholds`，輸入提示與邊界防呆檢查會隨合理數值範圍（預設溫度 `0–60°C`、濕度 `0–100%`）自動更新，避免前後門檻不一致。

  * 優化選單 `3` 的輸入驗證流程，改以錯誤清單收集所有超標項目，可同時顯示溫度與濕度的錯誤訊息。

  * 統一選單 `6`（檢視與調整合理數值範圍）的確認提示為 `(Y/N)`，並修正大小寫判斷邏輯（輸入 `y` 或 `Y` 皆可正常修改）。

  * 補齊完整端到端測試佐證截圖清單（功能 `0`–`7`）與 Git 資安排除規範。

### Ver 0.3.4

* 更新時間：2026-12-21

  * 改採 **本機快取優先（Local-First）** 架構：啟動程式時自動從 Cloudflare Worker GET API 抓取最新 JSON 資料，並透過 `upsert_readings()` 寫入本機 SQLite 資料庫 `mysensor_v03.db`（依唯一鍵 `(device_id, timestamp_unix)` 自動避免重複）。

  * 所有查詢、舒適度評估、歷史統計與異常健康檢查皆直接從本機資料庫讀取，提升操作流暢度、支援離線展示並減少重複 API 請求。

  * 將選單 `5` 調整為「立即同步雲端最新資料至本機」，使用者可隨時手動更新雲端數據；若連線失敗則自動退回離線模式，不影響本機查詢。

### Ver 0.3.3

* 更新時間：2026-12-20

  * 將 `cli_ui.py` 從開發者測試版重構為一般使用者導向的「MySensor 居家環境溫濕度管家」介面（`MySensorUserUI`）。

  * 統一全專案欄位命名，完全對齊 `sql/schema_sqlite.sql` 與雲端 Worker API（`device_id`、`timestamp_unix`、`measured_at_utc`、`temperature_c`、`relative_humidity_pct`、`received_at`），移除舊版欄位轉換層。

  * 新增 `InteractiveSensorRepository` 自動尋找機制，可自動偵測 `sql/schema_sqlite.sql` 或根目錄的 `schema_sqlite.sql` 並安全重建本機離線資料庫 `mysensor_v03.db`。

  * 補齊 Cloudflare Worker API 呼叫時的 `User-Agent` 與 `Accept` 標頭，解決 Python `urllib` 預設觸發 HTTP 403 的問題。

  * 新增階段四驗收所需功能：

    * 支援依台灣時間（UTC+8）輸入起迄日期，自動換算 `start_unix` 與 `end_unix` 進行時間範圍篩選。

    * 實作依 UTC+8 分組計算溫度、濕度的**單日平均**與**單週平均**（資料庫與原始欄位仍維持 UTC）。

    * 新增「驗證讀取金鑰無法寫入」測試選項，確認 `PYTHON_READ_TOKEN` 呼叫 `POST /api/readings` 時會被拒絕（HTTP 401 / 403）。

## 1. 模組說明與檔案結構

本模組負責透過 Cloudflare Worker GET API 讀取感測節點（預設 `esp32c3-001`）的 JSON 格式溫濕度資料並同步至本機 SQLite 資料庫（`mysensor_v03.db`），再由本機執行異常值清洗、環境舒適度評估，以及單日／單週統計分析。

| 檔案／目錄 | 用途 |
| ----- | ----- |
| `cli_ui.py` | 主程式與互動式命令行介面（`CloudSensorRepository`、`InteractiveSensorRepository`、`MySensorUserUI`）。 |
| `core_v02/models.py` | 資料結構與異常值過濾門檻設定（`SensorThresholds`）。 |
| `core_v02/repository.py` | 本機資料庫存取基礎類別（`SensorRepository`）。 |
| `core_v02/cleaner.py` | FR-03 資料清洗邏輯（`SensorCleaner`），過濾超出合理範圍的溫濕度異常值。 |
| `core_v02/presenter.py` | 主控台輸出與輪詢執行模組（`ConsolePresenter`、`SensorMonitorRunner`）。 |
| `sql/schema_sqlite.sql` | 正式 SQLite 資料庫結構檔（程式亦支援直接放在專案根目錄）。 |
| `worker/PYTHON_READ_TOKEN.key` | 雲端讀取專用 API 金鑰（僅限本機保存，請勿提交至 GitHub）。 |
| `mysensor_v03.db` | 執行後自動依 `schema_sqlite.sql` 建立的本機快取資料庫（請勿提交至 GitHub）。 |
| `sensor_test_data.sql` | 單元測試（`tests/test_analyzer.py`）使用的回歸基準測試資料（50 筆原始／45 筆有效）。 |

## 2. 環境需求與執行方式

### 2.1 環境與套件安裝

* Python 3.11 以上（建議於專案根目錄執行）

* 需安裝套件：`pandas`

```bash
py -m pip install pandas
```

### 2.2 啟動前確認

1. 確認專案資料夾內有 `schema_sqlite.sql`（位於 `sql/schema_sqlite.sql` 或根目錄皆可）。

2. 若要同步雲端資料或執行唯讀權限驗證，請確認已將讀取金鑰檔放至 `worker/PYTHON_READ_TOKEN.key`。

### 2.3 執行指令

```bash
py cli_ui.py
```

## 3. 主要功能說明（CLI 選單）

程式啟動時會自動嘗試從雲端同步一次最新資料至本機 `mysensor_v03.db`，後續操作預設皆為**本機快取優先**：

| 選項 | 功能名稱 | 說明 |
| ----- | ----- | ----- |
| `1` | 查看目前溫濕度與舒適度建議 | 從本機資料庫讀取最新一筆有效資料，顯示 UTC 量測時間、溫度、濕度與體感建議（偏熱／舒適／偏涼、偏潮濕／適中／偏乾燥）。 |
| `2` | 查詢歷史紀錄與單日／單週平均（UTC+8） | 可輸入台灣時間起迄日期（`YYYY-MM-DD`，轉為 `start_unix`／`end_unix` 篩選本機資料），並顯示總體統計、UTC+8 單日平均、單週平均（週一至週日）與最近 10 筆原始有效紀錄（保留 UTC）。 |
| `3` | 手動新增一筆溫濕度紀錄（寫入本機） | 將手動輸入的溫濕度寫入本機 `mysensor_v03.db` 的 `sensor_readings`；輸入驗證直接連動 `self.thresholds`（預設溫度 `0–60°C`、濕度 `0–100%`），並支援同時顯示多項錯誤訊息。 |
| `4` | 檢查感測異常與資料健康狀態 | 統計本機資料庫的總接收筆數、正常有效筆數與被自動過濾的異常筆數。 |
| `5` | 立即同步雲端最新資料至本機 | 呼叫 Cloudflare Worker GET API 抓取最新 JSON 資料並寫入／更新至 `mysensor_v03.db`（依唯一鍵避免重複）。 |
| `6` | 檢視與調整合理數值範圍 | 查看或臨時修改 FR-03 溫度、濕度的合理過濾門檻（已統一 `(Y/N)` 大小寫判斷），更新後將同步套用至資料清洗與選單 `3` 的輸入檢查。 |
| `7` | 驗證讀取金鑰無法寫入（POST 權限測試） | 使用 `PYTHON_READ_TOKEN` 嘗試呼叫 `POST /api/readings`，確認 API 回傳 HTTP 401 或 403 拒絕寫入。 |
| `0` | 離開系統 | 安全結束程式。 |

## 4. 資料格式與時間規則

本模組與資料庫 `schema_sqlite.sql` 及 Worker API 完全對齊，不再進行欄位名稱轉換：

* **資料流向**：Cloudflare Worker API（回傳 JSON 文字）→ `cli_ui.py` 解析 → 寫入本機 `mysensor_v03.db`（SQLite）→ 後續查詢與統計。

* **資料表**：`sensor_nodes`（設備清單）、`sensor_readings`（感測讀值）

* **統一欄位**：

  * `device_id`：節點識別碼（預設 `esp32c3-001`）

  * `timestamp_unix`：Unix 時間戳（秒）

  * `measured_at_utc`：UTC ISO 8601 採樣時間

  * `temperature_c`：攝氏溫度（°C）

  * `relative_humidity_pct`：相對濕度（%，範圍 0–100）

  * `received_at`：資料寫入時間（UTC）

* **時間分組規則**：資料庫與原始讀值表一律維持 **UTC**；僅於計算「單日平均」與「單週平均」及輸入日期篩選條件時，轉換為 **台灣時間（UTC+8 / `Asia/Taipei`）**。

## 5. 測試與驗證總覽

* **自動化單元測試**：於專案根目錄執行 `py -m unittest discover tests`，驗證核心分析模組皆通過測試。

* **端到端整合與例外測試（已完成截圖佐證）**：

| 測試項目 | 對應功能 | 測試結果 | 佐證截圖檔名 |
| ----- | ----- | ----- | ----- |
| 目前狀態與舒適度 | 功能 `1`（正常情境） | 顯示最新 UTC 時間與體感建議 | `test_current_status_comfort.png` |
| 歷史統計與 UTC+8 分組 | 功能 `2`（正常情境） | 正確計算總體統計與單日／單週平均 | `test_history_and_stats_utc8.png` |
| 手動新增正常紀錄 | 功能 `3`（正常情境） | 通過範圍檢查並寫入本機資料庫 | `test_manual_add_normal.png` |
| 手動新增異常攔截 | 功能 `3`（異常情境） | 超出範圍時攔截並提示未寫入 | `test_humidity_over_limit.png` |
| 感測資料健康狀態 | 功能 `4`（正常情境） | 統計總數、有效數與異常過濾數 | `test_data_health_status.png` |
| 雲端同步與防重複 | 功能 `5`（正常情境） | 透過 `UPSERT` 寫入／更新至本機 | `test_cloud_sync_local_db.png` |
| 修改合理數值範圍 | 功能 `6`（正常情境） | 門檻更新後於再次查詢時生效 | `test_thresholds_update.png` / `test_thresholds_verify.png` |
| 唯讀金鑰越權寫入 | 功能 `7`（異常／資安） | `POST /api/readings` 回傳 HTTP 401 | `test_readonly_token_post_blocked.png` |
| 安全離開系統 | 功能 `0`（端到端收尾） | 正常結束迴圈，全程無閃退 | `test_exit_system.png` |

## 6. Git 與資安規範

推送至 Git 遠端儲存庫前，請確認 `.gitignore` 已排除以下敏感與本機暫存檔案：

* `worker/PYTHON_READ_TOKEN.key`（雲端讀取金鑰）

* `*.db`（如本機快取資料庫 `mysensor_v03.db`）

* `__pycache__/` 與 `*.pyc`
