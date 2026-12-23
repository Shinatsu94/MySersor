import os
import sqlite3
import pandas as pd


class SensorRepository:
    def __init__(self, sql_file_path: str = "sensor_test_data.sql") -> None:
        self._sql_file_path = sql_file_path

    def _build_memory_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(":memory:")
        if not os.path.exists(self._sql_file_path):
            raise FileNotFoundError(f"找不到 SQL 檔案：{self._sql_file_path}")

        with open(self._sql_file_path, "r", encoding="utf-8") as file:
            sql_script = file.read()

        conn.executescript(sql_script)
        return conn

    def load_readings(self) -> pd.DataFrame:
        conn = self._build_memory_connection()
        try:
            tables_df = pd.read_sql_query(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name",
                conn,
            )
            if tables_df.empty:
                return pd.DataFrame(columns=["record_time", "temperature", "humidity"])

            table_name = str(tables_df.iloc[0]["name"])
            df = pd.read_sql_query(f"SELECT * FROM {table_name}", conn)
            return df
        finally:
            conn.close()