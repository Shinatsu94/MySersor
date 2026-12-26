# Worker 與資料上傳工具

本目錄包含 MySensor Cloudflare Worker，以及用來讀取和匯入感測資料的 Python 範例。Worker 提供受 token 保護的 D1 寫入與讀取 API；Python 工具透過 HTTPS 呼叫 API，不直接連線 D1。

根目錄 [README.md](../README.md) 的 §8 說明專案共用 API 契約；本文件補充本目錄程式的設定與操作方式。資料表結構以 [`sql/schema_sqlite.sql`](../sql/schema_sqlite.sql) 為準。

## 檔案用途

| 檔案 | 用途 |
| --- | --- |
| [`worker.js`](worker.js) | Cloudflare Worker 入口；提供服務狀態檢查、讀取及寫入 API。 |
| [`read_test.py`](read_test.py) | Python 讀取範例，分頁列出指定節點的感測資料。 |
| [`csv_upload.py`](csv_upload.py) | 先查詢既有資料，再把 CSV 中新的讀值分批上傳。 |
| `data.csv` | CSV 匯入資料；目前由 `.gitignore` 排除，不納入 Git。 |
| `*_TOKEN.key` | 本機 token 檔；由 `.gitignore` 的 `*.key` 規則排除，不納入 Git。 |

## 部署前設定

### 1. 準備 D1

在 Cloudflare 建立 D1 資料庫，並套用 [`schema_sqlite.sql`](../sql/schema_sqlite.sql)。資料庫必須包含 `sensor_nodes` 和 `sensor_readings` 資料表；裝置的 `device_id` 須先登錄於 `sensor_nodes`，且 `is_active` 必須為 `1` 才能上傳。

### 2. 建立 Worker 並連結 D1

在 Cloudflare Dashboard 建立或選取 Worker，將 [`worker.js`](worker.js) 設為入口程式。於 Worker 的設定新增 D1 database binding：

- 變數名稱：`DB`
- 資料庫：選取已套用 schema 的 D1 資料庫
- 正式環境：正式部署時使用正式值

Worker 透過 `env.DB` 使用此 binding；名稱必須是 `DB`。

### 3. 設定 Worker Secrets

在 Worker 的「執行時變數與機密」新增兩項**秘密**，並選擇要套用的環境：

| 金鑰名稱 | 用途 |
| --- | --- |
| `DEVICE_WRITE_TOKEN` | 裝置或 `csv_upload.py` 呼叫 POST 寫入 API。 |
| `PYTHON_READ_TOKEN` | `read_test.py` 和 `csv_upload.py` 呼叫 GET 讀取 API。 |

請為兩者使用不同的高強度隨機值。設定值不會自動填入本機程式；請把對應 token 的值分別存入本機 `DEVICE_WRITE_TOKEN.key` 和 `PYTHON_READ_TOKEN.key`。每個檔案只放 token 本身，不加引號或變數名稱。不要把 token 寫入程式碼或提交到 Git。

### 4. 部署與確認

完成 binding 和 Secrets 設定後，儲存並部署 Worker。若已設定自訂網域，Python 範例中的 `WORKER_URL` 應使用該網址；目前範例使用 `https://dev.ainoland.com`。`workers.dev` 網址也可使用，但須確認 Cloudflare 安全設定允許 Python 用戶端請求。

服務狀態檢查路徑為 `GET /health`，回傳 `{"ok":true}`，表示 Worker 有回應。此檢查不會確認 D1 binding 或 token 是否正確；要確認讀取功能，請執行 `read_test.py`。

## API 使用方式

### 寫入：`POST /api/readings`

使用 `Authorization: Bearer <DEVICE_WRITE_TOKEN>`，並設定 `Content-Type: application/json`。請求範例：

```json
{
  "device_id": "esp32c3-001",
  "readings": [
    {
      "timestamp_unix": 1795447800,
      "temperature_c": 25.1,
      "relative_humidity_pct": 70
    }
  ]
}
```

每批至少一筆、最多 500 筆；請求主體上限為 128 KiB。時間戳必須是 `0` 至 `4294967295` 的 Unix 整數秒，溫度範圍為 `-327.68` 至 `327.67` °C，濕度範圍為 `0` 至 `100`%。Worker 會先驗證整批資料、檢查節點存在且啟用，再以 D1 batch 寫入。成功回應包含 `accepted_readings`。

