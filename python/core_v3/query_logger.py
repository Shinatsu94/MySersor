"""將 CLI 查詢操作摘要追加寫入本機 JSON Lines 紀錄檔。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from config import QUERY_LOG_PATH

TAIPEI_TZ = timezone(timedelta(hours=8))


class QueryLogger:
    """以一行一筆 JSON 的格式記錄查詢時間、類型與摘要。"""

    def __init__(self, log_path: str | Path = QUERY_LOG_PATH) -> None:
        """設定查詢紀錄檔路徑；預設寫入 `python/logs/cli_queries.jsonl`。"""
        self.log_path = Path(log_path)

    def write(self, action: str, details: dict[str, Any]) -> bool:
        """追加一筆台灣時間查詢紀錄，成功回傳 True，寫入失敗回傳 False。"""
        record = {
            "logged_at_utc8": datetime.now(TAIPEI_TZ).isoformat(timespec="seconds"),
            "action": action,
            **details,
        }
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as log_file:
                log_file.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError:
            return False
        return True
