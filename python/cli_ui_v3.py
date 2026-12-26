"""MySensor v3 互動式命令列介面；負責輸入提示、選單及結果呈現。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os

import pandas as pd

from core_v3.analytics import (
    build_history_tables,
    evaluate_comfort,
    filter_valid_readings,
)
from core_v3.cloud_repository import CloudSensorRepository
from config import DATABASE_PATH
from core_v3.local_repository import LocalSensorRepository
from core_v3.models import SensorThresholds
from core_v3.query_logger import QueryLogger

TW_TZ = timezone(timedelta(hours=8))


class MySensorUserUI:
    """管理 CLI 畫面與操作流程，資料存取及分析則交由 `core_v3` 模組處理。"""

    def __init__(self) -> None:
        """建立門檻設定、雲端與本機資料庫存取物件，並初始化同步狀態。"""
        self.thresholds = SensorThresholds()
        self.local_repo = LocalSensorRepository()
        self.cloud_repo = CloudSensorRepository()
        self.query_logger = QueryLogger()
        self.last_sync_status = "尚未同步"

    def _record_query(self, action: str, details: dict[str, object]) -> None:
        """寫入查詢摘要；紀錄失敗時提示使用者，但不中斷 CLI 操作。"""
        if not self.query_logger.write(action, details):
            print("（無法寫入本機查詢紀錄，請確認 python/logs/ 可寫入。）")

    @staticmethod
    def _format_taipei_time(value: object) -> str:
        """將 UTC 時間值轉成方便閱讀的台灣時間字串。"""
        return pd.to_datetime(value, utc=True).tz_convert("Asia/Taipei").strftime(
            "%Y-%m-%d %H:%M:%S"
        )

    def sync_from_cloud(
        self,
        start_unix: int | None = None,
        end_unix: int | None = None,
        silent: bool = False,
    ) -> None:
        """從 Worker 下載讀值並同步至本機快取。

        可選擇提供 Unix 時間範圍；`silent=True` 時不顯示同步過程訊息。
        雲端失敗時記錄離線狀態，讓使用者仍可操作本機資料。
        """
        if not silent:
            print("\n正在從雲端同步資料至本機資料庫...")
        try:
            cloud_frame = self.cloud_repo.load_readings(
                start_unix=start_unix, end_unix=end_unix
            )
            count = self.local_repo.upsert_readings(cloud_frame)
            now_tw = datetime.now(TW_TZ).strftime("%H:%M:%S UTC+8")
            self.last_sync_status = f"已同步 {count} 筆（{now_tw}）"
            if not silent:
                self._record_query("cloud_sync", {"status": "success", "rows": count})
                print(f"同步完成！已寫入／更新 {count} 筆資料至 {DATABASE_PATH.name}。")
        except Exception as error:
            self.last_sync_status = "離線使用本機資料"
            if not silent:
                self._record_query("cloud_sync", {"status": "failed"})
                print(f"雲端同步失敗：{error}")
                print("目前仍可繼續使用本機已儲存的資料進行查詢。")

    def _fetch_local_data(
        self,
        start_unix: int | None = None,
        end_unix: int | None = None,
    ) -> tuple[pd.DataFrame, pd.DataFrame]:
        """讀取本機原始資料，並依目前門檻回傳有效資料副本。"""
        raw_frame = self.local_repo.load_readings(
            start_unix=start_unix, end_unix=end_unix
        )
        return raw_frame, filter_valid_readings(raw_frame, self.thresholds)

    @staticmethod
    def _prompt_date_range_tw() -> tuple[int | None, int | None]:
        """讀取台灣時間起訖日期並轉成 Unix 秒數；空白輸入代表不設該界線。"""
        start_text = input("起始日期 YYYY-MM-DD（直接按 Enter 不限）：").strip()
        end_text = input("結束日期 YYYY-MM-DD（直接按 Enter 不限）：").strip()
        start_unix = None
        end_unix = None
        if start_text:
            start = datetime.strptime(start_text, "%Y-%m-%d").replace(tzinfo=TW_TZ)
            start_unix = int(start.timestamp())
        if end_text:
            end = datetime.strptime(end_text, "%Y-%m-%d").replace(
                hour=23, minute=59, second=59, tzinfo=TW_TZ
            )
            end_unix = int(end.timestamp())
        return start_unix, end_unix

    def print_menu(self) -> None:
        """顯示功能選單與目前雲端同步狀態。"""
        print("\n============================================")
        print("       MySensor 居家環境溫濕度管家 v3")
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

    @staticmethod
    def clear_screen() -> None:
        """依作業系統清除目前命令視窗內容。"""
        os.system("cls" if os.name == "nt" else "clear")

    def show_current_status(self) -> None:
        """顯示最新有效讀值及依溫濕度計算的舒適度提示。"""
        raw_frame, valid_frame = self._fetch_local_data()
        self._record_query(
            "current_status",
            {"raw_rows": len(raw_frame), "valid_rows": len(valid_frame)},
        )
        if valid_frame.empty:
            print("\n本機尚無有效的溫濕度紀錄。")
            if not raw_frame.empty:
                print(f"（共有 {len(raw_frame)} 筆原始資料，但都被判斷為感測異常。）")
            return
        latest = valid_frame.iloc[-1]
        temperature = float(latest["temperature_c"])
        humidity = float(latest["relative_humidity_pct"])
        measured_at_tw = self._format_taipei_time(latest["measured_at_utc"])
        print("\n【目前環境狀態（本機資料庫）】")
        print(f"  量測時間 (台灣時間 UTC+8)：{measured_at_tw}")
        print(f"  目前溫度：{temperature:.1f} °C")
        print(f"  相對濕度：{humidity:.1f} %")
        print(f"  體感建議：{evaluate_comfort(temperature, humidity)}")

    def show_history_and_stats(self) -> None:
        """依使用者指定日期查詢歷史資料並呈現整體、每日、每週統計。"""
        print("\n【篩選條件（台灣時間 UTC+8，資料庫仍維持 UTC）】")
        try:
            start_unix, end_unix = self._prompt_date_range_tw()
        except ValueError:
            print("日期格式錯誤，請使用 YYYY-MM-DD。")
            return
        if start_unix is not None and end_unix is not None and start_unix > end_unix:
            print("起始日期不能晚於結束日期。")
            return

        # 日期界線由台灣時間轉成 Unix 秒數後，交給本機 repository 篩選。
        _, valid_frame = self._fetch_local_data(start_unix, end_unix)
        self._record_query(
            "history_query",
            {
                "start_unix": start_unix,
                "end_unix": end_unix,
                "valid_rows": len(valid_frame),
            },
        )
        if valid_frame.empty:
            print("\n指定範圍內沒有可供查詢的有效歷史紀錄。")
            return
        summary, daily, weekly = build_history_tables(valid_frame)
        print(f"\n【總體統計（本機資料庫，共 {summary['count']} 筆有效紀錄）】")
        print(
            f"  溫度：平均 {summary['temperature_mean']:.2f}°C "
            f"｜ 最低 {summary['temperature_min']:.2f}°C "
            f"｜ 最高 {summary['temperature_max']:.2f}°C"
        )
        print(
            f"  濕度：平均 {summary['humidity_mean']:.2f}% "
            f"｜ 最低 {summary['humidity_min']:.2f}% "
            f"｜ 最高 {summary['humidity_max']:.2f}%"
        )
        print("\n【單日平均（依 UTC+8 分組）】")
        print(daily.rename(columns={"date_tw": "日期 (UTC+8)"}).to_string(index=False))
        print("\n【單週平均（依 UTC+8 分組，週一至週日）】")
        print(weekly.rename(columns={"week_tw": "週區間 (UTC+8)"}).to_string(index=False))
        display = valid_frame[
            ["measured_at_utc", "temperature_c", "relative_humidity_pct"]
        ].tail(10).copy()
        display["measured_at_tw"] = display["measured_at_utc"].map(
            self._format_taipei_time
        )
        display = display[["measured_at_tw", "temperature_c", "relative_humidity_pct"]]
        print("\n【最近 10 筆有效紀錄（台灣時間 UTC+8）】")
        print(
            display.rename(
                columns={
                    "measured_at_tw": "時間 (UTC+8)",
                    "temperature_c": "溫度 (°C)",
                    "relative_humidity_pct": "濕度 (%)",
                }
            ).to_string(index=False)
        )

    def add_manual_reading(self) -> None:
        """讀取並驗證手動輸入的溫濕度，通過門檻後寫入本機資料庫。"""
        limits = self.thresholds
        print("\n【手動新增一筆溫濕度紀錄（寫入本機資料庫）】")
        try:
            temperature = float(
                input(
                    f"請輸入溫度 (°C，限 {limits.min_temperature:g}～"
                    f"{limits.max_temperature:g}，例如 25.5)："
                ).strip()
            )
            humidity = float(
                input(
                    f"請輸入濕度 (%，限 {limits.min_humidity:g}～"
                    f"{limits.max_humidity:g}，例如 65)："
                ).strip()
            )
        except ValueError:
            print("輸入格式錯誤，請輸入數字。")
            return

        errors = []
        if not limits.min_temperature <= temperature <= limits.max_temperature:
            errors.append(
                f"溫度必須介於 {limits.min_temperature:g}°C 與 "
                f"{limits.max_temperature:g}°C 之間。"
            )
        if not limits.min_humidity <= humidity <= limits.max_humidity:
            errors.append(
                f"濕度必須介於 {limits.min_humidity:g}% 與 "
                f"{limits.max_humidity:g}% 之間。"
            )
        if errors:
            for message in errors:
                print(message)
            print("未寫入。")
            return

        measured_at_utc = self.local_repo.add_reading(temperature, humidity)
        measured_at_tw = self._format_taipei_time(measured_at_utc)
        print(
            f"已記錄完成！時間 (台灣時間 UTC+8)：{measured_at_tw}，"
            f"溫度：{temperature}°C，"
            f"濕度：{humidity}%"
        )

    def show_health_report(self) -> None:
        """統計本機資料總筆數、有效筆數及異常過濾筆數。"""
        raw_frame, valid_frame = self._fetch_local_data()
        total = len(raw_frame)
        valid = len(valid_frame)
        invalid = total - valid
        self._record_query(
            "health_report",
            {"raw_rows": total, "valid_rows": valid, "invalid_rows": invalid},
        )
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
        """顯示或在本次執行期間更新溫度與濕度合理範圍。"""
        print("\n【目前合理數值範圍（超出將視為異常過濾）】")
        print(
            f"  溫度範圍：{self.thresholds.min_temperature:.1f}°C ～ "
            f"{self.thresholds.max_temperature:.1f}°C"
        )
        print(
            f"  濕度範圍：{self.thresholds.min_humidity:.1f}% ～ "
            f"{self.thresholds.max_humidity:.1f}%"
        )
        if input("是否要修改範圍？(Y/N)：").strip().lower() != "y":
            return
        try:
            min_temperature = float(input("新的最低溫度 (°C)：").strip())
            max_temperature = float(input("新的最高溫度 (°C)：").strip())
            min_humidity = float(input("新的最低濕度 (%)：").strip())
            max_humidity = float(input("新的最高濕度 (%)：").strip())
        except ValueError:
            print("輸入格式錯誤，保留原本設定。")
            return
        if min_temperature >= max_temperature or min_humidity >= max_humidity:
            print("最小值必須小於最大值，保留原本設定。")
            return
        self.thresholds = SensorThresholds(
            min_temperature=min_temperature,
            max_temperature=max_temperature,
            min_humidity=min_humidity,
            max_humidity=max_humidity,
        )
        print("已更新合理數值範圍設定！")

    def verify_read_only_permission(self) -> None:
        """以 Python 讀取金鑰呼叫 POST API，呈現 Worker 是否拒絕寫入。"""
        print("\n【驗證 PYTHON_READ_TOKEN 無法執行寫入 (POST /api/readings)】")
        try:
            blocked, status_code, detail = self.cloud_repo.verify_read_only_token()
        except Exception as error:
            print(f"  驗證連線失敗：{error}")
            return
        print(f"  HTTP 狀態碼：{status_code}")
        print(f"  回應內容：{detail}")
        if blocked:
            print("  結果：通過（讀取金鑰已被拒絕寫入，符合唯讀權限規範）。")
        else:
            print("  結果：未通過（請確認 Cloudflare Worker 權限設定）。")

    @staticmethod
    def wait_for_continue() -> None:
        """停留在目前結果畫面，直到使用者輸入內容並按 Enter。"""
        input("\n輸入任意內容並按 Enter，返回主選單……")

    def run(self) -> None:
        """啟動時嘗試同步一次資料，接著依選單輸入執行對應功能。"""
        self.sync_from_cloud(silent=True)
        # 將選單代碼映射到功能，避免以多段條件分支重複處理選項。
        handlers = {
            "1": self.show_current_status,
            "2": self.show_history_and_stats,
            "3": self.add_manual_reading,
            "4": self.show_health_report,
            "5": lambda: self.sync_from_cloud(silent=False),
            "6": self.manage_thresholds,
            "7": self.verify_read_only_permission,
        }
        while True:
            # 每次進入主選單前清除上一階段內容，讓畫面只保留最新狀態。
            self.clear_screen()
            self.print_menu()
            choice = input("請選擇功能 (0-7)：").strip()
            if choice == "0":
                print("感謝使用 MySensor，再見！")
                return
            handler = handlers.get(choice)
            if handler is None:
                print("無效的選項，請輸入 0 到 7 之間的數字。")
            else:
                handler()
                # 保留操作結果畫面，等使用者確認後才顯示下一輪選單。
                self.wait_for_continue()
                # 使用者準備回主選單時重新同步，主畫面狀態即反映最新結果。
                self.sync_from_cloud(silent=True)


if __name__ == "__main__":
    # 直接執行本檔時啟動互動介面；匯入此模組時不自動執行。
    MySensorUserUI().run()