資料庫的唯一鍵是 `(device_id, timestamp_unix)`。**直接呼叫此 API 時，若相同裝置和時間戳已存在，Worker 會更新原有列的溫度與濕度（UPSERT），不會拒絕整批。**

### 讀取：`GET /api/readings`

使用 `Authorization: Bearer <PYTHON_READ_TOKEN>`。可用以下查詢參數篩選：

| 參數 | 說明 |
| --- | --- |
| `device_id` | 節點 ID；省略時不按節點篩選。 |
| `start_unix` | 起始 Unix 秒，包含此時間。 |
| `end_unix` | 結束 Unix 秒，不包含此時間。 |
| `limit` | 每頁筆數，預設 100，範圍 1–500。 |
| `page` | 頁碼，從 1 開始，預設 1。 |

回應包含 `readings` 陣列和分頁資訊 `has_more`、`next_page`。讀值欄位包括 `device_id`、`node_name`（來自雲端 `sensor_nodes.name`）、`timestamp_unix`、`measured_at_utc`、`temperature_c`、`relative_humidity_pct` 和 `received_at`。Worker 僅執行固定查詢，不接受任意 SQL。

Python v3 會以 `node_name` 更新本機節點資料，因此若雲端仍執行舊版 Worker，請先部署包含 `node_name` 查詢欄位的目前 `worker.js`。節點名稱的來源是 D1 `sensor_nodes.name`，不在 Python 設定檔中另存一份預設名稱。

## Python 範例

兩個 Python 範例只使用 Python 標準函式庫，不需額外安裝套件。在命令提示字元切換到本目錄後執行：

```cmd
python read_test.py
python csv_upload.py
```

程式會依 `__file__` 從程式所在目錄讀取 token 和 CSV，因此從本目錄執行最容易理解；程式不會將 token 印出。執行前確認 `DEVICE_ID`、`WORKER_URL` 和本機 token 檔符合你的設定。

`read_test.py` 與 `csv_upload.py` 各自有 `DEVICE_ID`、`WORKER_URL` 常數，必須使用已登錄於 D1 的節點 ID 和對應 Worker 網址；它們不會自動讀取 `python/config.py`。

### `read_test.py`

使用 `PYTHON_READ_TOKEN.key` 呼叫 GET API，依 `DEVICE_ID` 查詢資料並逐頁輸出。預設每頁 100 筆；如果沒有資料，會正常結束但不輸出讀值。

### `csv_upload.py`

輸入檔為本目錄的 `data.csv`，必須含有以下欄位：

```csv
time,temperature_c,relative_humidity_pct
2026-11-23 15:30,25.1,70
```

`time` 格式為 `YYYY-MM-DD HH:MM`，程式按 UTC 解讀並轉成 Unix 秒。程式先使用 `PYTHON_READ_TOKEN.key` 查詢該節點在 CSV 時間範圍內的既有紀錄，再只使用 `DEVICE_WRITE_TOKEN.key` 上傳尚未存在的時間戳；CSV 內相同時間戳也只保留第一筆。新資料最多每批 500 筆，程式會顯示讀取、略過及上傳筆數。

此去重是匯入程式先查詢再寫入的流程。Worker 本身仍採 UPSERT；若其他來源恰好在查詢完成後、POST 寫入前新增相同時間戳，Worker 仍可能更新那筆資料。每次執行前請確認 `DEVICE_ID` 和 `WORKER_URL` 指向預期的節點與環境。

## 常見錯誤

| 狀況 | 檢查方向 |
| --- | --- |
| HTTP 401 | 檢查讀取／寫入使用的 token 是否配對、是否有多餘空白，以及 Worker 是否部署了相同的 Secret。 |
| HTTP 403 | 檢查節點是否停用；若回應本文是 Cloudflare `1010`，先使用自訂網域，並確認 Cloudflare 的安全規則允許此 API 用戶端。 |
| HTTP 404（API 路徑） | 確認網址包含 `/api/readings`，並確認 Worker 已部署目前版本。 |
| HTTP 404（節點） | 確認 `device_id` 已在 D1 的 `sensor_nodes` 登錄。 |
| HTTP 500 | 確認 `DB` D1 binding、對應環境的 Secrets 和 D1 schema 均已設定。 |
| 找不到 `.key` 檔 | 確認 token 檔位於 Python 程式同一資料夾，檔名大小寫／底線正確，且內容只有 token。 |

