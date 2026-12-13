# MySensor：智慧溫濕度監測與遠端冷氣控制系統（第 14 週 V0.2）

四資工四甲專題實作（第 14 週作業）  
組員：41243154 蔡品辰（組長）、41243109 謝於潔

---

## 專案目錄結構

    第14週_2人組_MySensor/
    ├── README.md
    ├── sensor_test_data.sql
    ├── docs/
    │   ├── system_spec.md
    │   ├── requirements.md
    │   ├── class_diagram.png
    │   ├── module_diagram.png
    │   ├── test_plan.md
    │   └── teamwork.md
    ├── prototype_v01/
    │   └── main.py
    ├── core_v02/
    │   ├── __init__.py
    │   └── analyzer.py
    └── tests/
        ├── __init__.py
        ├── test_analyzer.py
        └── test_result.png

---

## 環境需求與套件安裝

* **Python 版本**：Python 3.11 以上（建議使用與 VS Code 相同的直譯器環境）
* **必要套件**：`pandas`（`sqlite3`、`unittest`、`os`、`time` 為 Python 內建模組）

在專案根目錄安裝所需套件：

    pip install pandas

---

## 實際執行指令

> **注意**：請務必在專案根目錄（`D:\第14週_2人組_MySensor`）下執行以下指令，以確保模組 `import` 路徑與 `sensor_test_data.sql` 相對路徑正確。

### 1. 執行單元測試

    python -m unittest discover -s tests -v

### 2. 執行 V0.1 原型程式

    python prototype_v01/main.py

### 3. 驗證 V0.2 核心模組（`SensorDataAnalyzer`）

    python -c "from core_v02.analyzer import SensorDataAnalyzer; a = SensorDataAnalyzer(db_path=':memory:', sql_file='sensor_test_data.sql'); df = a.clean_data(a.load_data()); print('最新:', a.get_latest(df)); print('統計:', a.get_summary_stats(df))"

---

## 文件與模組導覽

* **`docs/system_spec.md`**：系統規格與開發流程說明（ESP32-C3 採樣與 RTC 緩衝、Cloudflare Worker 與 D1 資料契約、冷氣控制情境與驗收流程）。
* **`docs/requirements.md`**：核心功能與需求對應說明。
* **`docs/test_plan.md`**：單元測試與情境測試計畫表。
* **`docs/teamwork.md`**：組員分工、V0.1 至 V0.2 重構歷程與 AI 協作紀錄。
* **`docs/class_diagram.png`、`docs/module_diagram.png`**：UML 類別圖與模組架構圖。
* **`core_v02/analyzer.py`**：封裝 `SensorDataAnalyzer` 類別，負責 SQLite 讀取、異常與空值清洗、最新紀錄擷取與統計計算。
* **`tests/test_analyzer.py`、`tests/test_result.png`**：自動化單元測試與執行通過截圖。
* **`prototype_v01/main.py`**：第 13 週初版原型，載入 `sensor_test_data.sql` 並定時印出最新有效溫濕度。