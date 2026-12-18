"""將 data.csv 中尚未存在於 D1 的讀值上傳至 MySensor Worker。

使用方式：在 worker 資料夾執行 `python write_test.py`。
本程式只提交 CSV 中沒有重複時間戳的資料；時間以 UTC 解讀。

運作方式與重複資料處理：
1. 使用 PYTHON_READ_TOKEN 查詢 D1 中此裝置、CSV 時間範圍內的既有資料。
2. CSV 中已存在於 D1 的時間戳會在本機略過，不會送到寫入 API；CSV 內彼此重複的時間戳也只保留第一筆。
3. 其餘新資料使用 DEVICE_WRITE_TOKEN 分批送到 Worker。
4. Worker 目前採 UPSERT：若資料在上述查詢之後、寫入之前被其他來源新增，Worker 收到相同裝置與時間戳時會更新原資料。

因此，本程式會略過查詢時已存在的資料，但 Worker 本身收到重複資料仍會更新；查詢與寫入之間仍有極短的競爭時間。
"""

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


# 請使用已設定 D1 binding、兩組 token 的 Worker 網址。
WORKER_URL = "https://dev.ainoland.com"
DEVICE_ID = "esp32c3-001"
CSV_FILE = Path(__file__).resolve().with_name("data.csv")
READ_TOKEN_FILE = Path(__file__).resolve().with_name("PYTHON_READ_TOKEN.key")
WRITE_TOKEN_FILE = Path(__file__).resolve().with_name("DEVICE_WRITE_TOKEN.key")

# Worker 目前每次 POST 最多接受 500 筆。
MAX_BATCH_SIZE = 500


def load_token(token_file):
    """讀取純文字 token 檔；檔案中只應有 token 本身。"""
    try:
        token = token_file.read_text(encoding="utf-8").strip()
    except FileNotFoundError as error:
        raise SystemExit(f"找不到金鑰檔：{token_file}") from error

    if not token:
        raise SystemExit(f"金鑰檔是空的：{token_file}")
    return token


def api_json(path, token, method="GET", payload=None):
    """呼叫 Worker API，回傳 JSON；發生 HTTP 或連線錯誤時顯示原因。"""
    headers = {
        "Authorization": f"Bearer {token}",
        "User-Agent": "MySensor-DataClient/1.0",
        "Accept": "application/json",
    }
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    request = Request(
        f"{WORKER_URL.rstrip('/')}{path}",
        data=body,
        headers=headers,
        method=method,
    )

    try:
        with urlopen(request, timeout=30) as response:
            return json.load(response)
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise SystemExit(
            f"Worker 回覆 HTTP {error.code}。\n"
            f"網址：{request.full_url}\n"
            f"回應：{detail}"
        ) from error
    except URLError as error:
        raise SystemExit(
            f"無法連線到 Worker：{error.reason}\n"
            f"請確認網址和網路：{request.full_url}"
        ) from error
    except json.JSONDecodeError as error:
        raise SystemExit("Worker 回傳的內容不是有效 JSON。") from error


def read_csv_rows():
    """讀取 CSV、檢查必要欄位，並將時間與數值轉成 API 格式。"""
    if not CSV_FILE.exists():
        raise SystemExit(f"找不到 CSV 檔案：{CSV_FILE}")

    readings = []
    seen_timestamps = set()
    duplicate_csv_rows = 0

    try:
        with CSV_FILE.open("r", encoding="utf-8-sig", newline="") as csv_file:
            reader = csv.DictReader(csv_file)
            required_columns = {"time", "temperature_c", "relative_humidity_pct"}
            if not reader.fieldnames or not required_columns.issubset(reader.fieldnames):
                raise SystemExit(
                    "CSV 欄位需包含：time,temperature_c,relative_humidity_pct"
                )

            for line_number, row in enumerate(reader, start=2):
                try:
                    # CSV 的時間格式為 YYYY-MM-DD HH:MM；依既有資料契約視為 UTC。
                    measured_at = datetime.strptime(
                        row["time"].strip(), "%Y-%m-%d %H:%M"
                    ).replace(tzinfo=timezone.utc)
                    timestamp_unix = int(measured_at.timestamp())
                    temperature = float(row["temperature_c"])
                    humidity = float(row["relative_humidity_pct"])
                except (AttributeError, TypeError, ValueError) as error:
                    raise SystemExit(
                        f"CSV 第 {line_number} 列的時間或數值格式有誤：{error}"
                    ) from error

                if timestamp_unix in seen_timestamps:
                    duplicate_csv_rows += 1
                    continue
                seen_timestamps.add(timestamp_unix)

                if not -327.68 <= temperature <= 327.67:
                    raise SystemExit(
                        f"CSV 第 {line_number} 列 temperature_c 超出 Worker 接受範圍。"
                    )
                if not 0 <= humidity <= 100:
                    raise SystemExit(
                        f"CSV 第 {line_number} 列 relative_humidity_pct 必須介於 0 和 100。"
                    )

                readings.append({
                    "timestamp_unix": timestamp_unix,
                    "temperature_c": temperature,
                    "relative_humidity_pct": humidity,
                })
    except OSError as error:
        raise SystemExit(f"無法讀取 CSV：{error}") from error

    readings.sort(key=lambda reading: reading["timestamp_unix"])
    return readings, duplicate_csv_rows


