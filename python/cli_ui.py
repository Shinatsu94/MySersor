from datetime import datetime, timedelta, timezone
import json
import os
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
import pandas as pd

from core_v02.cleaner import SensorCleaner
from core_v02.models import SensorThresholds
from core_v02.repository import SensorRepository

TW_TZ = timezone(timedelta(hours=8))


class CloudSensorRepository:
    """透過 HTTPS GET API 從雲端讀取感測資料（對齊 schema_sqlite.sql 欄位）。"""

    def __init__(
        self,
        worker_url: str = "https://dev.ainoland.com",
        device_id: str = "esp32c3-001",
        token_path: str = os.path.join("worker", "PYTHON_READ_TOKEN.key"),
    ) -> None:
        self.worker_url = worker_url.rstrip("/")
        self.device_id = device_id
        self.token_path = token_path

    def _load_token(self) -> str:
        if not os.path.exists(self.token_path):
            raise FileNotFoundError(f"找不到雲端讀取金鑰：{self.token_path}")
        with open(self.token_path, "r", encoding="utf-8") as file:
            token = file.read().strip()
        if not token:
            raise ValueError(f"金鑰檔內容為空：{self.token_path}")
        return token

    def load_readings(
        self,
        limit: int = 100,
        start_unix: int | None = None,
        end_unix: int | None = None,
    ) -> pd.DataFrame:
        token = self._load_token()
        all_rows: list[dict] = []
        page = 1

        while True:
            params: dict[str, str | int] = {
                "device_id": self.device_id,
                "limit": limit,
                "page": page,
            }
            if start_unix is not None:
                params["start_unix"] = start_unix
            if end_unix is not None:
                params["end_unix"] = end_unix

            query = urllib.parse.urlencode(params)
            url = f"{self.worker_url}/api/readings?{query}"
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
                detail = error.read().decode("utf-8", errors="ignore").strip()
                raise RuntimeError(f"雲端連線失敗（HTTP {error.code}）{detail}") from error
            except urllib.error.URLError as error:
                raise RuntimeError(f"無法連線到雲端服務：{error.reason}") from error

            all_rows.extend(payload.get("readings", []))
            if not payload.get("has_more"):
                break
            page = int(payload.get("next_page", page + 1))

        columns = [
            "device_id",
            "timestamp_unix",
            "measured_at_utc",
            "temperature_c",
            "relative_humidity_pct",
            "received_at",
        ]
        if not all_rows:
            return pd.DataFrame(columns=columns)

        df = pd.DataFrame(all_rows)
        return df[[col for col in columns if col in df.columns]]

    def verify_read_only_token(self) -> tuple[bool, int, str]:
        """用讀取金鑰嘗試呼叫 POST /api/readings，確認無法寫入。"""
        token = self._load_token()
        url = f"{self.worker_url}/api/readings"
        body = json.dumps(
            {
                "device_id": self.device_id,
                "timestamp_unix": int(time.time()),
                "temperature_c": 25.0,
                "relative_humidity_pct": 60.0,
            }
        ).encode("utf-8")

        request = urllib.request.Request(
            url,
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
            detail = error.read().decode("utf-8", errors="ignore").strip()
            return error.code in (401, 403), int(error.code), detail
        except urllib.error.URLError as error:
            raise RuntimeError(f"無法連線到雲端服務：{error.reason}") from error


class InteractiveSensorRepository(SensorRepository):
    """本機 SQLite 快取資料庫，自動尋找 schema_sqlite.sql 並支援批次同步。"""

    def __init__(
        self,
        sql_file_path: str | None = None,
        db_file_path: str = "mysensor_v03.db",
    ) -> None:
        resolved_sql_path = self._resolve_sql_path(sql_file_path)
        super().__init__(resolved_sql_path)
        self._db_file_path = db_file_path
        self._ensure_database()

    @staticmethod
    def _resolve_sql_path(sql_file_path: str | None) -> str:
        candidates = []
        if sql_file_path:
            candidates.append(sql_file_path)
        candidates.extend([os.path.join("sql", "schema_sqlite.sql"), "schema_sqlite.sql"])

        for path in candidates:
            if os.path.exists(path):
                return path
        checked = "、".join(candidates)
        raise FileNotFoundError(f"找不到 schema_sqlite.sql（已檢查：{checked}）")

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_file_path)
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _ensure_database(self) -> None:
        if os.path.exists(self._db_file_path):
            return
        self._sql_file_path = self._resolve_sql_path(self._sql_file_path)
        with open(self._sql_file_path, "r", encoding="utf-8") as file:
            sql_script = file.read()

        conn = self._connect()
        try:
            conn.executescript(sql_script)
            conn.execute(
                "INSERT OR IGNORE INTO sensor_nodes (device_id, name) VALUES (?, ?)",
                ("esp32c3-001", "虎尾租屋處"),
            )
            conn.commit()
        finally:
            conn.close()

    def load_readings(
        self,
        start_unix: int | None = None,
        end_unix: int | None = None,
    ) -> pd.DataFrame:
        conditions: list[str] = []
        params: list[int] = []
        if start_unix is not None:
            conditions.append("timestamp_unix >= ?")
            params.append(start_unix)
        if end_unix is not None:
            conditions.append("timestamp_unix <= ?")
            params.append(end_unix)

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        sql = f"""
            SELECT
                device_id,
                timestamp_unix,
                measured_at_utc,
                temperature_c,
                relative_humidity_pct,
                received_at
            FROM sensor_readings
            {where_clause}
            ORDER BY timestamp_unix ASC
        """
        conn = self._connect()
        try:
            return pd.read_sql_query(sql, conn, params=params)
        finally:
            conn.close()

    def upsert_readings(self, df: pd.DataFrame) -> int:
        """將雲端抓回來的 DataFrame 批次寫入本機 SQLite（依唯一鍵避免重複）。"""
        if df.empty:
            return 0

        conn = self._connect()
        try:
            device_ids = df["device_id"].dropna().unique().tolist()
            for dev_id in device_ids:
                conn.execute(
                    "INSERT OR IGNORE INTO sensor_nodes (device_id, name) VALUES (?, ?)",
                    (str(dev_id), "虎尾租屋處"),
                )

            rows = [
                (
                    str(row["device_id"]),
                    int(row["timestamp_unix"]),
                    float(row["temperature_c"]),
                    float(row["relative_humidity_pct"]),
                )
                for _, row in df.iterrows()
            ]
            conn.executemany(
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
            conn.commit()
            return len(rows)
        finally:
            conn.close()

    def add_reading(
        self,
        temperature_c: float,
        relative_humidity_pct: float,
        device_id: str = "esp32c3-001",
    ) -> str:
        ts_unix = int(time.time())
        utc_str = datetime.fromtimestamp(ts_unix, tz=timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S.000Z"
        )
        conn = self._connect()
        try:
            conn.execute(
                "INSERT OR IGNORE INTO sensor_nodes (device_id, name) VALUES (?, ?)",
                (device_id, "虎尾租屋處"),
            )
            conn.execute(
                """
                INSERT INTO sensor_readings
                    (device_id, timestamp_unix, temperature_c, relative_humidity_pct)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (device_id, timestamp_unix) DO UPDATE SET
                    temperature_c = excluded.temperature_c,
                    relative_humidity_pct = excluded.relative_humidity_pct
                """,
                (device_id, ts_unix, temperature_c, relative_humidity_pct),
            )
            conn.commit()
            return utc_str
        finally:
            conn.close()


class MySensorUserUI:
    """本地優先（Local-First）的 MySensor 居家環境溫濕度管家。"""

    def __init__(self) -> None:
        self.thresholds = SensorThresholds()
        self.local_repo = InteractiveSensorRepository()
        self.cloud_repo = CloudSensorRepository()
        self.cleaner = SensorCleaner(self.thresholds)
        self.last_sync_status = "尚未同步"

    def sync_from_cloud(
        self,
        start_unix: int | None = None,
        end_unix: int | None = None,
        silent: bool = False,
    ) -> None:
        """從雲端 GET API 抓取最新資料，存入本機 mysensor_v03.db。"""
        if not silent:
            print("\n正在從雲端同步資料至本機資料庫...")
        try:
            cloud_df = self.cloud_repo.load_readings(
                start_unix=start_unix, end_unix=end_unix
            )
            count = self.local_repo.upsert_readings(cloud_df)
            now_tw = datetime.now(TW_TZ).strftime("%H:%M:%S")
            self.last_sync_status = f"已同步 {count} 筆（{now_tw}）"
            if not silent:
                print(f"同步完成！已寫入／更新 {count} 筆資料至 mysensor_v03.db。")
        except Exception as error:
            self.last_sync_status = "離線使用本機資料"
            if not silent:
                print(f"雲端同步失敗：{error}")
                print("目前仍可繼續使用本機已儲存的資料進行查詢。")

    def _fetch_local_data(
        self,
        start_unix: int | None = None,
        end_unix: int | None = None,
    ) -> tuple[pd.DataFrame, pd.DataFrame]:
        """所有查詢、統計、健康檢查一律從本機資料庫讀取。"""
        raw_df = self.local_repo.load_readings(
            start_unix=start_unix, end_unix=end_unix
        )
        if raw_df.empty:
            return raw_df, raw_df.copy()

        valid_mask = (
            raw_df["temperature_c"].between(
                self.thresholds.min_temperature, self.thresholds.max_temperature
            )
            & raw_df["relative_humidity_pct"].between(
                self.thresholds.min_humidity, self.thresholds.max_humidity
            )
        )
        clean_df = raw_df[valid_mask].copy()
        return raw_df, clean_df

    @staticmethod
    def _prompt_date_range_tw() -> tuple[int | None, int | None]:
        start_str = input("起始日期 YYYY-MM-DD（直接按 Enter 不限）：").strip()
        end_str = input("結束日期 YYYY-MM-DD（直接按 Enter 不限）：").strip()

        start_unix: int | None = None
        end_unix: int | None = None

        if start_str:
            dt_start = datetime.strptime(start_str, "%Y-%m-%d").replace(tzinfo=TW_TZ)
            start_unix = int(dt_start.timestamp())
        if end_str:
            dt_end = datetime.strptime(end_str, "%Y-%m-%d").replace(
                hour=23, minute=59, second=59, tzinfo=TW_TZ
            )
            end_unix = int(dt_end.timestamp())

        return start_unix, end_unix

    @staticmethod
    def _evaluate_comfort(temp_c: float, hum_pct: float) -> str:
        if temp_c >= 28.0:
            temp_note = "偏熱（建議開啟冷氣或通風）"
        elif temp_c <= 18.0:
            temp_note = "偏涼（建議注意保暖）"
        else:
            temp_note = "溫度舒適"

        if hum_pct >= 75.0:
            hum_note = "偏潮濕（建議除濕）"
        elif hum_pct <= 40.0:
            hum_note = "偏乾燥"
        else:
            hum_note = "濕度適中"

        return f"{temp_note}｜{hum_note}"

    def print_menu(self) -> None:
        print("\n============================================")
        print("       MySensor 居家環境溫濕度管家")
        print(f"  運作模式：本機快取優先｜雲端狀態：{self.last_sync_status}")
        print("============================================")
        print("1. 查看目前溫濕度與舒適度建議")
        print("2. 查詢歷史紀錄與單日／單週平均（UTC+8）")
        print("3. 手動新增一筆溫濕度紀錄（寫入本機）")
        print("4. 檢查感測異常與資料健康狀態")
        print("5. 立即同步雲端最新資料至本機")
        print("6. 檢視與調整合理數值範圍")
        print("7. 驗證讀取金鑰無法寫入（POST 權限測試）")
        print("0. 離開系統")
        print("============================================")

    def show_current_status(self) -> None:
        raw_df, clean_df = self._fetch_local_data()
        if clean_df.empty:
            print("\n本機尚無有效的溫濕度紀錄。")
            if not raw_df.empty:
                print(f"（共有 {len(raw_df)} 筆原始資料，但都被判斷為感測異常。）")
            return

        latest = clean_df.iloc[-1]
        temp_c = float(latest["temperature_c"])
        hum_pct = float(latest["relative_humidity_pct"])
        measured_at = str(latest["measured_at_utc"])
        comfort = self._evaluate_comfort(temp_c, hum_pct)

        print("\n【目前環境狀態（本機資料庫）】")
        print(f"  量測時間 (UTC)：{measured_at}")
        print(f"  目前溫度：{temp_c:.1f} °C")
        print(f"  相對濕度：{hum_pct:.1f} %")
        print(f"  體感建議：{comfort}")

    def show_history_and_stats(self) -> None:
        print("\n【篩選條件（台灣時間 UTC+8，資料庫仍維持 UTC）】")
        try:
            start_unix, end_unix = self._prompt_date_range_tw()
        except ValueError:
            print("日期格式錯誤，請使用 YYYY-MM-DD。")
            return

        if start_unix is not None and end_unix is not None and start_unix > end_unix:
            print("起始日期不能晚於結束日期。")
            return

        _, clean_df = self._fetch_local_data(start_unix=start_unix, end_unix=end_unix)
        if clean_df.empty:
            print("\n指定範圍內沒有可供查詢的有效歷史紀錄。")
            return

        ts_utc = pd.to_datetime(clean_df["measured_at_utc"], utc=True)
        ts_tw = ts_utc.dt.tz_convert("Asia/Taipei")
        clean_df["date_tw"] = ts_tw.dt.strftime("%Y-%m-%d")
        clean_df["week_tw"] = ts_tw.dt.tz_localize(None).dt.to_period("W").astype(str)

        print(f"\n【總體統計（本機資料庫，共 {len(clean_df)} 筆有效紀錄）】")
        print(
            f"  溫度：平均 {clean_df['temperature_c'].mean():.2f}°C "
            f"｜ 最低 {clean_df['temperature_c'].min():.2f}°C "
            f"｜ 最高 {clean_df['temperature_c'].max():.2f}°C"
        )
        print(
            f"  濕度：平均 {clean_df['relative_humidity_pct'].mean():.2f}% "
            f"｜ 最低 {clean_df['relative_humidity_pct'].min():.2f}% "
            f"｜ 最高 {clean_df['relative_humidity_pct'].max():.2f}%"
        )

        daily_stats = (
            clean_df.groupby("date_tw", as_index=False)
            .agg(
                筆數=("temperature_c", "count"),
                平均溫度=("temperature_c", "mean"),
                平均濕度=("relative_humidity_pct", "mean"),
            )
            .round(2)
        )
        print("\n【單日平均（依 UTC+8 分組）】")
        print(daily_stats.rename(columns={"date_tw": "日期 (UTC+8)"}).to_string(index=False))

        weekly_stats = (
            clean_df.groupby("week_tw", as_index=False)
            .agg(
                筆數=("temperature_c", "count"),
                平均溫度=("temperature_c", "mean"),
                平均濕度=("relative_humidity_pct", "mean"),
            )
            .round(2)
        )
        print("\n【單週平均（依 UTC+8 分組，週一至週日）】")
        print(weekly_stats.rename(columns={"week_tw": "週區間 (UTC+8)"}).to_string(index=False))

        print("\n【最近 10 筆原始有效紀錄（保留資料庫 UTC 時間）】")
        display_df = clean_df[
            ["measured_at_utc", "temperature_c", "relative_humidity_pct"]
        ].tail(10)
        print(
            display_df.rename(
                columns={
                    "measured_at_utc": "時間 (UTC)",
                    "temperature_c": "溫度 (°C)",
                    "relative_humidity_pct": "濕度 (%)",
                }
            ).to_string(index=False)
        )

    def add_manual_reading(self) -> None:
        min_t = self.thresholds.min_temperature
        max_t = self.thresholds.max_temperature
        min_h = self.thresholds.min_humidity
        max_h = self.thresholds.max_humidity

        print("\n【手動新增一筆溫濕度紀錄（寫入本機資料庫）】")
        try:
            temp_c = float(
                input(f"請輸入溫度 (°C，限 {min_t:g}～{max_t:g}，例如 25.5)：").strip()
            )
            hum_pct = float(
                input(f"請輸入濕度 (%，限 {min_h:g}～{max_h:g}，例如 65)：").strip()
            )
        except ValueError:
            print("輸入格式錯誤，請輸入數字。")
            return

        errors = []
        if not (min_t <= temp_c <= max_t):
            errors.append(f"溫度必須介於 {min_t:g}°C 與 {max_t:g}°C 之間。")
        if not (min_h <= hum_pct <= max_h):
            errors.append(f"濕度必須介於 {min_h:g}% 與 {max_h:g}% 之間。")

        if errors:
            for msg in errors:
                print(msg)
            print("未寫入。")
            return

        measured_at = self.local_repo.add_reading(temp_c, hum_pct)
        print(f"已記錄完成！時間 (UTC)：{measured_at}，溫度：{temp_c}°C，濕度：{hum_pct}%")

    def show_health_report(self) -> None:
        raw_df, clean_df = self._fetch_local_data()
        total = len(raw_df)
        valid = len(clean_df)
        invalid = total - valid

        print("\n【感測資料健康狀態（本機資料庫）】")
        print(f"  總接收筆數：{total} 筆")
        print(f"  正常有效數：{valid} 筆")
        print(f"  異常過濾數：{invalid} 筆")
        if total == 0:
            print("  狀態：尚未收到任何資料。")
        elif invalid == 0:
            print("  狀態：優良（所有讀值皆在合理範圍內）。")
        else:
            print("  狀態：注意（已自動過濾異常讀值，避免影響環境判斷）。")

    def manage_thresholds(self) -> None:
        print("\n【目前合理數值範圍（超出將視為異常過濾）】")
        print(
            f"  溫度範圍：{self.thresholds.min_temperature:.1f}°C ～ {self.thresholds.max_temperature:.1f}°C"
        )
        print(
            f"  濕度範圍：{self.thresholds.min_humidity:.1f}% ～ {self.thresholds.max_humidity:.1f}%"
        )
        ans = input("是否要修改範圍？(Y/N)：").strip().lower()
        if ans != "y":
            return

        try:
            min_t = float(input("新的最低溫度 (°C)：").strip())
            max_t = float(input("新的最高溫度 (°C)：").strip())
            min_h = float(input("新的最低濕度 (%)：").strip())
            max_h = float(input("新的最高濕度 (%)：").strip())
        except ValueError:
            print("輸入格式錯誤，保留原本設定。")
            return

        if min_t >= max_t or min_h >= max_h:
            print("最小值必須小於最大值，保留原本設定。")
            return

        self.thresholds = SensorThresholds(
            min_temperature=min_t,
            max_temperature=max_t,
            min_humidity=min_h,
            max_humidity=max_h,
        )
        self.cleaner = SensorCleaner(self.thresholds)
        print("已更新合理數值範圍設定！")

    def verify_read_only_permission(self) -> None:
        print("\n【驗證 PYTHON_READ_TOKEN 無法執行寫入 (POST /api/readings)】")
        try:
            is_blocked, status_code, detail = self.cloud_repo.verify_read_only_token()
        except Exception as error:
            print(f"  驗證連線失敗：{error}")
            return

        print(f"  HTTP 狀態碼：{status_code}")
        print(f"  回應內容：{detail}")
        if is_blocked:
            print("  結果：通過（讀取金鑰已被拒絕寫入，符合唯讀權限規範）。")
        else:
            print("  結果：未通過（請確認 Cloudflare Worker 權限設定）。")

    def run(self) -> None:
        # 啟動時自動先從雲端同步一次進本機資料庫
        self.sync_from_cloud(silent=True)

        while True:
            self.print_menu()
            choice = input("請選擇功能 (0-7)：").strip()

            if choice == "1":
                self.show_current_status()
            elif choice == "2":
                self.show_history_and_stats()
            elif choice == "3":
                self.add_manual_reading()
            elif choice == "4":
                self.show_health_report()
            elif choice == "5":
                self.sync_from_cloud(silent=False)
            elif choice == "6":
                self.manage_thresholds()
            elif choice == "7":
                self.verify_read_only_permission()
            elif choice == "0":
                print("感謝使用 MySensor，再見！")
                break
            else:
                print("無效的選項，請輸入 0 到 7 之間的數字。")


if __name__ == "__main__":
    app = MySensorUserUI()
    app.run()