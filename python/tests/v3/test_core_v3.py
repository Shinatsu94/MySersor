"""MySensor v3 核心分析、資料庫與 Worker 用戶端的離線單元測試。"""

from __future__ import annotations

import io
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import pandas as pd

# 測試檔位於 python/tests/v3；加入 python/ 後才能從此目錄直接執行，
# 也能讓 cli_ui_v3、config 與 core_v3 在 unittest discovery 時正常匯入。
PYTHON_DIR = Path(__file__).resolve().parents[2]
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

from cli_ui_v3 import MySensorUserUI
from config import SCHEMA_PATH
from core_v3.analytics import (
    build_history_tables,
    evaluate_comfort,
    filter_valid_readings,
)
from core_v3.cloud_repository import CloudSensorRepository
from core_v3.local_repository import LocalSensorRepository
from core_v3.models import SensorThresholds


class TestAnalyticsV3(unittest.TestCase):
    """驗證 v3 的合理範圍過濾、舒適度提示與 UTC+8 統計。"""

    def test_filter_valid_readings_keeps_inclusive_boundaries(self) -> None:
        """合理範圍兩端應保留，超出範圍或非數字資料應排除。"""
        frame = pd.DataFrame(
            {
                "temperature_c": [0, 60, 60.01, "bad", 25],
                "relative_humidity_pct": [0, 100, 50, 50, None],
            }
        )

        result = filter_valid_readings(frame, SensorThresholds())

        self.assertEqual(len(result), 2)
        self.assertEqual(result["temperature_c"].tolist(), [0, 60])

    def test_filter_valid_readings_handles_missing_columns(self) -> None:
        """資料缺少任一必要數值欄位時應回傳空資料，不應拋出例外。"""
        result = filter_valid_readings(
            pd.DataFrame({"temperature_c": [25]}), SensorThresholds()
        )
        self.assertTrue(result.empty)

    def test_evaluate_comfort_reports_temperature_and_humidity(self) -> None:
        """舒適度提示應同時包含溫度和濕度判斷。"""
        result = evaluate_comfort(30, 80)
        self.assertIn("偏熱", result)
        self.assertIn("偏潮濕", result)

    def test_history_tables_group_by_taipei_date_and_monday_week(self) -> None:
        """UTC 跨日資料應依台灣日期分組，週區間由週一開始。"""
        frame = pd.DataFrame(
            {
                "measured_at_utc": [
                    "2026-01-04T15:30:00Z",  # 台灣時間週日 23:30
                    "2026-01-04T16:30:00Z",  # 台灣時間週一 00:30
                ],
                "temperature_c": [20.0, 24.0],
                "relative_humidity_pct": [50.0, 60.0],
            }
        )

        summary, daily, weekly = build_history_tables(frame)

        self.assertEqual(summary["count"], 2)
        self.assertEqual(daily["date_tw"].tolist(), ["2026-01-04", "2026-01-05"])
        self.assertEqual(
            weekly["week_tw"].tolist(),
            ["2025-12-29/2026-01-04", "2026-01-05/2026-01-11"],
        )

    def test_cli_time_formatter_converts_utc_to_taipei(self) -> None:
        """CLI 顯示用時間應由 UTC 正確轉成 UTC+8。"""
        result = MySensorUserUI._format_taipei_time("2026-01-01T00:00:00Z")
        self.assertEqual(result, "2026-01-01 08:00:00")


