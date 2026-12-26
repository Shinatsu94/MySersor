"""封裝 Cloudflare Worker 感測資料 API 的 HTTP 請求與回應處理。"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

from config import DEVICE_ID, TOKEN_PATH, WORKER_URL


class CloudSensorRepository:
    """透過 Worker 分頁讀取感測資料，並提供唯讀權限驗證。"""

    def __init__(
        self,
        worker_url: str = WORKER_URL,
        device_id: str = DEVICE_ID,
        token_path: str | Path = TOKEN_PATH,
    ) -> None:
        """設定 Worker 網址、預設節點與本機讀取金鑰檔路徑。"""
        self.worker_url = worker_url.rstrip("/")
        self.device_id = device_id
        self.token_path = Path(token_path)

    def _load_token(self) -> str:
        """讀取並檢查 Bearer token；檔案不存在或內容空白時回報錯誤。"""
        if not self.token_path.exists():
            raise FileNotFoundError(f"找不到雲端讀取金鑰：{self.token_path}")
        token = self.token_path.read_text(encoding="utf-8").strip()
        if not token:
            raise ValueError(f"金鑰檔內容為空：{self.token_path}")
        return token

    def load_readings(
        self,
        limit: int = 100,
        start_unix: int | None = None,
        end_unix: int | None = None,
    ) -> pd.DataFrame:
        """呼叫 GET /api/readings 取得所有符合條件的頁面資料。

        `limit` 為每頁筆數；`start_unix` 與 `end_unix` 是選填的 Unix 秒數界線。
        回傳欄位依 Worker API 的讀值格式整理成 DataFrame。
        """
        token = self._load_token()
        rows: list[dict] = []
        page = 1
        while True:
            # 每次請求只取一頁；依 Worker 回傳的 next_page 持續讀到最後一頁。
            params: dict[str, str | int] = {
                "device_id": self.device_id,
                "limit": limit,
                "page": page,
            }
            if start_unix is not None:
                params["start_unix"] = start_unix
            if end_unix is not None:
                params["end_unix"] = end_unix

            url = f"{self.worker_url}/api/readings?{urllib.parse.urlencode(params)}"
            request = urllib.request.Request(
                url,
                headers={
                    "Authorization": f"Bearer {token}",
                    "User-Agent": "MySensor-UserUI/1.0",
                    "Accept": "application/json",
                },
                method="GET",
            )
            try:
                with urllib.request.urlopen(request, timeout=15) as response:
                    payload = json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as error:
                # 保留 HTTP 狀態碼與 Worker 回應內容，方便使用者診斷授權或參數錯誤。
                detail = error.read().decode("utf-8", errors="ignore").strip()
                raise RuntimeError(f"雲端連線失敗（HTTP {error.code}）{detail}") from error
            except urllib.error.URLError as error:
                raise RuntimeError(f"無法連線到雲端服務：{error.reason}") from error

            rows.extend(payload.get("readings", []))
            if not payload.get("has_more"):
                break
            page = int(payload.get("next_page", page + 1))

        # 空結果也回傳固定欄位，讓後續資料庫同步程式不需處理不同欄位形狀。
        columns = [
            "device_id",
            "node_name",
            "timestamp_unix",
            "measured_at_utc",
            "temperature_c",
            "relative_humidity_pct",
            "received_at",
        ]
        if not rows:
            return pd.DataFrame(columns=columns)
        frame = pd.DataFrame(rows)
        return frame[[column for column in columns if column in frame.columns]]

    def verify_read_only_token(self) -> tuple[bool, int, str]:
        """用讀取金鑰嘗試 POST 一筆測試讀值，回傳是否遭拒、HTTP 狀態與回應文字。

        這是權限驗證請求；若 Worker 接受寫入，`blocked` 會是 False。
        """
        token = self._load_token()
        body = json.dumps(
            {
                "device_id": self.device_id,
                "timestamp_unix": int(time.time()),
                "temperature_c": 25.0,
                "relative_humidity_pct": 60.0,
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            f"{self.worker_url}/api/readings",
            data=body,
            headers={
                "Authorization": f"Bearer {token}",
                "User-Agent": "MySensor-UserUI/1.0",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                detail = response.read().decode("utf-8", errors="ignore").strip()
                return False, int(response.status), detail
        except urllib.error.HTTPError as error:
            # 401 或 403 表示讀取金鑰沒有寫入權限，符合預期。
            detail = error.read().decode("utf-8", errors="ignore").strip()
            return error.code in (401, 403), int(error.code), detail
        except urllib.error.URLError as error:
            raise RuntimeError(f"無法連線到雲端服務：{error.reason}") from error

