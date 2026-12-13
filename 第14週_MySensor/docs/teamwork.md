# MySensor 分工與開發紀錄（V0.2）

* **專案名稱**：MySensor：智慧溫濕度監測與遠端冷氣控制系統
* **組員分工**：
  * **41243154 蔡品辰（組長）**：ESP32-C3 SuperMini 韌體與 AHT20／RTC 緩衝設計、Cloudflare Worker 與 D1 資料庫架構、FR-01 環境舒適度加權評分與冷氣操作建議、FR-02 遠端直接控制與紅外線發射模組整合。
  * **41243109 謝於潔（組員）**：FR-03 溫濕度資料撈取、Pandas 異常值與空值清洗、統計分析模組重構（`core_v02/analyzer.py`）與自動化單元測試（`tests/test_analyzer.py`）。

---

## 一、V0.1 到 V0.2 演進與調整

1. **V0.1 初版原型（`prototype_v01/main.py`）**：
   * 使用 Python 內建 `sqlite3` 在記憶體載入 `sensor_test_data.sql`（50 筆模擬資料），搭配 `pandas` 過濾空值與超出範圍的溫濕度讀值，並定時印出最新有效狀態。
2. **V0.2 模組化重構（`core_v02/analyzer.py` 與 `tests/test_analyzer.py`）**：
   * 將原本寫在單一腳本的流程拆分為 `SensorDataAnalyzer` 類別，提供 `load_data()`、`clean_data()`、`get_latest()` 與 `get_summary_stats()` 方法，讓主程式與單元測試能獨立呼叫。
   * 配合組長擬定的系統規格（`docs/system_spec.md`），確認資料庫由原 MySQL 改為 SQLite／Cloudflare D1 架構，並記錄未來串接 Worker `GET /api/readings` 時須對齊 `temperature_c`、`relative_humidity_pct` 欄位與 UTC 轉 UTC+8 分組規則。
3. **單元測試建立與驗證**：
   * 撰寫 4 項 `unittest` 測試案例（異常與空值過濾、最新有效筆數與數值驗證、高低溫濕超標次數統計、空 DataFrame 防呆），於根目錄執行全數通過並截圖存為 `tests/test_result.png`。

---

## 二、AI 協作與除錯紀錄

* **使用的 AI 工具**：Gemini、Codex。
* **AI 協助內容**：
  * 協助建立 `sensor_test_data.sql` 模擬資料與 `prototype_v01/main.py` 初期除錯（修正 SQLite 載入方式、VS Code 直譯器設定與自動遞增欄位語法轉換）。
  * 協助將 V0.1 腳本重構為 `SensorDataAnalyzer` 類別與 `unittest` 測試案例，並整理 `README.md` 與 `docs/` 技術文件。
* **正確性確認方式**：
  * 實際在專案根目錄執行 `python -m unittest discover -s tests -v` 確認 4 項測試全數通過（`OK`）。
  * 人工核對 `sensor_test_data.sql` 中埋入的 5 筆異常／空值資料（原始 50 筆、清洗後 45 筆）與最新一筆數值（`23.1°C`、`53.1%`）是否一致。

---

## 三、後續待完成事項

* 待組長完成 FR-01 加權評分／紅外線控制程式與 FR-02 遠端控制串接後，補齊對應模組與測試案例。
* 完成 `docs/class_diagram.png` 與 `docs/module_diagram.png` 兩張架構圖，確認全部檔案與執行指令無誤後打包繳交。