class TestLocalRepositoryV3(unittest.TestCase):
    """使用暫存資料庫驗證 v3 SQLite repository，不碰正式 data.db。"""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "test_sensor.db"
        self.repository = LocalSensorRepository(
            db_path=self.database_path,
            schema_path=SCHEMA_PATH,
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_upsert_uses_cloud_node_name_and_updates_duplicate_reading(self) -> None:
        """同步時節點名稱取自 node_name，重複唯一鍵更新讀值而不新增列。"""
        first = pd.DataFrame(
            [
                {
                    "device_id": "test-node-v3",
                    "node_name": "雲端測試節點",
                    "timestamp_unix": 1_800_000_000,
                    "temperature_c": 22.5,
                    "relative_humidity_pct": 55.0,
                }
            ]
        )
        updated = first.copy()
        updated.loc[0, "temperature_c"] = 23.5

        self.assertEqual(self.repository.upsert_readings(first), 1)
        self.assertEqual(self.repository.upsert_readings(updated), 1)
        readings = self.repository.load_readings()
        self.assertEqual(len(readings), 1)
        self.assertAlmostEqual(readings.iloc[0]["temperature_c"], 23.5)

        with closing(sqlite3.connect(self.database_path)) as connection:
            node_name = connection.execute(
                "SELECT name FROM sensor_nodes WHERE device_id = ?",
                ("test-node-v3",),
            ).fetchone()[0]
        self.assertEqual(node_name, "雲端測試節點")

    def test_upsert_empty_frame_is_a_no_op(self) -> None:
        """空資料框應回報零筆，且不要求欄位或新增資料。"""
        self.assertEqual(self.repository.upsert_readings(pd.DataFrame()), 0)
        self.assertTrue(self.repository.load_readings().empty)

    def test_upsert_rejects_missing_required_columns(self) -> None:
        """缺少 API 必要欄位時應清楚回報 ValueError。"""
        with self.assertRaisesRegex(ValueError, "缺少必要欄位"):
            self.repository.upsert_readings(pd.DataFrame({"device_id": ["node"]}))

    def test_manual_reading_creates_temporary_node_name_from_device_id(self) -> None:
        """雲端名稱尚未同步時，手動讀值以節點 ID 建立本機暫用名稱。"""
        self.repository.add_reading(24.0, 55.0, device_id="manual-node-v3")
        with closing(sqlite3.connect(self.database_path)) as connection:
            node_name = connection.execute(
                "SELECT name FROM sensor_nodes WHERE device_id = ?",
                ("manual-node-v3",),
            ).fetchone()[0]
        self.assertEqual(node_name, "manual-node-v3")


class TestCloudRepositoryV3(unittest.TestCase):
    """以模擬 HTTP 回應驗證 Worker 分頁讀取，不連線真實雲端。"""

    def test_load_readings_follows_pages_and_preserves_node_name(self) -> None:
        """讀取器應依 next_page 取完資料，並保留 API 的 node_name 欄位。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            token_path = Path(temp_dir) / "read_token.key"
            token_path.write_text("fake-test-token", encoding="utf-8")
            repository = CloudSensorRepository(
                worker_url="https://worker.example.test",
                device_id="test-node-v3",
                token_path=token_path,
            )
            payloads = [
                {
                    "has_more": True,
                    "next_page": 2,
                    "readings": [
                        {
                            "device_id": "test-node-v3",
                            "node_name": "雲端測試節點",
                            "timestamp_unix": 1_800_000_000,
                            "measured_at_utc": "2027-01-15T08:00:00Z",
                            "temperature_c": 22.5,
                            "relative_humidity_pct": 55.0,
                            "received_at": "2027-01-15T08:01:00Z",
                        }
                    ],
                },
                {"has_more": False, "next_page": None, "readings": []},
            ]
            responses = [
                io.BytesIO(json.dumps(payload).encode("utf-8")) for payload in payloads
            ]

            with patch("urllib.request.urlopen", side_effect=responses) as urlopen:
                result = repository.load_readings(limit=1)

        self.assertEqual(len(result), 1)
        self.assertEqual(result.iloc[0]["node_name"], "雲端測試節點")
        self.assertEqual(urlopen.call_count, 2)
        requests = [item.args[0] for item in urlopen.call_args_list]
        pages = [parse_qs(urlparse(request.full_url).query)["page"][0] for request in requests]
        self.assertEqual(pages, ["1", "2"])


if __name__ == "__main__":
    # 直接執行測試檔時逐項列出測試名稱與結果，方便保存終端機驗收畫面。
    unittest.main(verbosity=2)
