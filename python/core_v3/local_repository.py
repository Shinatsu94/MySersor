"""封裝本機 SQLite 快取資料庫的建立、查詢與寫入操作。"""

from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

import pandas as pd

from config import DATABASE_PATH, DEVICE_ID, SCHEMA_PATH


class LocalSensorRepository:
    """負責本機 `sensor_nodes` 與 `sensor_readings` 資料表存取。"""

    def __init__(
        self,
        db_path: str | Path = DATABASE_PATH,
        schema_path: str | Path = SCHEMA_PATH,
    ) -> None:
        """設定資料庫與 schema 路徑，並在資料庫尚不存在時初始化資料表。"""
        self.db_path = Path(db_path)
        self.schema_path = Path(schema_path)
        self._ensure_database()

    def _connect(self) -> sqlite3.Connection:
        """建立 SQLite 連線並啟用外鍵檢查。"""
        connection = sqlite3.connect(self.db_path)
        connection.execute("PRAGMA foreign_keys = ON;")
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        """提供會提交交易並確實關閉的 SQLite 連線內容區塊。"""
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _ensure_database(self) -> None:
        """若本機資料庫不存在，依共用 schema 建立資料表。"""
        if self.db_path.exists():
            return
        if not self.schema_path.exists():
            raise FileNotFoundError(f"找不到 schema_sqlite.sql：{self.schema_path}")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        sql_script = self.schema_path.read_text(encoding="utf-8")
        with self._connection() as connection:
            # 節點名稱由雲端同步取得；初始化時只建立 schema，不複製節點資料。
            connection.executescript(sql_script)

    def load_readings(
        self,
        start_unix: int | None = None,
        end_unix: int | None = None,
    ) -> pd.DataFrame:
        """讀取本機讀值，可選擇以 Unix 時間戳篩選起訖範圍。"""
        conditions: list[str] = []
        params: list[int] = []
        if start_unix is not None:
            conditions.append("timestamp_unix >= ?")
            params.append(start_unix)
        if end_unix is not None:
            conditions.append("timestamp_unix <= ?")
            params.append(end_unix)
        # SQL 欄位與條件固定；所有使用者提供的時間值透過參數綁定傳入。
        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"""
            SELECT device_id, timestamp_unix, measured_at_utc,
                   temperature_c, relative_humidity_pct, received_at
            FROM sensor_readings
            {where_clause}
            ORDER BY timestamp_unix ASC
        """
        with self._connection() as connection:
            return pd.read_sql_query(query, connection, params=params)

    def upsert_readings(self, frame: pd.DataFrame) -> int:
        """批次新增或更新雲端讀值，依 `(device_id, timestamp_unix)` 避免重複。

        回傳本次處理的資料列數；空 DataFrame 不執行資料庫寫入。
        """
        if frame.empty:
            return 0
        required = {
            "device_id",
            "timestamp_unix",
            "temperature_c",
            "relative_humidity_pct",
        }
        missing = required.difference(frame.columns)
        if missing:
            raise ValueError(f"雲端資料缺少必要欄位：{', '.join(sorted(missing))}")

        # 先整理成 SQLite 可接受的純量 tuple，再以 executemany 批次寫入。
        rows = [
            (
                str(row["device_id"]),
                int(row["timestamp_unix"]),
                float(row["temperature_c"]),
                float(row["relative_humidity_pct"]),
            )
            for _, row in frame.iterrows()
        ]
        with self._connection() as connection:
            for device_id in frame["device_id"].dropna().unique():
                # 讀值有外鍵，因此先同步節點；名稱優先採 API 的雲端 node_name。
                node_name = str(device_id)
                if "node_name" in frame.columns:
                    names = frame.loc[
                        frame["device_id"].astype(str) == str(device_id), "node_name"
                    ].dropna()
                    if not names.empty and str(names.iloc[0]).strip():
                        node_name = str(names.iloc[0]).strip()
                connection.execute(
                    """
                    INSERT INTO sensor_nodes (device_id, name) VALUES (?, ?)
                    ON CONFLICT (device_id) DO UPDATE SET name = excluded.name
                    """,
                    (str(device_id), node_name),
                )
            connection.executemany(
                """
                INSERT INTO sensor_readings
                    (device_id, timestamp_unix, temperature_c, relative_humidity_pct)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (device_id, timestamp_unix) DO UPDATE SET
                    temperature_c = excluded.temperature_c,
                    relative_humidity_pct = excluded.relative_humidity_pct
                """,
                rows,
            )
        return len(rows)

    def add_reading(
        self,
        temperature_c: float,
        relative_humidity_pct: float,
        device_id: str = DEVICE_ID,
    ) -> str:
        """新增一筆手動讀值至本機，並回傳對應的 UTC 量測時間文字。"""
        timestamp_unix = int(time.time())
        measured_at_utc = datetime.fromtimestamp(
            timestamp_unix, tz=timezone.utc
        ).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        with self._connection() as connection:
            # 手動新增時若節點尚未由雲端同步，先以 ID 作暫用名稱滿足外鍵。
            connection.execute(
                "INSERT OR IGNORE INTO sensor_nodes (device_id, name) VALUES (?, ?)",
                (device_id, device_id),
            )
            connection.execute(
                """
                INSERT INTO sensor_readings
                    (device_id, timestamp_unix, temperature_c, relative_humidity_pct)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (device_id, timestamp_unix) DO UPDATE SET
                    temperature_c = excluded.temperature_c,
                    relative_humidity_pct = excluded.relative_humidity_pct
                """,
                (device_id, timestamp_unix, temperature_c, relative_humidity_pct),
            )
        return measured_at_utc

