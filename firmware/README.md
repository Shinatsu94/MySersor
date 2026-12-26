# MySensor 韌體

## 檔案與用途

| 路徑 | 用途 |
| --- | --- |
| `esp32s-001/esp32s-001.ino` | 感測節點主韌體：AHT30 讀值、RTC 緩衝、Deep Sleep 與 Cloudflare Worker 批次上傳。 |
| `esp32s-001/private_config.example.h` | 本機設定檔範本。複製為同資料夾的 `private_config.h` 後填入設定；真實設定檔已由 `.gitignore` 排除。 |
| `esp32s_AHT30_tester/esp32s_AHT30_tester.ino` | AHT30 單獨測試程式，只透過序列埠輸出溫濕度，不會連線或上傳雲端。 |

## 主韌體行為

`esp32s-001.ino` 目前使用以下設定：

- 每 60 秒採樣一次 AHT30，I2C 位址為 `0x38`。
- SDA／SCL 設為 GPIO 21／22，I2C 時脈為 50 kHz。
- 每次最多讀取 10 次，重試間隔 1 秒。
- 使用 RTC 保留記憶體保存最多 500 筆，緩衝區滿時覆寫最舊資料。
- 平常每 60 分鐘嘗試將緩衝資料批次 POST 至 Worker；按板載 BOOT 按鈕可提早喚醒並立即嘗試上傳。只有 Worker 回覆成功、節點 ID 相符且確認筆數完整時才清空該批資料；失敗時保留資料，下一個排程時段再試。
- 透過 `WiFiMulti` 依序搜尋本機設定的多組 Wi-Fi；網路需能連網，且 ESP32 使用 2.4 GHz Wi-Fi。
- 透過 NTP 伺服器 `pool.ntp.org`、`time.cloudflare.com`、`time.google.com` 取得 UTC Unix 時間，最多等待 30 秒。冷啟動沒有有效 RTC 時間時，必須先成功同步 NTP；RTC 時間軸有效時，NTP 暫時失敗會沿用 RTC 推算時間，不阻止採樣或既有資料上傳。
- 板載 GPIO2 藍色 LED 狀態：採樣成功短閃一次、AHT30 讀取失敗閃兩次、Worker 確認整批上傳成功長亮約 0.7 秒、上傳失敗快閃五次；進入 Deep Sleep 前熄滅。紅色電源 LED 不受程式控制。
- 每次 Deep Sleep 設定 60 秒定時喚醒，並以 GPIO0（板載 BOOT 按鈕）作為外部喚醒來源。按下後需放開按鈕，程式才會繼續執行。

韌體檔中的註解指出 GPIO 21／22 是傳統 ESP32／NodeMCU-32 的接線設定，並提醒使用 ESP32-C3 時要調整腳位。專案其他文件以 ESP32-C3 SuperMini 為規劃目標，因此燒錄前請依實際開發板和接線核對 SDA、SCL，不能直接假設目前腳位適用 C3。

RTC 保留資料可跨 Deep Sleep 保存，但完全斷電或 RTC 狀態失效時，未上傳資料可能遺失。每分鐘一筆時，500 筆約可保存 8 小時 20 分鐘；緩衝區滿後會覆寫最舊資料。

## 建置與本機設定

1. 使用 Arduino IDE 開啟 `esp32s-001/esp32s-001.ino`，安裝並選擇與實際開發板相符的 ESP32 Arduino board package。
2. 將 `private_config.example.h` 複製成同資料夾的 `private_config.h`。
3. 在 `WIFI_NETWORKS` 陣列填入一組或多組 `{ "SSID", "密碼" }`，再填入 `DEVICE_ID`、`DEVICE_WRITE_TOKEN` 與 `TLS_ROOT_CA`。
4. `DEVICE_ID` 必須與 D1 `sensor_nodes.device_id` 完全相同，節點需已登錄且啟用。`DEVICE_WRITE_TOKEN` 必須對應 Worker 的 `DEVICE_WRITE_TOKEN` Secret。
5. `TLS_ROOT_CA` 必須填入可驗證 Worker HTTPS 憑證鏈的 PEM 根憑證；範本中的提示文字不是有效憑證。韌體未設定憑證時會停止上傳，不會改用未驗證 TLS。
6. 依板型確認 I2C 腳位後編譯、燒錄，開啟 115200 baud 序列埠檢視連線、感測與上傳訊息。

BOOT 按鈕可在 Deep Sleep 期間觸發提早喚醒與上傳。請短按後放開；不要在按住 BOOT 時按 EN／重置或重新上電，以免進入 ESP32 燒錄模式。

`private_config.h` 含 Wi-Fi 密碼與裝置寫入 token，不得提交至 Git。範本中的空值只供參考，不能直接用來上傳。

## AHT30 單獨測試

開啟 `esp32s_AHT30_tester/esp32s_AHT30_tester.ino`，確認程式的 SDA／SCL 與實際接線相符。此測試程式每 3 秒讀取一次，檢查 I2C 回應、忙碌狀態及 CRC，並在序列埠顯示溫度與濕度。`uploadToCloud()` 目前是空函式，不會上傳資料。

## 相關文件

- 專案共用架構、資料表與 API 規格：根目錄 [`README.md`](../README.md)
- Worker 設定與 API 部署方式：[`worker/README.md`](../worker/README.md)
- Python CLI 與讀取設定：[`python/README.md`](../python/README.md)