def find_existing_timestamps(read_token, readings):
    """以 GET API 分頁查詢 CSV 時間範圍內已存在的紀錄。"""
    if not readings:
        return set()

    # end_unix 不包含該秒，因此加 1 可涵蓋 CSV 最後一筆的時間戳。
    start_unix = readings[0]["timestamp_unix"]
    end_unix = readings[-1]["timestamp_unix"] + 1
    existing = set()
    page = 1

    while True:
        query = urlencode({
            "device_id": DEVICE_ID,
            "start_unix": start_unix,
            "end_unix": end_unix,
            "limit": MAX_BATCH_SIZE,
            "page": page,
        })
        result = api_json(
            f"/api/readings?{query}",
            read_token,
        )

        if not isinstance(result, dict) or not isinstance(result.get("readings"), list):
            raise SystemExit(f"Worker 讀取 API 回應格式不符預期：{result}")

        for reading in result["readings"]:
            existing.add(int(reading["timestamp_unix"]))

        if not result.get("has_more"):
            break
        page = result.get("next_page")
        if not isinstance(page, int):
            raise SystemExit("Worker 表示還有下一頁，但 next_page 欄位無效。")

    return existing


def upload_new_readings(write_token, readings):
    """將新讀值分批 POST；已有時間戳的列不會送到寫入 API。"""
    uploaded = 0
    for start in range(0, len(readings), MAX_BATCH_SIZE):
        batch = readings[start : start + MAX_BATCH_SIZE]
        result = api_json(
            "/api/readings",
            write_token,
            method="POST",
            payload={"device_id": DEVICE_ID, "readings": batch},
        )

        if not isinstance(result, dict) or result.get("ok") is not True:
            raise SystemExit(f"Worker 未確認這批資料寫入成功：{result}")
        if result.get("accepted_readings") != len(batch):
            raise SystemExit(
                "Worker 確認的筆數與送出筆數不同："
                f"送出 {len(batch)} 筆，回覆 {result.get('accepted_readings')} 筆。"
            )
        uploaded += len(batch)

    return uploaded


def main():
    # GET 和 POST 使用不同 token，分別讀取和寫入。
    read_token = load_token(READ_TOKEN_FILE)
    write_token = load_token(WRITE_TOKEN_FILE)
    csv_readings, duplicate_csv_rows = read_csv_rows()

    if not csv_readings:
        print("CSV 沒有可上傳的資料列。")
        return

    existing_timestamps = find_existing_timestamps(read_token, csv_readings)
    new_readings = [
        reading for reading in csv_readings
        if reading["timestamp_unix"] not in existing_timestamps
    ]
    skipped_existing = len(csv_readings) - len(new_readings)

    print(f"CSV 有效且去除檔內重複後：{len(csv_readings)} 筆")
    print(f"CSV 內重複時間：略過 {duplicate_csv_rows} 列")
    print(f"D1 已存在相同時間：略過 {skipped_existing} 筆")
    print(f"準備上傳新資料：{len(new_readings)} 筆")

    uploaded = upload_new_readings(write_token, new_readings)
    print(f"完成：成功送出 {uploaded} 筆新資料。")


if __name__ == "__main__":
    main()
