# MySensor Python 溫濕度 CLI

## 版本紀錄

### Ver 0.4.6

- 更新時間：2026-12-27
- v3 將模式 1、2、4 及手動同步模式 5 的查詢／同步摘要寫入 `logs/cli_queries.jsonl`；`python/logs/` 已加入 `.gitignore`。
- v2 測試集中於 `tests/v2/`；v3 測試位於 `tests/v3/`，可直接執行並逐項顯示測試名稱與通過結果。

### Ver 0.4.4

- 更新時間：2026-12-26
- 更新本文件以對齊目前 v3 程式結構與操作方式。
- Worker 讀值 API 可回傳雲端節點名稱 `node_name`；本機同步以 D1 的 `sensor_nodes.name` 更新節點資料。
- v3 操作畫面在每個功能結束後等待使用者確認，返回主選單前自動同步，畫面時間以台灣時間 UTC+8 顯示。

## 功能與資料流

Python CLI 透過 Cloudflare Worker 的 `GET /api/readings` 讀取雲端資料，依分頁取得讀值後同步至本機 SQLite `data.db`。查詢、舒適度提示、健康檢查及歷史統計皆使用本機資料；沒有網路時仍可讀取已快取資料。

```text
Cloudflare Worker GET API → Python v3 → python/data.db → CLI 查詢與分析
```

資料庫時間以 UTC 儲存。CLI 顯示時間、日期篩選及日／週分組皆使用台灣時間 UTC+8。

## 檔案結構

| 路徑 | 用途 |
| --- | --- |
| `cli_ui_v3.py` | v3 互動式命令列入口，負責選單、提示與結果呈現。 |
| `config.py` | Worker 網址、節點 ID、金鑰、schema 與本機資料庫路徑等共用設定。 |
| `core_v3/cloud_repository.py` | Worker API 分頁讀取與讀取金鑰權限驗證。 |
| `core_v3/local_repository.py` | SQLite 建立、查詢、批次同步及手動寫入。 |
| `core_v3/analytics.py` | 合理範圍過濾、舒適度提示、整體／每日／每週統計。 |
| `core_v3/models.py` | 溫度與濕度合理範圍資料模型。 |
| `core_v02/`、`cli_ui_v2.py` | 保留的舊版程式，供比對與 v2 測試使用；新版操作請執行 v3。 |
| `sql/schema_sqlite.sql` | 專案共用 SQLite schema；首次建立本機資料庫時使用。 |
| `data.db` | 執行後建立的本機快取資料庫；已由 `.gitignore` 排除。 |
| `logs/cli_queries.jsonl` | v3 查詢與手動同步摘要；程式會自動建立，整個 `python/logs/` 已由 Git 忽略。 |
| `sensor_test_data.sql`、`tests/v2/` | v2 核心分析測試程式與原有測試結果截圖。 |
| `tests/v3/` | v3 核心模組自動化測試；雲端 API 使用模擬回應，不會呼叫正式 Worker。 |
| `docs/` | Python 模組規格、測試計畫與操作畫面佐證。 |

## 安裝與啟動

需求：Python 3.11 以上及 `pandas`。

在專案根目錄執行：

```powershell
py -m pip install pandas
py python/cli_ui_v3.py
```

啟動時會自動嘗試同步一次。首次執行時，程式依專案根目錄的 `sql/schema_sqlite.sql` 建立 `python/data.db`。

## 設定

共用設定放在 `python/config.py`：

| 設定 | 用途 |
| --- | --- |
| `WORKER_URL` | Worker 網址，預設為 `https://dev.ainoland.com`。 |
| `DEVICE_ID` | 要讀取的節點 ID；必須和 D1 `sensor_nodes.device_id` 完全一致。 |
| `TOKEN_PATH` | 讀取金鑰位置，預設為專案根目錄的 `worker/PYTHON_READ_TOKEN.key`。 |
| `DATABASE_PATH` | 本機資料庫位置，預設為 `python/data.db`。 |
| `SCHEMA_PATH` | SQLite schema 位置，預設為根目錄的 `sql/schema_sqlite.sql`。 |

`worker/PYTHON_READ_TOKEN.key` 只放 Worker 的 `PYTHON_READ_TOKEN` 值，不要加入引號或變數名稱，也不要提交金鑰。雲端同步需要網路、有效金鑰、已部署的 Worker 與正確節點 ID。

