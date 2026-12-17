import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

# urlopen 需要完整網址，包含 https://；只寫主機名稱會造成 URL 格式錯誤。
WORKER_URL = "https://dev.ainoland.com"
#WORKER_URL = "https://mysensor-api.aged-frost-0076.workers.dev"
DEVICE_ID = "esp32c3-001"

# 以本程式檔案所在資料夾尋找金鑰檔，不受從哪個資料夾啟動 Python 影響。
# 檔案內容應只有 PYTHON_READ_TOKEN 的值，不要包含變數名稱或引號。
token_file = Path(__file__).resolve().with_name("PYTHON_READ_TOKEN.key")
try:
    token = token_file.read_text(encoding="utf-8").strip()
except FileNotFoundError as error:
    raise SystemExit(
        f"找不到金鑰檔：{token_file}\n"
        "請將 PYTHON_READ_TOKEN 的值存入此檔案。"
    ) from error

if not token:
    raise SystemExit(f"金鑰檔是空的：{token_file}")

page = 1

while True:
    # 這些條件可以依需求調整。時間範圍是 Unix 秒：
    # start_unix 包含該秒，end_unix 不包含該秒。
    query = urlencode({
        "device_id": DEVICE_ID,
        "limit": 100,
        "page": page,
    })

    request = Request(
        f"{WORKER_URL.rstrip('/')}/api/readings?{query}",
        # workers.dev 會檢查用戶端標記；urllib 的預設 User-Agent 可能觸發 1010。
        # 使用能識別本程式的名稱，不要偽裝成一般瀏覽器。
        headers={
            "Authorization": f"Bearer {token}",
            "User-Agent": "MySensor-DataClient/1.0",
            "Accept": "application/json",
        },
        method="GET",
    )

    try:
        with urlopen(request, timeout=20) as response:
            result = json.load(response)
    except HTTPError as error:
        # 回應本文通常會包含 Worker 的錯誤說明，例如 401、404 或 500。
        detail = error.read().decode("utf-8", errors="replace")
        raise SystemExit(
            f"Worker 回覆 HTTP {error.code}。\n"
            f"網址：{request.full_url}\n"
            f"回應：{detail}"
        ) from error
    except URLError as error:
        raise SystemExit(
            f"無法連線到 Worker：{error.reason}\n"
            f"請確認網址正確且網路可連線：{request.full_url}"
        ) from error
    except json.JSONDecodeError as error:
        raise SystemExit("Worker 回傳的內容不是有效 JSON，請確認網址指向正確的 Worker API。") from error

    # 檢查必要欄位，讓 Worker 設定或部署版本不符時容易辨認。
    if not isinstance(result, dict) or "readings" not in result or "has_more" not in result:
        raise SystemExit(f"Worker 回應格式不符合預期：{result}")

    for reading in result["readings"]:
        print(reading)

    # 有下一頁就繼續查，沒有則結束。
    if not result["has_more"]:
        break
    if not result.get("next_page"):
        raise SystemExit("Worker 表示還有下一頁，但沒有提供 next_page。")
    page = result["next_page"]