目前 `DEVICE_ID` 設為 `esp32s-001`。請確認這個值與 D1 中已登錄的節點 ID 相同，也要與韌體本機 `private_config.h` 中的 `DEVICE_ID` 一致；節點 ID 不匹配時 API 可能正常回應但查無讀值。

Worker 的新版讀值 API 會在每筆讀值附上 `node_name`，來源是雲端 `sensor_nodes.name`。若 Worker 尚未部署這項 API 更新，Python 仍可讀取舊版回應，但無法同步雲端節點名稱。本機手動新增資料時，若節點尚未從雲端同步，暫以 `device_id` 作為節點名稱。

## CLI 選單

| 選項 | 功能 |
| --- | --- |
| `1` | 顯示最新有效溫濕度、台灣時間量測時間及舒適度提示。 |
| `2` | 以台灣日期範圍查詢資料，顯示整體統計、單日／單週平均及最近 10 筆有效紀錄。 |
| `3` | 驗證輸入範圍後，新增一筆資料到本機資料庫；不會上傳到雲端。 |
| `4` | 顯示本機資料總筆數、有效筆數及異常過濾筆數。 |
| `5` | 立即從 Worker 重新同步資料到本機。 |
| `6` | 調整本次執行期間使用的溫濕度合理範圍；程式重開後恢復預設值。 |
| `7` | 用讀取金鑰嘗試 `POST /api/readings`，確認 Worker 拒絕寫入。此功能會送出一次測試 POST 請求。 |
| `0` | 離開程式。 |

每個功能執行完會停留在結果畫面。輸入任意內容並按 Enter 後，程式會重新同步雲端、清除舊畫面，再顯示主選單與同步狀態。同步失敗時保留本機資料供查詢。

## 時間與資料規則

- Worker 回應中的 `measured_at_utc` 及 SQLite 時間欄位以 UTC 儲存。
- CLI 將顯示時間轉成 `Asia/Taipei`（UTC+8）；日期篩選轉成 Unix 秒數後查詢本機資料。
- 單週以週一至週日分組。
- 合理範圍預設為溫度 `0–60°C`、濕度 `0–100%`；超出範圍的資料只在分析時排除，不會從資料庫刪除。
- 同步使用 `(device_id, timestamp_unix)` 作為唯一鍵；重複讀值會更新本機溫度與濕度。
- 雲端已刪除的讀值不會因同步而自動從本機 `data.db` 移除。

## 查詢紀錄

v3 會將模式 1（目前狀態）、模式 2（歷史查詢）、模式 4（健康報告）及手動模式 5（雲端同步）的摘要追加到 `logs/cli_queries.jsonl`。每筆紀錄包含台灣時間 UTC+8、操作類型與筆數／篩選摘要，不包含感測值、token 或完整 API 回應。若無法寫入紀錄，CLI 會提示但仍繼續操作。

## 自動化測試

從 `python/` 目錄執行 v3 測試：

```powershell
py -m unittest discover -s tests/v3 -v
```

也可切換到 `python/tests/v3/` 後直接執行 `python test_core_v3.py`；此方式同樣會逐項列出測試名稱與 `ok`／`FAIL` 結果。

v3 測試涵蓋合理範圍過濾、舒適度提示、UTC+8 日／週分組、時間格式轉換、本機 SQLite 新增／更新與 Worker 分頁讀取。資料庫測試使用暫存檔，API 測試使用模擬 HTTP 回應，不會修改 `data.db` 或連線雲端。

原有 v2 測試及截圖已移至 `tests/v2/`。可從 `python/` 目錄執行：

```powershell
py -m unittest discover -s tests/v2 -v
```

也可在專案根目錄執行：

```powershell
py -m unittest discover -s python/tests/v2 -v
```

v2 測試會依測試檔位置尋找 `core_v02/`、`sensor_test_data.sql` 和 `cli_ui_v2.py`，不依賴目前工作目錄；測試仍只涵蓋 v2，不涵蓋 v3。

## Git 忽略規則

`.gitignore` 已排除 `*.db`、`__pycache__/`、`*.pyc`、`*.key` 及 `python/logs/`。請勿提交本機資料庫、Python 快取、查詢紀錄或真實 token。
